"""Read-only answers need verified task context, not speculative code scans."""
from pathlib import Path
from unittest.mock import patch

from harness import git as vcs, guidance, review_scope
from harness.engine import Workflow
from harness.storage import atomic_json, read_json
import test_host_execution as support
from test_workflow import RepoCase


class ReadOnlyInspectTests(RepoCase):
    cli = support.PortableExecutionTests.cli

    def review(self):
        self.flow.abort("Test an existing diff")
        self.flow = Workflow(self.root, "amount")
        self.write("api/amount.go", "package api\nconst Minimum = -1\n")
        self.write("client/amount.ts", "export const minimum = 0;\n")
        self.cli("start-review", "--base", "main", "--goal", "核对 API 和前端的金额下限",
                 "--acceptance", "Aceptar cero, rechazar negativos", "--target", "local")

    def compare(self):
        before = self.flow.path.read_bytes()
        brief = self.cli("status", "--brief")
        full = self.cli("status", "--packet")
        self.assertTrue(brief["read_only"])
        self.assertEqual((brief["stage"], brief["status"], brief["action"]),
                         (full["stage"], full["status"], full["action"]["kind"]))
        self.assertEqual(brief["blockers"], full["diagnostics"]["blockers"])
        self.assertEqual(self.flow.path.read_bytes(), before)
        return brief

    def test_review_recovers_contract_without_diff_scope_or_untracked_files(self):
        self.review()
        before = self.flow.path.read_bytes()
        with patch.object(vcs, "git", wraps=vcs.git) as git, \
                patch.object(review_scope, "inventory", wraps=review_scope.inventory) as inventory:
            brief = self.cli("status", "--brief")
        self.assertEqual({c.args[1] for c in git.call_args_list}, {"rev-parse"})
        inventory.assert_not_called()
        self.assertEqual(brief["review_context"]["base_sha"], self.git("rev-parse", "main"))
        self.assertEqual(brief["review_context"]["acceptance"], ["Aceptar cero, rechazar negativos"])
        self.assertEqual(brief["goal"], "核对 API 和前端的金额下限")
        self.assertEqual(brief["branch"], self.git("branch", "--show-current"))
        self.assertEqual(brief["repository"], str(self.root))
        self.assertFalse(self.flow.lock_path.exists())
        self.assertEqual(self.flow.path.read_bytes(), before)
        self.assertEqual(self.compare(), brief)

    def test_verified_receipt_still_rechecks_code_and_fresh_blockers(self):
        self.review()
        self.cli("next")
        receipt = self.cli("run-check", "unit")
        self.assertEqual(receipt["status"], "passed")
        self.assertFalse(self.compare()["blockers"])
        self.write("client/amount.ts", "export const minimum = -1;\n")
        blocked = self.compare()
        self.assertEqual(blocked["blockers"][0]["receipt"], receipt["id"])
        self.assertIn("Stale", blocked["blockers"][0]["reason"])

    def test_approval_and_config_drift_remain_visible(self):
        self.to_approval()
        pending = self.compare()
        self.assertEqual(pending["action"], "approval")
        self.assertTrue(pending["blockers"])
        path = self.root / ".harness/project.json"
        config = read_json(path)
        config["checks"]["unit"]["timeout_seconds"] = 180
        atomic_json(path, config)
        stale = self.compare()
        self.assertEqual(stale["action"], "repair_evidence")
        self.assertIn("configuration", [item["stage"] for item in stale["blockers"]])

    def test_implementation_review_uses_verified_intake_and_pinned_base(self):
        self.flow.configure_flow({"isolation": "checkout"}, "Stay in this fixture")
        self.to_implement()
        _, receipt = self.implement_module()
        self.verify_module("core", receipt)
        self.finish("implement")
        review = self.compare()
        self.assertEqual(review["stage"], "review")
        self.assertEqual(review["review_context"]["base_sha"], self.git("rev-parse", "main"))
        self.assertEqual(review["review_context"]["acceptance"], ["AC-1"])
        state = self.flow.load()
        intake = self.flow.report_for(state, "intake")
        Path(intake["artifacts"][0]).write_text("Different agreement")
        stale = self.compare()
        self.assertEqual(stale["action"], "repair_evidence")
        self.assertNotIn("acceptance", stale.get("review_context", {}))

    def test_read_only_entry_leaves_formal_references_on_demand(self):
        skill = Path(guidance.__file__).resolve().parents[1] / "skills/review/SKILL.md"
        content = skill.read_text()
        self.assertIn("status --brief", content)
        self.assertIn("../../scripts/harness.py", content)
        self.assertEqual(content.count("]("), 1)
        full = (skill.parent / "references/formal.md").read_text()
        for obligation in ("design-check", "review-scope", "behavior-review.md", "engineering-budgets.md",
                           "review-criteria.md", "review_preparation"):
            self.assertIn(obligation, full)
