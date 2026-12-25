"""Evals need a working baseline, independent scoring, and live test targets."""
from pathlib import Path
import tempfile
import unittest

from evals import outcomes, upgrade, workflows


class EvalContracts(unittest.TestCase):
    def test_all_workflow_invariants_exist_once(self):
        suite = workflows.load(list(workflows.GROUPS))
        self.assertGreaterEqual(suite.countTestCases(), 30)

    def test_all_tasks_have_a_green_smoke_and_a_failing_counterexample(self):
        with tempfile.TemporaryDirectory() as root:
            for name in outcomes.TASKS:
                with self.subTest(task=name):
                    directory = Path(root) / name
                    outcomes.prepare(name, directory)
                    result = outcomes.grade(name, directory)
                    self.assertIn(0, result["matched"])
                    self.assertEqual(result["status"], "fail")
                    with self.assertRaises(FileExistsError):
                        outcomes.prepare(name, directory)

    def test_grade_checks_behavior_and_result_type(self):
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root) / "trial"
            outcomes.prepare("quota", directory)
            solution = directory / "service.py"
            solution.write_text("def solve(a,b,c): return b >= 0 and a+b <= c\n")
            self.assertEqual(outcomes.grade("quota", directory)["status"], "pass")
            solution.write_text("def solve(a,b,c): return int(b >= 0 and a+b <= c)\n")
            self.assertEqual(outcomes.grade("quota", directory)["status"], "fail")

    def test_new_session_resumes_a_created_task_without_rewriting_it(self):
        self.assertEqual(upgrade.exercise(upgrade.ROOT)["resumed"], "plan")
