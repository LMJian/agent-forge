"""Run the local verification and review entry points against temporary Git checkouts."""
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest import skipUnless
from unittest.mock import patch

from harness import check_scope, reuse, runner
from harness.engine import Workflow
from harness.model import HarnessError, validate_config
from harness.storage import atomic_json, read_json
import test_host_execution
from test_workflow import RepoCase


class LocalVerificationTests(RepoCase):
    cli = test_host_execution.PortableExecutionTests.cli
    body = test_host_execution.PortableExecutionTests.body

    def cli_process(self, *args, expected=0):
        entry = Path(__file__).resolve().parents[1] / "scripts/harness.py"
        result = subprocess.run([sys.executable, str(entry), "--repo", str(self.root),
                                 "--task", self.flow.task, *args], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, expected, result.stderr or result.stdout)
        return json.loads(result.stdout if expected < 2 else result.stderr)

    def review(self, name, spec):
        self.flow.abort("Run a local review fixture")
        path = self.root / ".harness/project.json"
        config = read_json(path)
        config["workflow"] = {}
        config["checks"][name] = spec
        config["stage_checks"] = {"review": [name, "unit"], "integration": []}
        atomic_json(path, config)
        self.commit("Configure local verification")
        self.flow = Workflow(self.root, "local-review")
        self.cli("start-review", "--base", "HEAD", "--goal", "Review the local feature", "--acceptance", "Checks are visible")
        self.cli("next")

    def test_scoped_precheck_uses_git_union_and_keeps_required_regression(self):
        code = 'import json,os; print(json.load(open(os.environ["HARNESS_REQUEST"]))["check_scope"]["mode"])'
        self.review("affected", {"tier": "critical", "argv": [sys.executable, "-c", code],
                                 "scope": {"targets": {"service": ["service/**"], "tests": ["tests/**"],
                                                       "core": ["base.py"]}, "full_on": ["config/**"]}})
        config = read_json(self.root / ".harness/project.json")
        config["stage_checks"]["review"] = ["affected"]
        with self.assertRaisesRegex(HarnessError, "unscoped check"):
            validate_config(config)
        self.write("service/committed.py", "# committed\n")
        self.commit("Modify a committed package")
        self.write("service/staged file.py", "# staged\n")
        self.git("add", "service/staged file.py")
        self.write("base.py", "def value():\n    return 1\n\n# unstaged\n")
        self.write("tests/untracked.py", "# untracked\n")
        self.write(f".harness/runs/{self.flow.task}/artifacts/ignored-output.txt", "generated fixture")
        planned = self.cli("verify-plan")
        self.assertEqual([c["name"] for c in planned["checks"]], ["affected", "unit"])
        scope = planned["checks"][0]["scope"]
        self.assertEqual(scope["targets"], ["core", "service", "tests"])
        self.assertEqual(scope["paths"], ["base.py", "service/committed.py", "service/staged file.py", "tests/untracked.py"])

        for name in ("service/pyproject.toml", "config/test.json", "unknown.txt"):
            with self.subTest(name=name):
                shared = self.write(name, "fixture")
                full = self.cli("verify-plan")["checks"][0]["scope"]
                self.assertEqual(full["mode"], "full")
                self.assertIn(name, full["reason"])
                shared.unlink()
        missing = check_scope.select(self.root, "f" * 40, {"targets": {"core": ["base.py"]}})
        self.assertEqual(missing["mode"], "full")
        self.assertTrue(missing["reason"])

        verified = self.cli("verify")
        self.assertEqual(verified["status"], "passed")
        self.assertEqual(verified["checks"][0]["scope"], scope)
        self.assertEqual([c["name"] for c in verified["checks"]], ["affected", "unit"])
        receipt = self.flow.load()["runs"][0]
        self.assertEqual(Path(receipt["stdout"]).read_text().strip(), "changed")

        link = self.root / "service/config-link.py"
        link.symlink_to("../base.py")
        self.git("add", "service/config-link.py")
        self.git("commit", "-m", "Track symlink fixture")
        link.unlink()
        scope = self.cli("verify-plan")["checks"][0]["scope"]
        self.assertEqual(scope["mode"], "full")
        self.assertIn("service/config-link.py", scope["reason"])

    def test_scope_is_part_of_reusable_check_identity(self):
        self.review("affected", {"tier": "critical", "argv": [sys.executable, "-c", "print('checked')"],
                                 "scope": {"targets": {"core": ["base.py"], "test": ["tests/**"]}},
                                 "reuse": {"context_files": [], "max_age_seconds": 600,
                                           "assumptions": "The local fixture has fixed runtime inputs"}})
        original = (self.root / "base.py").read_text()
        self.write("tests/additional.py", "# changes the tests scope\n")
        receipt = self.cli("run-check", "affected")
        self.assertEqual(self.cli("verify-plan")["checks"][0]["reuse_from"], receipt["id"])
        self.write("base.py", original + "# staged and reverted in the worktree\n")
        self.git("add", "base.py")
        self.write("base.py", original)
        now = self.cli("verify-plan")["checks"][0]
        self.assertEqual(now["scope"]["targets"], ["core", "test"])
        self.assertIsNone(now["reuse_from"])

    def analyzer(self, **options):
        code = ("import os; from pathlib import Path; "
                "Path(os.environ['HARNESS_FINDINGS_FILE']).write_bytes(Path(os.environ['ANALYZER_FIXTURE']).read_bytes())")
        data_path = self.root / ".harness/runs/local-review/artifacts/fixture-analysis.json"
        self.review("analyze", {"tier": "critical", "proof": "static", "findings": True,
                                 "argv": ["env", f"ANALYZER_FIXTURE={data_path}", sys.executable, "-c", code],
                                 **options})
        return data_path

    def test_cli_journey_refreshes_stale_scoped_analysis_and_exports_coverage(self):
        with patch.object(self, "cli", self.cli_process):
            scope = {"targets": {"core": ["base.py"], "test": ["tests/**"]}}
            path = self.analyzer(scope=scope)
            original = (self.root / "base.py").read_text()
            self.write("tests/additional.py", "# tests changed\n")
            tool_finding = {"severity": "warning", "path": "base.py", "line": 2,
                            "rule": "assertion", "message": "Analyzer warning"}
            atomic_json(path, {"coverage": {"status": "complete"}, "findings": [tool_finding]})
            verified = self.cli("verify")
            old_receipt = verified["checks"][0]["id"]
            self.assertEqual(verified["checks"][0]["scope"]["targets"], ["test"])

            analysis_file = self.flow.directory / "commands" / old_receipt / "findings.json"
            saved = analysis_file.read_bytes()
            analysis_file.write_bytes(saved + b"\n")
            diagnostic = self.cli("status")["diagnostics"]
            self.assertIn("Artifact changed", diagnostic["blockers"][0]["reason"])
            self.assertEqual(diagnostic["next_command"][-2:], ["verify", "--fresh"])
            analysis_file.write_bytes(saved)

            self.write("base.py", original + "# only the index retains this edit\n")
            self.git("add", "base.py")
            self.write("base.py", original)
            diagnostic = self.cli("status")["diagnostics"]
            self.assertEqual(diagnostic["next_command"][-2:], ["verify", "--fresh"])
            self.assertEqual(diagnostic["blockers"][0]["receipt"], old_receipt)
            self.assertFalse(diagnostic["static_checks"][0]["current"])
            self.assertEqual(self.cli("next")["diagnostics"], diagnostic)
            handoff = self.flow.directory / "artifacts/handoff.json"
            self.cli("handoff", "--output", str(handoff))
            self.assertEqual(read_json(handoff)["diagnostics"], diagnostic)

            semantic = {"severity": "suggestion", "path": "base.py", "line": 2, "message": "Assertion"}
            # The staged edit invalidates the fingerprint before submission
            # reaches the independent scope check. Assert both safeguards.
            state = self.flow.load()
            stale = next(r for r in state["runs"] if r["id"] == old_receipt)
            with self.assertRaisesRegex(HarnessError, "Check scope changed after execution"):
                reuse.validate_receipt(self.flow, state, stale)
            rejected = self.cli("submit", "--result", str(self.body("review", findings=[semantic], checks=[old_receipt])), expected=2)
            self.assertIn(f"Stale check receipt: {old_receipt}", rejected["error"])
            refreshed = self.cli("verify", "--fresh")
            receipt = refreshed["checks"][0]
            self.assertNotEqual(receipt["id"], old_receipt)
            self.assertEqual(receipt["scope"]["targets"], ["core", "test"])
            self.cli("submit", "--result", str(self.body("review", findings=[semantic])))
            report = self.flow.report_for(self.flow.load(), "review")
            self.assertEqual(len(report["findings"]), 2)
            self.assertEqual(report["details"]["review_analysis"]["coverage"][0]["scope"], receipt["scope"])
            exported = self.flow.directory / "artifacts/export.md"
            self.cli("export", "--output", str(exported))
            markdown = exported.read_text()
            self.assertIn("`base.py:2`", markdown)
            self.assertIn("complete for targets `core`, `test`", markdown)
            status = self.cli("status")
            self.assertEqual(status["status"], "complete")
            self.assertEqual(status["stages"]["push"], "skipped")

    def test_review_keeps_rule_names_distinct_from_legacy_messages(self):
        path = self.analyzer()
        atomic_json(path, {"coverage": {"status": "complete"}, "findings": [
            {"severity": "warning", "rule": "assertion", "message": "Missing test assertion"},
        ]})
        self.cli("verify")
        body = self.body("review", findings=[{"severity": "warning", "message": "Assertion"}])
        self.cli("submit", "--result", str(body))
        findings = self.flow.report_for(self.flow.load(), "review")["findings"]
        self.assertEqual([f["sources"] for f in findings], [["semantic"], ["check:analyze"]])

    def test_resolved_blocker_does_not_promote_an_open_warning(self):
        path = self.analyzer()
        finding = {"rule": "assertion", "path": "base.py", "line": 2}
        warning = {**finding, "severity": "warning", "message": "The assertion still lacks context"}
        atomic_json(path, {"coverage": {"status": "complete"}, "findings": [warning]})
        self.cli("verify")
        resolved = {**finding, "severity": "blocker", "message": "Missing assertion was added",
                    "evidence": "Evidence for the fixed blocker", "resolved": True}
        self.cli("submit", "--result", str(self.body("review", findings=[resolved])))
        merged = self.flow.report_for(self.flow.load(), "review")["findings"]
        self.assertEqual(merged, [{**warning, "resolved": False, "sources": ["semantic", "check:analyze"]}])

    def test_export_preserves_legacy_reports_and_marks_resolved_findings(self):
        self.review("probe", {"argv": [sys.executable, "-c", "print('probe')"]})
        checked = self.cli("verify")
        # Persist a report using the pre-normalization API with free-form details.
        path = self.report("review", checks=[check["id"] for check in checked["checks"]],
                           findings=[{"severity": "blocker", "message": "Fixed issue", "resolved": True}],
                           details={"review_analysis": {"coverage": ["legacy", {"check": "probe", "status": "complete"}]}})
        self.flow.complete("review", str(path))
        exported = self.flow.directory / "artifacts/export.md"
        self.cli_process("export", "--output", str(exported))
        text = exported.read_text()
        self.assertIn("[resolved]", text)
        self.assertIn("`probe`: complete", text)

    def test_example_precheck_covers_cli_and_adapter_changes(self):
        example = Path(__file__).resolve().parents[1] / "examples/agent-forge-local.json"
        scope = read_json(example)["checks"]["affected"]["scope"]
        for name in ("harness-devflow/scripts/harness.py", "harness-devflow/adapters/git_push.py"):
            with self.subTest(path=name):
                path = self.write(name, "# test fixture\n")
                selected = check_scope.select(self.root, self.git("rev-parse", "HEAD"), scope)
                self.assertEqual(selected["targets"], ["distribution", "harness"])
                path.unlink()

    @skipUnless(os.name == "posix", "Diagnostics use a POSIX process probe")
    def test_interrupted_check_can_be_reconciled_before_syncing_changed_config(self):
        self.review("probe", {"argv": [sys.executable, "-c", "print('probe')"]})
        with patch.object(runner.executors, "execute", side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                runner.run(self.flow, "check", "probe")
        run = self.flow.load()["runs"][-1]
        self.assertEqual(self.cli("status")["diagnostics"]["next_command"][-1], "status")

        config_path = self.root / ".harness/project.json"
        config = read_json(config_path)
        config["review_max_age_seconds"] += 60
        atomic_json(config_path, config)
        with patch.object(runner.os, "kill", side_effect=ProcessLookupError):
            packet = self.cli("next")
            self.assertEqual(packet["action"]["kind"], "inspect_execution")
            self.assertEqual(packet["diagnostics"]["next_command"][-4:-2], ["reconcile-run", run["id"]])
            reconciled = self.cli("reconcile-run", run["id"], "--reason", "Confirmed the local process exited", expected=1)
            self.assertEqual(reconciled["status"], "failed")
        self.assertEqual(self.cli("next")["diagnostics"]["next_command"][-3], "sync-config")
        self.assertEqual(self.cli("sync-config", "--reason", "Accept adjusted review age")["stale"], [])
        self.assertEqual(self.cli("verify", "--fresh")["status"], "passed")

    def test_review_merges_signals_and_tracks_history_without_claiming_unseen_fixes(self):
        path = self.analyzer()
        common = {"severity": "suggestion", "path": "base.py", "line": 2, "rule": "scope", "message": "Inspect the scope"}
        previous = {"severity": "warning", "message": "Previous finding"}
        omitted = {"severity": "warning", "message": "Omitted on next review"}
        atomic_json(path, {"coverage": {"status": "complete"}, "findings": [{**common, "evidence": "local analyzer trace"}]})
        self.cli("verify")
        semantic = {**common, "severity": "warning", "message": "Scope needs explanation"}
        self.cli("submit", "--result", str(self.body("review", findings=[semantic, previous, omitted])))
        report = self.flow.report_for(self.flow.load(), "review")
        self.assertEqual(len(report["findings"]), 3)
        self.assertEqual(report["findings"][0]["sources"], ["semantic", "check:analyze"])
        self.assertEqual(report["findings"][0]["severity"], "warning")
        self.assertEqual(report["findings"][0]["evidence"], "local analyzer trace")

        self.cli("reopen", "review", "--reason", "Compare findings after a local correction")
        self.cli("verify")
        self.cli("submit", "--result", str(self.body("review", findings=[{**previous, "resolved": True},
                                                                         {"severity": "suggestion", "message": "New"}])))
        delta = self.flow.report_for(self.flow.load(), "review")["details"]["review_analysis"]["delta"]
        self.assertEqual({k: v["count"] for k, v in delta.items()},
                         {"new": 1, "unchanged": 1, "resolved": 1, "not_reported": 1, "unclassified": 0})
        output = self.flow.directory / "artifacts/summary.md"
        self.cli("export", "--output", str(output))
        self.assertIn("check:analyze", output.read_text())

    def test_incomplete_analysis_cannot_pass_and_has_consistent_recovery_details(self):
        path = self.analyzer()
        atomic_json(path, {"coverage": {"status": "unavailable", "reason": "Analyzer binary is missing"}, "findings": []})
        result = self.cli("verify", expected=1)
        self.assertEqual(result["checks"][0]["analysis"]["coverage"]["status"], "unavailable")
        self.assertEqual(result["remaining"], ["unit"])
        output = self.flow.directory / "artifacts/recovery.json"
        self.cli("handoff", "--output", str(output))
        diagnostics = self.cli("status")["diagnostics"]
        self.assertEqual(self.cli("next")["diagnostics"], diagnostics)
        self.assertEqual(read_json(output)["diagnostics"], diagnostics)
        self.assertEqual(diagnostics["next_command"][-1], "verify-plan")
        self.assertEqual(diagnostics["blockers"][0]["reason"], "Analyzer binary is missing")

        atomic_json(path, {"coverage": {"status": "complete"}, "findings": [
            {"severity": "blocker", "message": "Static blocker", "resolved": True},
        ]})
        blocked = self.cli("run-check", "analyze", expected=1)
        self.assertEqual(blocked["exit_code"], 0)
        self.assertIn("blockers", blocked["error"])
        self.cli("run-check", "unit")
        self.assertEqual(self.cli("status")["diagnostics"]["blockers"][0]["receipt"], blocked["id"])

    def test_malformed_analyzer_output_is_recorded_as_a_failed_check(self):
        path = self.analyzer()
        path.parent.mkdir(parents=True, exist_ok=True)
        for report in (
            json.dumps({"coverage": {"status": "complete"}, "findings": [
                {"severity": "warning", "message": "\ud800"},
            ]}),
            '{"findings":' + '[' * 5000 + 'null' + ']' * 5000 + '}',
        ):
            with self.subTest(prefix=report[:60]):
                path.write_text(report)
                receipt = self.cli("run-check", "analyze", expected=1)
                self.assertEqual(receipt["status"], "failed")
                self.assertEqual(receipt["analysis"]["coverage"]["status"], "unavailable")

    def test_stale_evidence_has_a_repair_command_and_historical_report(self):
        self.review("probe", {"argv": [sys.executable, "-c", "print('probe')"]})
        self.cli("verify")
        self.cli("submit", "--result", str(self.body("review")))
        self.write("base.py", "def value():\n    return 1\n\n# later edit\n")
        diagnostics = self.cli("status")["diagnostics"]
        self.assertEqual(diagnostics["evidence"][-1]["status"], "historical")
        self.assertEqual(diagnostics["blockers"][0]["stage"], "review")
        self.assertEqual(diagnostics["next_command"][-4:-2], ["reopen", "review"])
