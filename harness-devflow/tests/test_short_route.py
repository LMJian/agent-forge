"""The short path composes the real checks and transitions, never a second approval policy."""
from unittest.mock import patch

import test_codex_flow as support
from harness.engine import Workflow
from harness.storage import atomic_json, read_json
from test_workflow import RepoCase, engineering_assessment


class ShortRouteTests(RepoCase):
    cli = support.CodexFlowTests.cli
    body = support.CodexFlowTests.body

    def setUp(self):
        super().setUp()
        # Use the same trusted local check as the ordinary route.
        self.flow.abort("New task for CLI test")
        config = read_json(self.root / ".harness/project.json")
        config["workflow"] = {"profile": "codex", "isolation": "checkout"}
        config["stage_checks"] = {"review": ["unit"], "integration": []}
        config["checks"]["unit"].update(proof="runtime", reuse={
            "context_files": [], "max_age_seconds": 1800, "across_stages": True,
            "assumptions": "Pure deterministic fixture"})
        atomic_json(self.root / ".harness/project.json", config)
        self.commit("Use local short route")
        self.flow = Workflow(self.root, "codex")
        self.artifact = self.write(".harness/runs/codex/artifacts/decision.md", "Keep value=1 and add flag=2")
        self.path = self.root / ".harness/runs/codex/artifacts/module.json"

    def start_packet(self, *options):
        packet = self.cli("start", "--goal", "Expose a new flag", "--next", *options)
        self.assertEqual(packet["stage"], "intake")
        report = packet["result_template"]
        report.update(summary="Add flag=2 without changing value=1", artifacts=[str(self.artifact)])
        d = report["details"]
        d.update(approach="Add a separate constant", verification="Check the public flag",
                 engineering=engineering_assessment(),
                 feasibility={"assessment": "Local constants have known behavior", "risks": []})
        d["journey"].update(entry="Import flag", terminal_outcome="The consumer reads 2")
        d["journey"]["steps"][0].update(proof="runtime", outcome="The public flag is 2")
        d["scenarios"][0].update(environment="Local Python", procedure="Read the new flag",
                                 oracle="Independent product expectation", expected="Returns 2")
        d["tasks"]["core"][0].update(summary="Add the public flag", verification="Assert flag == 2")
        source = self.path.with_name("input.json")
        atomic_json(source, report)
        return self.cli("submit", "--result", str(source), "--prepare")

    def module(self, value=2, **extra):
        self.write("flag.py", f"flag = {value}\n")
        self.write("tests/test_flag.py", "from unittest import TestCase\nfrom flag import flag\n"
                   "class TestFlag(TestCase):\n    def test_flag(self): self.assertEqual(flag, 2)\n")
        body = dict(status="pass", summary="Implemented flag and regression", artifacts=[str(self.artifact)],
                    acceptance=["AC-1"], completed_tasks=["implement"], findings=[])
        atomic_json(self.path, {**body, **extra})

    def finish(self, expected=0):
        return self.cli("submit-module", "core", "--result", str(self.path), "--verify-and-finish", expected=expected)

    def test_changed_report_is_not_attached_to_passing_checks(self):
        from harness.verification import verify
        self.start_packet()
        self.module()

        def edit_report_after_verification(workflow, module):
            result = verify(workflow, module)
            atomic_json(self.path, {**read_json(self.path), "summary": "Changed after verification"})
            return result

        with patch("harness.verification.verify", side_effect=edit_report_after_verification):
            self.assertIn("body changed", self.finish(2)["error"])
        self.assertEqual(self.flow.load()["modules"]["core"]["status"], "running")
        self.assertEqual(self.cli("next")["stage"], "implement")

    def test_five_commands_finish_only_after_explicit_review(self):
        packet = self.start_packet()
        self.assertEqual(packet["action"]["kind"], "implement_task")
        self.assertEqual(packet["worktree"], str(self.root))
        self.module()
        review = self.finish()
        self.assertEqual(review["stage"], "review")
        self.assertEqual(review["module_verification"]["executed"], 1)
        self.assertEqual(self.flow.load()["stages"]["implement"]["status"], "done")
        unverified = self.body("review")
        self.assertEqual(self.cli("submit", "--result", str(unverified), expected=2)["status"], "blocked")
        self.assertEqual(self.cli("verify")["reused"], 1)
        self.assertEqual(self.cli("submit", "--result", str(unverified), "--next")["status"], "complete")

    def test_failed_check_stops_before_module_submission(self):
        self.start_packet()
        self.module(value=1)
        failed = self.finish(expected=1)
        self.assertEqual(failed["checks"][0]["status"], "failed")
        self.assertEqual(self.flow.load()["modules"]["core"]["status"], "running")
        self.module()
        self.assertEqual(self.finish()["stage"], "review")

    def test_reject_foreign_receipts_incomplete_coverage_and_blockers_before_checks(self):
        self.start_packet()
        for bad in ({"checks": ["invented"]}, {"acceptance": ["AC-2"]}, {"completed_tasks": []},
                    {"findings": [{"severity": "blocker", "message": "Regression"}]}):
            with self.subTest(bad=bad):
                self.module(**bad)
                self.assertEqual(self.finish(2)["status"], "blocked")
                self.assertFalse(self.flow.load()["runs"])

    def test_guided_mode_never_uses_automatic_checkout(self):
        packet = self.start_packet("--assistance", "guided")
        self.assertEqual(packet["action"]["kind"], "prepare_module")
        self.cli("prepare-module", "core")
        self.module()
        self.assertIn("autonomous", self.finish(2)["error"])
        self.assertFalse(self.flow.load()["runs"])

    def test_approval_stops_preparation(self):
        packet = self.start_packet("--enable", "design_approval")
        self.assertEqual(packet["action"]["kind"], "approval")
        self.assertEqual(packet["stage"], "design_approval")
        self.assertEqual(self.flow.load()["modules"], {})

    def test_failed_followup_advises_resume_instead_of_resubmission(self):
        from harness.model import HarnessError
        self.start_packet()
        self.module()
        with patch("harness.guidance.advance", side_effect=HarnessError("Transient read failure")):
            self.assertIn("Do not resubmit", self.finish(2)["error"])
        self.assertEqual(self.cli("next")["stage"], "review")
        self.assertEqual(len(self.flow.load()["runs"]), 1)
