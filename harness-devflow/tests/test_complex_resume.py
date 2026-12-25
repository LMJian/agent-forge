"""Resume multi-module work from real Git and check receipts in disposable repositories."""
from pathlib import Path
from unittest.mock import patch

from harness import guidance, runner, worktrees
from harness.engine import Workflow
from harness.model import HarnessError
from harness.storage import atomic_json, read_json
from test_workflow import RepoCase


class ComplexResumeTests(RepoCase):
    def paired_wave(self):
        self.to_implement([{"id": "one", "acceptance": ["AC-1"]},
                           {"id": "two", "acceptance": ["AC-1"]}])

    def resume(self):
        return guidance.advance(Workflow(self.root, self.flow.task))

    def test_successful_git_exit_with_pending_merge_does_not_advance_wave(self):
        self.to_implement()
        _, receipt = self.implement_module()
        self.verify_module("core", receipt)
        branch = self.git("branch", "--show-current")
        self.git("config", f"branch.{branch}.mergeOptions", "--no-commit")
        with self.assertRaisesRegex(HarnessError, "merge"):
            worktrees.merge_wave(self.flow)
        pending = self.flow.load()
        self.assertEqual(pending["wave_index"], 0)
        self.assertEqual(pending["modules"]["core"]["status"], "verified")
        self.assertEqual(self.git("rev-parse", "MERGE_HEAD"), pending["modules"]["core"]["head"])
        self.assertEqual(self.resume()["action"]["kind"], "diagnose")
        self.git("commit", "--no-edit")
        self.assertEqual(worktrees.merge_wave(self.flow)["wave_index"], 1)
        self.assertEqual(self.resume()["action"]["kind"], "submit_stage")

    def test_checkout_shortcut_refuses_isolated_modules(self):
        self.to_implement()
        with self.assertRaisesRegex(HarnessError, "Expected one checkout module"):
            worktrees.prepare(self.flow, "core", checkout_only=True)
        self.assertEqual(self.flow.load()["modules"]["core"]["status"], "pending")
        self.assertFalse((self.root / ".harness/worktrees").exists())

    def test_resume_targets_the_failed_sibling(self):
        config = self.root / ".harness/project.json"
        cfg = read_json(config)
        cfg["host"] = {"available": ["delegation"]}
        atomic_json(config, cfg)
        self.commit("Allow two fixture modules at once")
        self.flow.sync_config("Parallel fixture")
        self.paired_wave()
        _, healthy = self.implement_module("one")
        other, failure = self.implement_module("two", fail=True)
        self.assertEqual((healthy["status"], failure["status"]), ("passed", "failed"))
        packet = self.resume()
        self.assertEqual(packet["module"], "two")
        self.assertEqual(set(packet["ready_modules"]), {"one", "two"})
        self.assertEqual(packet["worktree"], str(other))
        self.assertEqual(packet["diagnostics"]["next_command"][-3:], ["verify-plan", "--module", "two"])
        self.assertEqual(packet["diagnostics"]["blockers"][0]["module"], "two")
        self.write("feature_two.py", "def value():\n    return 2\n", root=other)
        self.commit("Fix second module", root=other)
        fixed = runner.run(self.flow, "check", "unit", module="two")
        self.assertEqual(fixed["status"], "passed")
        self.assertEqual(self.resume()["module"], "one")
        self.verify_module("one", healthy)
        self.verify_module("two", fixed)
        self.assertEqual(self.resume()["action"]["kind"], "merge_wave")
        self.assertEqual(worktrees.merge_wave(self.flow)["wave_index"], 1)

    def test_stale_sibling_blocks_wave_before_first_merge(self):
        self.paired_wave()
        base = self.git("rev-parse", "HEAD")
        for name in ("one", "two"):
            path, receipt = self.implement_module(name)
            self.verify_module(name, receipt)
        self.write("late.py", "unexpected = True\n", root=path)
        with self.assertRaisesRegex(HarnessError, "two changed after verification"):
            worktrees.merge_wave(self.flow)
        self.assertEqual(self.git("rev-parse", "HEAD"), base)
        self.assertEqual(self.flow.load()["modules"]["one"]["status"], "verified")
        packet = self.resume()
        self.assertEqual(packet["action"]["kind"], "diagnose")
        self.assertIn("two changed", packet["diagnostics"]["blockers"][0]["reason"])
        self.assertNotIn("merge-wave", packet["diagnostics"]["next_command"])

        # A later change between merges still needs the original per-module validation.
        (path / "late.py").unlink()
        save = self.flow.save

        def update_after_merge(state, event, **fields):
            save(state, event, **fields)
            if event == "module_merged" and fields["module"] == "one":
                self.write("late.py", "unexpected = True\n", root=path)

        with patch.object(self.flow, "save", side_effect=update_after_merge):
            with self.assertRaisesRegex(HarnessError, "two changed after verification"):
                worktrees.merge_wave(self.flow)
        self.assertEqual(self.flow.load()["modules"]["two"]["status"], "verified")

    def test_resume_only_after_conflict_resolution_commit(self):
        self.paired_wave()
        for name in ("one", "two"):
            path = Path(worktrees.prepare(self.flow, name)["worktree"])
            self.write("shared.txt", name + "\n", root=path)
            self.commit("Create competing versions", root=path)
            self.verify_module(name, runner.run(self.flow, "check", "unit", module=name))
        with self.assertRaises(HarnessError):
            worktrees.merge_wave(self.flow)
        self.assertEqual(self.flow.load()["modules"]["one"]["status"], "merged")
        packet = self.resume()
        self.assertEqual(packet["action"]["kind"], "diagnose")
        self.assertIn("merge", packet["diagnostics"]["blockers"][0]["reason"])
        self.write("shared.txt", "one\n")
        self.git("add", "shared.txt")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.resume()["action"]["kind"], "diagnose")
        with self.assertRaisesRegex(HarnessError, "merge"):
            worktrees.merge_wave(self.flow)
        self.git("commit", "--no-edit")
        self.assertEqual(self.resume()["action"]["kind"], "merge_wave")
        self.assertEqual(worktrees.merge_wave(self.flow)["wave_index"], 1)
        self.assertEqual(self.resume()["action"]["kind"], "submit_stage")
        self.assertEqual([e["module"] for e in self.flow.load()["events"] if e["action"] == "module_merged"],
                         ["one", "two"])
