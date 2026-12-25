"""Executable behavior probes stay independent of candidate assertions and checkout state."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from evals import complex as lab


class ComplexEvalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_originals_pass_public_smoke_but_fail_hidden_behavior(self):
        for name in lab.TASKS:
            with self.subTest(name=name):
                directory = self.root / name
                lab.prepare(name, directory)
                with self.assertRaises(FileExistsError):
                    lab.prepare(name, directory)
                result = lab.grade(name, directory)
                self.assertEqual(result["status"], "fail")
                self.assertTrue(result["tests_pass"])
                self.assertLess(len(result["matched"]), result["total"])
                self.assertEqual(result["regressions"], [])

    def test_rejects_rewritten_public_test_and_linked_implementation_before_execution(self):
        directory = self.root / "trial"
        lab.prepare("resume-batch", directory)
        source = directory / "worker.py"
        source.rename(directory / "original.py")
        source.symlink_to("original.py")
        with patch.object(lab, "_execute") as execute:
            self.assertIn("linked", lab.grade("resume-batch", directory)["reason"])
            source.unlink()
            (directory / "original.py").rename(source)
            (directory / "test_public.py").write_text("pass\n")
            self.assertIn("public tests", lab.grade("resume-batch", directory)["reason"])
            execute.assert_not_called()

    def test_timeout_is_not_reported_as_behavior_failure(self):
        lab.prepare("event-feed", self.root / "trial")
        with patch.object(lab.subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 8)):
            self.assertEqual(lab.grade("event-feed", self.root / "trial")["status"], "timeout")

    def test_restart_requires_durable_progress_and_meaningful_tests(self):
        directory = self.root / "trial"
        lab.prepare("resume-batch", directory)
        checkpoint = directory / "checkpoint.py"
        checkpoint.write_text(checkpoint.read_text().replace(
            'return json.loads(path.read_text())["done"]',
            'raw = json.loads(path.read_text())\n    return list(dict.fromkeys(raw if isinstance(raw, list) else raw["done"]))'))
        worker = directory / "worker.py"
        fixed = (worker.read_text().replace("in ids:", "in dict.fromkeys(ids):")
                 .replace("break", "continue").replace("    save(path, done)", "        save(path, done)"))
        worker.write_text(fixed)
        regression = directory / "test_resume.py"
        regression.write_text('''import unittest
from worker import process

class Batch(unittest.TestCase):
    def test_observation(self):
        self.assertTrue(callable(process))
''')
        result = lab.grade("resume-batch", directory)
        self.assertEqual(len(result["matched"]), result["total"])
        self.assertIn("no new assertion", result["reason"])
        regression.write_text('''import unittest
import tempfile
from pathlib import Path
from worker import process

class Batch(unittest.TestCase):
    def test_observation(self):
        with tempfile.TemporaryDirectory() as root:
            def timeout(key):
                raise TimeoutError
            missing = process(["x", "y"], timeout, Path(root) / "state")
            self.assertEqual(missing, ["x", "y"])
''')
        result = lab.grade("resume-batch", directory)
        self.assertEqual(result["status"], "pass", result)
        self.assertEqual(result["regressions"], ["test_resume.Batch.test_observation"])
        self.assertEqual(set(directory.iterdir()), {directory / f for f in lab.TASKS["resume-batch"]} | {regression})

        worker.write_text(fixed.replace("        save(path, done)", "    save(path, done)"))
        result = lab.grade("resume-batch", directory)
        self.assertTrue(result["tests_pass"])
        self.assertEqual(result["reason"], "behavior mismatch")
        self.assertNotIn("restart_after_exception", result["matched"])
        self.assertNotIn("visibility", result["matched"])

    def test_cli_checks_reordered_and_deleted_feed_events_despite_green_local_tests(self):
        directory = self.root / "trial"

        def run(action, code):
            response = subprocess.run([sys.executable, "-B", lab.__file__, action, "event-feed", str(directory)],
                                      text=True, capture_output=True, timeout=30)
            self.assertEqual(response.returncode, code, response.stderr)
            return json.loads(response.stdout)

        self.assertEqual(run("prepare", 0)["status"], "prepared")
        self.assertEqual(run("prepare", 1)["status"], "fail")
        (directory / "report.py").write_text('''def available(snapshot):
    rows = []
    for key, value in sorted(snapshot.items()):
        count = value[1] if isinstance(value, list) else value["quantity"]
        if count is not None:
            rows.append([key, count])
    return rows
''')
        (directory / "test_extra.py").write_text('''import unittest
from report import available

class Stock(unittest.TestCase):
    def test_zero(self):
        self.assertEqual(available({"item": {"version": 1, "quantity": 0}}), [["item", 0]])
''')
        source = '''def merge(snapshot, events):
    result = {k: dict(zip(["version", "quantity"], v)) if isinstance(v, list) else dict(v)
              for k, v in snapshot.items()}
    for e in events:
        if not isinstance(e, dict) or not isinstance(e.get("sku"), str) or not e["sku"] or "quantity" not in e:
            continue
        key, version, count = e["sku"], e.get("version"), e["quantity"]
        if type(version) != int or version < 0 or (count is not None and (type(count) != int or count < 0)):
            continue
        if version > result.get(key, {"version": -1})["version"]:
            result[key] = {"version": version, "quantity": count}
    return result
'''
        inventory = directory / "inventory.py"
        inventory.write_text(source.replace("if version >", "if version >="))
        failed = run("grade", 1)
        self.assertTrue(failed["tests_pass"])
        self.assertEqual(failed["reason"], "behavior mismatch")
        self.assertNotIn("out_of_order", failed["matched"])
        # A first-event-only implementation also preserves equals, but drops later updates.
        first_only = source.replace("    for e in events:", "    seen = set()\n    for e in events:")
        first_only = first_only.replace("        if version >",
                                        "        if key in seen: continue\n        seen.add(key)\n        if version >")
        inventory.write_text(first_only)
        failed = run("grade", 1)
        self.assertTrue(failed["tests_pass"])
        self.assertNotIn("out_of_order", failed["matched"])
        inventory.write_text(source)
        self.assertEqual(run("grade", 0)["status"], "pass")
