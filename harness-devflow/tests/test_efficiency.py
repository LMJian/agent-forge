"""Existing-change delivery, conservative receipt reuse and scoped context with real Git."""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from harness import gates, guidance, runner, verification
from harness import git as vcs
from harness.context import acknowledge, references
from harness.engine import Workflow
from harness.model import HarnessError
from harness.reuse import reuse
from harness import reuse as check_reuse
from harness.storage import atomic_json, read_json
import test_host_execution as support
from test_workflow import RepoCase


class ExistingChangesTests(RepoCase):
    cli = support.PortableExecutionTests.cli
    body = support.PortableExecutionTests.body

    def setUp(self):
        super().setUp()
        self.flow.abort("Switch fixture to reviewing existing changes")
        config = read_json(self.root / ".harness/project.json")
        config["stage_checks"]["integration"] = []
        config["workflow"] = {}
        config["checks"]["unit"]["reuse"] = {
            "context_files": [".local-toolchain"], "max_age_seconds": 7200,
            "assumptions": "Offline stdlib-only tests; independent of Git history and HARNESS variables"}
        atomic_json(self.root / ".harness/project.json", config)
        self.write(".gitignore", "__pycache__/\n*.pyc\n.local-toolchain\n")
        self.write(".local-toolchain", "fixture-runtime-1")
        self.commit("Configure deterministic local review")
        self.flow = Workflow(self.root, "existing")

    def start_review(self, target="local"):
        return self.cli("start-review", "--goal", "Review existing value behavior", "--base", "main",
                        "--acceptance", "base.value remains 1", "--target", target)

    def check(self):
        self.cli("next")
        return self.cli("run-check", "unit")

    def finish_review(self):
        return self.cli("submit", "--result", str(self.body("review")))

    def test_reusable_check_ignores_only_unavailable_call_metadata(self):
        self.write("tests/test_env.py", "import os, unittest\nclass Env(unittest.TestCase):\n"
                   "    def test_visible(self):\n"
                   "        self.assertNotIn('CODEX_TOOL_CALL_ID', os.environ)\n"
                   "        self.assertEqual(os.environ['FIXTURE_MODE'], 'test')\n")
        self.start_review()
        with patch.dict(os.environ, CODEX_TOOL_CALL_ID="first", FIXTURE_MODE="test"):
            receipt = self.check()
            self.assertEqual(receipt["status"], "passed")
        with patch.dict(os.environ, CODEX_TOOL_CALL_ID="second", FIXTURE_MODE="test"):
            self.assertEqual(self.finish_review()["status"], "complete")
        with patch.dict(os.environ, CODEX_TOOL_CALL_ID="second", FIXTURE_MODE="different"):
            self.assertEqual(self.cli("status")["status"], "stale")

    def test_existing_dirty_diff_starts_directly_at_review_without_fake_history(self):
        self.write("note.txt", "An existing uncommitted change\n")
        result = self.start_review()
        self.assertEqual(result["active_stages"], ["review"])
        packet = self.cli("next")
        self.assertEqual(packet["review_context"]["acceptance"], ["base.value remains 1"])
        self.assertTrue(packet["initial_dirty"])
        self.assertEqual(self.check()["status"], "passed")
        self.assertEqual(self.finish_review()["status"], "complete")
        state = self.flow.load()
        self.assertFalse(state["modules"])
        self.assertNotIn("report", state["stages"]["implement"])

    def test_review_only_design_decision_uses_blocker_and_artifact_not_development_gate(self):
        self.start_review()
        rejected = self.cli("configure-flow", "--enable", "design_approval", "--reason",
                            "Exercise review-only scope", expected=2)
        self.assertIn("cannot select development stages", str(rejected))
        self.assertEqual(self.check()["status"], "passed")
        proposal = self.write(".harness/runs/existing/artifacts/proposal.md",
                              "Proposed optional limit:int, default 20, max 100; no storage change.\n"
                              "Decision pending; no interface change has been implemented.\n")
        finding = {"severity": "blocker", "message": "Material API proposal needs an actual user decision",
                   "resolved": False}
        body = self.body("review", artifacts=[str(proposal)], findings=[finding])
        denied = self.cli("submit", "--result", str(body), expected=2)
        self.assertIn("Unresolved blocker", str(denied))
        self.assertEqual(self.flow.load()["stages"]["review"]["status"], "running")
        proposal.write_text(proposal.read_text() +
                            "Fixture user explicitly approves this proposal: optional limit, default 20, max 100.\n")
        body = self.body("review", artifacts=[str(proposal)], findings=[{
            **finding, "resolved": True, "resolution": "Fixture user's scoped decision is recorded in proposal.md"}])
        self.assertEqual(self.cli("submit", "--result", str(body))["status"], "complete")
        state = self.flow.load()
        self.assertFalse(state["workflow"]["enabled"]["design_approval"])
        self.assertNotIn("approval", state["stages"]["design_approval"])
        self.assertFalse(state["modules"])

    def test_push_only_uses_real_bare_remote_and_verifies_exact_head(self):
        remote = self.root.parent / (self.root.name + "-remote.git")
        import shutil
        self.addCleanup(shutil.rmtree, remote, True)
        self.git("init", "--bare", str(remote))
        self.git("remote", "add", "fixture", str(remote))
        config = read_json(self.root / ".harness/project.json")
        config["adapters"]["push"] = {"argv": [sys.executable, "{plugin_root}/adapters/git_push.py", "--remote", "fixture"],
                                        "effect": "external"}
        atomic_json(self.root / ".harness/project.json", config)
        self.commit("Configure explicit local bare remote")
        self.start_review("pushed")
        self.check()
        self.assertEqual(self.finish_review()["current_stage"], "push")
        gates.install(self.root, Path(__file__).resolve().parents[1])
        self.cli("next")
        denied = self.cli("run-adapter", "push", expected=2)
        self.assertIn("authorization", str(denied))
        with patch.dict(os.environ, {"PATH": os.environ["PATH"] + os.pathsep + str(self.root)}):
            refused = self.cli("run-adapter", "push", "--authorization", "Push fixture", expected=2)
            self.assertIn("environment", str(refused))
        self.assertEqual(self.git("ls-remote", "fixture"), "")
        receipt = self.cli("run-adapter", "push", "--authorization", "Push this fixture to its temporary bare remote")
        self.assertEqual(receipt["status"], "passed", receipt)
        self.assertEqual(receipt["response"]["remote_head"], vcs.head(self.root))
        self.assertEqual(self.cli("submit", "--result", str(self.body("push")))["status"], "complete")
        self.assertEqual(self.git("ls-remote", "fixture", "refs/heads/feature/example").split()[0], vcs.head(self.root))
        self.assertFalse(self.flow.load()["workflow"]["enabled"]["pr"])

    def test_commit_identical_tested_bytes_reuses_check_but_requires_new_review(self):
        self.write("note.txt", "Already tested bytes\n")
        self.start_review("pushed")
        receipt = self.check()
        self.finish_review()
        self.commit("Commit the exact reviewed bytes")
        with self.assertRaises(HarnessError):
            gates.gate(self.flow)
        self.flow.reopen("review", "Reassess the final commit with unchanged deterministic test inputs")
        self.cli("next")
        copied = self.cli("reuse-check", "unit", "--from", receipt["id"])
        self.assertEqual(copied["reused_from"], receipt["id"])
        self.assertEqual(copied["finished_at"], receipt["finished_at"])
        self.finish_review()
        self.assertEqual(gates.gate(self.flow)["head"], vcs.head(self.root))
        with self.assertRaisesRegex(HarnessError, "running local .*stage"):
            reuse(self.flow, "unit", receipt["id"])

    def test_changed_code_ignored_inputs_environment_and_logs_each_reject_reuse(self):
        self.start_review()
        receipt = self.check()
        self.write("extra.txt", "new input")
        with self.assertRaisesRegex(HarnessError, "inputs"):
            reuse(self.flow, "unit", receipt["id"])
        (self.root / "extra.txt").unlink()
        self.write(".local-toolchain", "fixture-runtime-2")
        with self.assertRaisesRegex(HarnessError, "inputs"):
            reuse(self.flow, "unit", receipt["id"])
        self.write(".local-toolchain", "fixture-runtime-1")
        with patch.dict(os.environ, {"HARNESS_FIXTURE_NONDETERMINISM": "excluded", "TEST_MODE": "changed"}):
            with self.assertRaisesRegex(HarnessError, "environment"):
                reuse(self.flow, "unit", receipt["id"])
        Path(receipt["stderr"]).write_text("tampered check log")
        with self.assertRaisesRegex(HarnessError, "Artifact changed"):
            reuse(self.flow, "unit", receipt["id"])

    def test_inherited_push_environment_cannot_mask_real_path_changes(self):
        self.start_review("pushed")
        receipt = self.check()
        self.finish_review()
        stale = json.dumps({k: os.environ[k] for k in gates.PUSH_VARS if k in os.environ})
        with patch.dict(os.environ, HARNESS_STAGE="push", HARNESS_PUSH_ENV=stale,
                        GIT_EXEC_PATH=self.git("--exec-path"), PATH=os.environ["PATH"] + os.pathsep + str(self.root)):
            with self.assertRaisesRegex(HarnessError, "environment"):
                gates.gate(self.flow)
            sha = vcs.head(self.root)
            with self.assertRaisesRegex(HarnessError, "environment"):
                gates.check_push(self.root, f"refs/heads/feature/example {sha} refs/heads/feature/example {sha}")
            self.flow.reopen("review", "Check the changed environment")
            self.cli("next")
            with self.assertRaisesRegex(HarnessError, "environment"):
                reuse(self.flow, "unit", receipt["id"])

    def test_reuse_does_not_renew_expiry_or_hide_changed_inputs_at_delivery(self):
        from datetime import datetime, timedelta, timezone
        self.start_review("pushed")
        receipt = self.check()
        with patch("harness.reuse.datetime") as clock:
            clock.now.return_value = datetime.now(timezone.utc) + timedelta(days=2)
            clock.fromisoformat.side_effect = datetime.fromisoformat
            with self.assertRaisesRegex(HarnessError, "expired"):
                reuse(self.flow, "unit", receipt["id"])
        reuse(self.flow, "unit", receipt["id"])
        self.finish_review()
        self.write(".local-toolchain", "changed after review")
        with self.assertRaisesRegex(HarnessError, "inputs"):
            gates.gate(self.flow)

    def test_a_later_failed_check_prevents_reusing_an_older_pass(self):
        self.start_review()
        passed = self.check()
        self.write("base.py", "def value():\n    return 2\n")
        self.assertEqual(runner.run(self.flow, "check", "unit")["status"], "failed")
        self.write("base.py", "def value():\n    return 1\n")
        with self.assertRaisesRegex(HarnessError, "newer failed"):
            reuse(self.flow, "unit", passed["id"])
        with self.assertRaisesRegex(HarnessError, "newer failed"):
            self.flow.complete("review", str(self.report("review", checks=[passed["id"]])))

    def test_submission_selects_the_latest_check_for_each_command(self):
        self.start_review()
        self.check()
        newest = self.check()
        self.finish_review()
        report = self.flow.report_for(self.flow.load(), "review")
        self.assertEqual(report["checks"], [newest["id"]])

    def test_task_load_reads_branch_and_repository_together_and_rechecks_each_time(self):
        self.start_review()
        self.git("tag", "feature/example")
        with patch.object(vcs, "git", wraps=vcs.git) as calls:
            self.assertEqual(self.flow.load()["branch"], "feature/example")
        self.assertEqual(calls.call_count, 1)
        self.git("checkout", "-b", "other")
        with self.assertRaisesRegex(HarnessError, "owning checkout"):
            self.flow.load()
        self.assertEqual(self.flow.load(branch_check=False)["branch"], "feature/example")

    def test_reusable_inputs_keep_legacy_digest_with_deleted_and_large_files_and_links(self):
        from hashlib import sha256
        (self.root / "base.py").unlink()
        self.write(" payload", "x" * (1024 * 1024 + 3))
        (self.root / "dangling").symlink_to("not-present")
        names = vcs.git(self.root, "ls-files", "--cached", "--others", "--exclude-standard", "-z",
                        "--", ".", *vcs.EXCLUDES, strip=False)
        expected = sha256()
        for name in sorted(set(names.split("\0")) - {"", "base.py"}):
            path = self.root / name
            expected.update(os.fsencode(name) + b"\0")
            if name == "dangling":
                expected.update(b"link\0not-present\0")
            else:
                expected.update(b"exec\0" if path.stat().st_mode & 0o111 else b"file\0")
                expected.update(sha256(path.read_bytes()).digest())
        self.assertEqual(vcs.content_fingerprint(self.root), expected.hexdigest())

    def test_content_identity_tracks_modes_and_preserves_unusual_filenames(self):
        self.write(" leading name.txt", "same bytes\n")
        before = vcs.content_fingerprint(self.root)
        self.commit("Commit existing input bytes")
        self.assertEqual(vcs.content_fingerprint(self.root), before)
        file = self.root / " leading name.txt"
        file.chmod(file.stat().st_mode | 0o111)
        self.assertNotEqual(vcs.content_fingerprint(self.root), before)

    def test_code_fingerprint_detects_edits_to_untracked_whitespace_names(self):
        for name in (" leading.txt", "\tleading.txt", "\nleading.txt", "\rleading.txt"):
            with self.subTest(name=name):
                path = self.write(name, "original bytes\n")
                before = vcs.fingerprint(self.root)
                path.write_text("changed bytes\n")
                self.assertNotEqual(vcs.fingerprint(self.root), before)
                path.unlink()

    def test_code_fingerprint_detects_staged_edits_hidden_by_the_worktree(self):
        file = self.root / "base.py"
        original = file.read_text()
        prior = vcs.fingerprint(self.root)
        for value in (2, 3):
            file.write_text(f"def value():\n    return {value}\n")
            self.git("add", "base.py")
            file.write_text(original)
            self.assertEqual(self.git("diff", "HEAD"), "")
            current = vcs.fingerprint(self.root)
            self.assertNotEqual(current, prior)
            prior = current

    def test_remote_review_packet_prepares_commit_before_final_verification(self):
        self.write("note.txt", "Review this existing change\n")
        self.start_review("pushed")
        preparation = self.cli("next")["review_preparation"]
        self.assertTrue(preparation["commit_before_verification"])
        self.assertTrue(preparation["dirty"])
        self.commit("Prepare the final reviewed commit")
        self.assertFalse(self.cli("next")["review_preparation"]["dirty"])

    def test_history_candidates_share_one_input_snapshot_per_query(self):
        self.start_review()
        for _ in range(3):
            latest = self.check()
        changed = self.write("changed.txt", "New verification input\n")
        with patch.object(check_reuse, "inputs", wraps=check_reuse.inputs) as hashed:
            first = self.cli("verify-plan")
        self.assertIsNone(first["checks"][0]["reuse_from"])
        self.assertEqual(hashed.call_count, 1)
        changed.unlink()
        with patch.object(check_reuse, "inputs", wraps=check_reuse.inputs) as hashed:
            second = self.cli("verify-plan")
        self.assertEqual(second["checks"][0]["reuse_from"], latest["id"])
        self.assertEqual(hashed.call_count, 1)

    def test_another_checkout_failure_does_not_supersede_this_check(self):
        self.start_review()
        passed = self.check()
        state = self.flow.load()
        state["runs"].append({**passed, "id": "another-checkout-failure", "status": "failed", "cwd": str(self.root / "other-checkout")})
        source = check_reuse.validate_source(self.flow, state, "unit", passed["id"])
        self.assertEqual(source["id"], passed["id"])

    def test_stage_specific_failure_does_not_invalidate_another_stage(self):
        self.start_review()
        passed = self.check()
        state = self.flow.load()
        state["runs"].append({**passed, "id": "different-stage-failure", "status": "failed", "stage": "integration"})
        check_reuse.validate_receipt(self.flow, state, passed)
        state["config"]["checks"]["unit"]["reuse"]["across_stages"] = True
        with self.assertRaisesRegex(HarnessError, "newer failed"):
            check_reuse.validate_receipt(self.flow, state, passed)

    def test_failed_integration_check_can_run_fresh_without_reopening_review(self):
        config_path = self.root / ".harness/project.json"
        config = read_json(config_path)
        config["stage_checks"]["integration"] = ["unit"]
        config["checks"]["unit"]["reuse"]["across_stages"] = True
        atomic_json(config_path, config)
        self.commit("Select an integration check using the same declared inputs")
        self.start_review()
        passed = self.check()
        self.finish_review()
        self.flow.enter("integration")
        with patch("harness.runner.executors.execute", return_value={
            "exit_code": 1, "timed_out": False, "outcome": "completed",
        }):
            failed = verification.verify(self.flow, fresh=True)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(self.flow.status()["status"], "stale")
        with self.assertRaisesRegex(HarnessError, "newer failed"):
            gates.gate(self.flow)

        self.write(".local-toolchain", "different input")
        with self.assertRaisesRegex(HarnessError, "inputs"):
            verification.verify(self.flow)
        self.write(".local-toolchain", "fixture-runtime-1")
        retried = verification.verify(self.flow)
        self.assertEqual((retried["status"], retried["executed"], retried["reused"]), ("passed", 1, 0))
        self.assertIsNone(retried["checks"][0]["reused_from"])
        self.assertEqual(self.flow.status()["stages"]["review"], "done")
        state = self.flow.load()
        self.assertEqual(self.flow.report_for(state, "review")["checks"], [passed["id"]])
        with self.assertRaisesRegex(HarnessError, "newer failed"):
            check_reuse.validate_source(self.flow, state, "unit", passed["id"])
        self.assertEqual(self.cli("submit", "--result", str(self.body("integration")))["status"], "complete")


class ScopedContextTests(RepoCase):
    def test_stage_context_filters_history_and_reports_read_freshness(self):
        self.to_approval()
        self.flow.approve("design_approval", "fixture", "Approve fixture")
        self.flow.skip("interfaces", "No interface changes")
        self.plan_tasks()
        self.flow.enter("implement")
        packet = guidance.packet(self.flow, self.flow.load())
        self.assertNotIn("design_audit", {r["stage"] for r in packet["inputs"]})
        self.assertIn("design_audit", {r["stage"] for r in references(self.flow, self.flow.load(), all_inputs=True)})
        design = next(r for r in packet["inputs"] if r["stage"] == "design")
        self.assertEqual(design["read_status"], "unread")
        acknowledge(self.flow, design["content_id"])
        again = guidance.packet(self.flow, self.flow.load())
        self.assertEqual(next(r for r in again["inputs"] if r["stage"] == "design")["read_status"], "unchanged")
        with self.assertRaisesRegex(HarnessError, "Unknown or changed"):
            acknowledge(self.flow, "not-a-current-content-id")
        self.flow.reopen("design", "Update design after a new finding")
        self.flow.enter("design")
        report = self.report("design")
        body = read_json(report)
        body["details"] = {"designs": {"core": body["artifacts"][0]}}
        atomic_json(report, body)
        self.flow.complete("design", str(report))
        changed = references(self.flow, self.flow.load())
        self.assertEqual(next(r for r in changed if r["stage"] == "design")["read_status"], "changed")
