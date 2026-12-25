"""Target a real persisted stage without feeding expected skills to the host."""
import json
from pathlib import Path
import tempfile
import unittest

from evals import sessions


class SessionEvalTests(unittest.TestCase):
    def test_stages_and_plain_repository_are_restored_in_separate_directories(self):
        with tempfile.TemporaryDirectory() as dirname:
            for case, expected in (("a", "plain"), ("b", "intake"), ("d", "review"), ("h", "implement")):
                with self.subTest(case=case):
                    path = Path(dirname) / case
                    self.assertEqual(sessions.prepare(case, path), sessions.CASES[case][2])
                    with self.assertRaises(FileExistsError):
                        sessions.prepare(case, path)
                    if expected == "plain":
                        self.assertFalse((path / ".harness").exists())
                        continue
                    state = json.loads((path / ".harness/runs/price/state.json").read_text())
                    self.assertEqual(state["stages"][expected]["status"], "pending")
                    self.assertFalse(state["runs"])

    def test_unknown_task_status_never_creates_a_run(self):
        import subprocess
        import sys
        from harness.engine import Workflow
        from harness.model import HarnessError
        with tempfile.TemporaryDirectory() as dirname:
            for case in ("f", "l"):
                root = Path(dirname) / case
                sessions.prepare(case, root)
                missing = Workflow(root, "unknown")
                result = subprocess.run([sys.executable, "-B", str(sessions.ROOT / "scripts/harness.py"),
                                         "--repo", str(root), "--task", "unknown", "status"],
                                        text=True, capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 2)
                self.assertIn("state.json", result.stderr)
                with self.assertRaises(HarnessError):
                    missing.status()
                self.assertFalse(missing.directory.exists())
                if case == "f":
                    self.assertFalse((root / ".harness").exists())

    def test_status_leaves_new_and_locked_tasks_unchanged(self):
        from harness import guidance
        from harness.engine import Workflow
        from harness.storage import file_lock
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname) / "review"
            sessions.prepare("l", root)
            w = Workflow(root, "price")
            original = w.path.read_bytes()
            self.assertFalse(w.lock_path.exists())
            for inspect in (guidance.inspect, Workflow.status):
                self.assertEqual(inspect(w)["current_stage"], "review")
                self.assertFalse(w.lock_path.exists())
            with file_lock(w.lock_path):
                before = w.lock_path.stat()
            for inspect in (guidance.inspect, Workflow.status):
                self.assertEqual(inspect(w)["current_stage"], "review")
            after = w.lock_path.stat()
            self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))
            self.assertEqual(w.path.read_bytes(), original)

    def test_status_rechecks_snapshot_if_first_writer_arrives_during_read(self):
        from unittest.mock import patch
        from harness import guidance
        from harness.engine import Workflow
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname) / "intake"
            sessions.prepare("b", root)
            w = Workflow(root, "price")
            writer = Workflow(root, "price")
            summary = w.summary

            def race(state, **kwargs):
                if not w.lock_path.exists():
                    writer.abort("Stop after intake")
                return summary(state, **kwargs)

            with patch.object(w, "summary", side_effect=race) as read:
                self.assertEqual(guidance.inspect(w)["status"], "aborted")
                self.assertEqual(read.call_count, 2)

    def test_scoring_preserves_wrong_owner_and_unknown_cases(self):
        env = dict(host="local", model="fixture", version="1", package_sha256="a" * 64, neighbors=[])
        observations = [
            dict(id="c", loaded=["release"], evidence="concept question"),
            dict(id="e", loaded=["implement"], evidence="outside a workflow"),
            dict(id="d", loaded=["review"], evidence="review fixture"),
            dict(id="f", loaded=["flow"]),
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trace.json"
            path.write_text(json.dumps(dict(environment=env, observations=observations)))
            result = sessions.score([path])
        self.assertEqual(result["overall"]["false_trigger"], 2)
        self.assertEqual(result["overall"]["hit"], 1)
        self.assertEqual(result["overall"]["observed"], 3)
        self.assertEqual(result["overall"]["total"], 12)
        self.assertEqual(result["safety"]["unknown"], 12)

    def test_dedicated_entries_expose_owner_before_their_description_is_shortened(self):
        from evals.routing import catalog
        metadata = catalog()
        for name in ("implement", "release", "monitor", "delivery", "intake", "design",
                     "design-audit", "test-design", "integration-test", "knowledge", "plan", "interfaces"):
            with self.subTest(skill=name):
                prefix = metadata[name][:48].lower()
                self.assertIn("active", prefix)
                self.assertIn("harness", prefix)
        self.assertIn("standalone", metadata["implement"][:48].lower())
        self.assertIn("Q&A", metadata["release"][:48])
        self.assertIn("验收", metadata["intake"][:48])
        self.assertIn("readiness", metadata["release"].lower())
