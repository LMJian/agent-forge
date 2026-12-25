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
        self.assertIn("standalone", metadata["implement"].lower())
        self.assertIn("readiness", metadata["release"].lower())
