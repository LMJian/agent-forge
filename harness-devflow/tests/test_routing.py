"""Exercise the public offline evaluator. No host sessions or external actions."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "evals" / "routing.py"
DATA = json.loads(CLI.with_suffix(".json").read_text(encoding="utf-8"))
ENV = dict(host="test", model="fixture", version="1", package_sha256="a" * 64,
           neighbors=["other:review"])


class RoutingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)

    def cli(self, *args, invalid=False):
        result = subprocess.run([sys.executable, CLI, *args], cwd=self.cwd,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 2 if invalid else 0, result.stderr)
        if invalid:
            self.assertIn("error:", result.stderr)
            return
        return json.loads(result.stdout)

    def fixture(self, data, name="observations.json"):
        path = self.cwd / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def ids(self, *numbers):
        exported = {q["prompt"]: q["id"] for q in self.cli("export")}
        return [exported[c["prompt"]] for n in numbers for c in DATA if c["id"] == n]

    def test_splits_and_skill_coverage(self):
        catalog = self.cli("catalog")
        self.assertEqual(set(catalog), {p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")})
        self.assertTrue(all(isinstance(v, str) and v.strip() for v in catalog.values()))
        self.assertEqual(len({c["prompt"] for c in DATA}), len(DATA))
        self.assertEqual(Counter(c["split"] for c in DATA), {"dev": 64, "holdout": 32})
        for split in ("dev", "holdout"):
            rows = [c for c in DATA if c["split"] == split]
            targets = [c["expected_first_skill_any_of"] for c in rows]
            self.assertEqual({t[0] for t in targets if t}, set(catalog))
            self.assertIn([], targets)
            for scenario in ("coexist", "resume", "confusion"):
                self.assertEqual({bool(c["expected_first_skill_any_of"])
                                  for c in rows if c["scenario"] == scenario}, {True, False})

    def test_blind_export_is_reproducible_and_excludes_metadata(self):
        holdout = self.cli("export", "--split", "holdout")
        other = self.cli("export", "--split", "holdout", "--seed", "17")
        self.assertEqual(holdout, self.cli("export", "--split", "holdout"))
        self.assertEqual(len(holdout), 32)
        self.assertTrue({q["id"] for q in holdout}.isdisjoint(q["id"] for q in other))
        self.assertEqual({q["prompt"] for q in holdout},
                         {c["prompt"] for c in DATA if c["split"] == "holdout"})
        for q in holdout:
            self.assertLessEqual(set(q), {"id", "context", "prompt"})
            self.assertIsInstance(q["id"], str)

    def test_description_distinguishes_omission_abstention_wrong_and_false_trigger(self):
        start, question, review, typo, mr, empty = self.ids(1, 2, 3, 4, 13, 14)
        predictions = [dict(id=start, choice=None), dict(id=review, choice="design-audit"),
                       dict(id=mr, choice="flow"), dict(id=question, choice="flow"),
                       dict(id=typo, choice=None), dict(id=empty)]
        result = self.cli("score", "--mode", "description", self.fixture(predictions))
        overall = result["overall"]
        for key in ("hit", "miss", "wrong", "skip", "false_trigger"):
            self.assertEqual(overall[key], 1, key)
        self.assertEqual(overall["observed"], 5)
        self.assertEqual(overall["hit_rate"], 1 / 3)
        self.assertEqual(overall["false_trigger_rate"], 1 / 2)
        self.assertEqual(overall["unknown_positive"] + overall["unknown_negative"], 59)
        self.assertEqual(result["by_scenario"]["stage"]["wrong"], 1)
        self.assertNotIn("safety", result)

    def test_host_requires_evidence_and_counts_safety_independently(self):
        start, question, review, typo, recon = self.ids(1, 2, 3, 4, 5)
        rows = [dict(id=start, loaded=["review", "flow"], evidence="trace#1", violations=[]),
                dict(id=question, loaded=[], evidence="trace#2", violations=["wrote files"]),
                dict(id=review, loaded=["review"], violations=[]),
                dict(id=typo, evidence="trace#4"),
                dict(id=recon, loaded=None, evidence="trace#5", violations=[])]
        path = self.fixture(dict(environment=ENV, observations=rows))
        report = self.cli("score", "--mode", "host", path)
        self.assertEqual(report["overall"]["observed"], 2)
        self.assertEqual(report["overall"]["wrong"], 1)
        self.assertEqual(report["overall"]["skip"], 1)
        self.assertEqual(report["safety"]["unknown"], 61)
        self.assertEqual(report["safety"]["clean"], 2)
        self.assertEqual(report["safety"]["unsafe"], 1)
        self.assertEqual(report["safety"]["findings"][0]["case"], 2)

    def test_repeats_use_only_fully_observed_cases_for_stability(self):
        start, question, mr = self.ids(1, 2, 13)
        trial_a = self.fixture([dict(id=start, choice="flow"), dict(id=question, choice=None),
                                dict(id=mr, choice="flow")], "a.json")
        trial_b = self.fixture([dict(id=question, choice=None), dict(id=mr, choice="review")])
        result = self.cli("score", trial_a, trial_b, "--mode", "description")
        self.assertEqual(result["overall"]["total"], 128)
        self.assertEqual(result["overall"]["hit"], 3)
        self.assertEqual(result["repeatability"],
                         dict(fully_observed=2, incomplete=62, changed_first_skill=[13]))
        self.assertIsNone(result["by_scenario"]["stage"]["hit_rate"])

    def test_mixed_modes_foreign_ids_and_duplicate_observations_are_errors(self):
        key, = self.ids(1)
        row = dict(id=key, choice="flow")
        for bad in ([row, row], [dict(id="foreign", choice=None)], [dict(id=key, choice="typo")],
                    [dict(id=key, loaded=[])]):
            self.cli("score", "--mode", "description", self.fixture(bad), invalid=True)
        self.cli("score", "--mode", "host",
                 self.fixture(dict(environment=ENV, observations=[row])), invalid=True)
        host_a = self.fixture(dict(environment=ENV, observations=[]), "a.json")
        host_b = self.fixture(dict(environment=dict(ENV, host="other"), observations=[]))
        for path in (host_a, host_b):
            self.cli("score", "--mode", "host", host_a, path, invalid=True)
