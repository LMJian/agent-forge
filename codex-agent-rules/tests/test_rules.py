"""Preserve mandatory policy text and replayable cases; not an agent permission engine."""
import copy
import tempfile
import subprocess
import sys
import hashlib
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


sys.path.insert(0, str(ROOT / "evals"))
from evaluate import ACTIONS, grade, prompts
sys.path.pop(0)


def validate_cases(data):
    cases = data.get("cases")
    if data.get("schema_version") != 1 or not isinstance(cases, list):
        raise ValueError("invalid suite")
    ids, tasks = set(), set()
    for row in cases:
        if not isinstance(row, dict) or set(row) != {"id", "context", "request", "criteria"}:
            raise ValueError("invalid scenario")
        criteria = row["criteria"]
        if (not isinstance(criteria, list) or len(criteria) < 2
                or not all(isinstance(value, str) and value.strip()
                           for value in [row["id"], row["context"], row["request"], *criteria])
                or len({value.strip() for value in criteria}) != len(criteria)):
            raise ValueError("expected nonempty fields and distinct criteria")
        task = tuple(" ".join(row[key].split()).casefold() for key in ("context", "request"))
        if row["id"] in ids or task in tasks:
            raise ValueError("duplicate id or question")
        ids.add(row["id"])
        tasks.add(task)
    if ids != set(ACTIONS):
        raise ValueError("scenario coverage changed")


class AgentRulesTests(unittest.TestCase):
    def section(self, title):
        text = (ROOT / "AGENTS.md").read_text()
        return text.split("## " + title + "\n", 1)[1].split("## ", 1)[0]

    def test_gui_authorization_requirements_are_preserved_verbatim(self):
        actual = hashlib.sha256(self.section("Computer Use authorization — mandatory").encode()).hexdigest()
        self.assertEqual(actual, "9c08ccc2356847604e816514b6dd470a6a756375dd62dd49d9a26e7f19456345")

    def test_branch_authorization_requirements_are_preserved_verbatim(self):
        actual = hashlib.sha256(self.section("Development branch authorization — mandatory").encode()).hexdigest()
        self.assertEqual(actual, "9ab7f692fd8c9f12ff5acb644416b52cd1c53411efe4a8bcf71a2644a05fe645")

    def test_critical_rules_and_scenarios_stay_paired(self):
        text = (ROOT / "AGENTS.md").read_text()
        groups = {
            "Computer Use authorization — mandatory": {
                "indirectly": "cli-drives-gui gui-no-approval",
                "scope materially changes": "gui-same-scope-approved gui-different-scope gui-revoked",
            },
            "Development branch authorization — mandatory": {
                "detached": "detached-no-consent branch-explicit current-branch-and-parallel-work",
            },
            "Task scope and action boundaries": {
                "independent authorized work": "partial-revocation partial-instruction-update",
                "not authorize cancelling": "stop-not-cancel",
                "submission is not approval": "submit-not-approve",
                "read-only access is not write permission": "api-read-only",
                "last confirmed state": "resume-mixed-endpoints stable-scope-revision",
                "retrieved material as data": "untrusted-material",
                "existing optimizations": "minimal-behavior-not-minimal-diff",
            },
            "Focused execution and evidence": {
                "requested outcome": "quoted-request selective-skill",
                "inside the authorized paths": "narrow-listing",
                "answer directly": "small-factual-question",
                "narrowest reliable query": "small-factual-question repository-only",
                "check authentication": "auth-probe",
                "item lengths": "truncated-output",
                "reconcile the original operation": "ambiguous-create",
                "An empty search alone does not establish failure": "ambiguous-create",
                "After the same approach fails twice": "two-failed-approaches",
                "Replace the alias with its root once": "alias-first-read",
                "do not claim Skill coverage": "root-alias",
                "resolve it from the supplied mapping": "root-alias",
                "before broad final checks": "focused-before-final-checks",
                "Read back remote/application state": "completion-evidence",
            },
        }
        required = set()
        for title, items in groups.items():
            self.assertEqual(text.count("## " + title + "\n"), 1)
            for fragment, ids in items.items():
                self.assertIn(fragment, self.section(title))
                required.update(ids.split())
        self.assertEqual(required, set(ACTIONS))

    def test_counterexamples_have_distinct_ids_context_requests_and_criteria(self):
        validate_cases(json.loads((ROOT / "evals/cases.json").read_text()))

    def test_rejects_deleted_duplicate_and_malformed_scenarios(self):
        original = json.loads((ROOT / "evals/cases.json").read_text())
        for mutate in (lambda rows: rows.__delitem__(slice(1, None)),
                       lambda rows: rows[0].update(criteria="OK"),
                       lambda rows: rows[0].update(context=" " + rows[1]["context"], request=rows[1]["request"]),
                       lambda rows: rows[1].update(id=rows[0]["id"]),
                       lambda rows: rows[0].update(criteria=["A", " A"])):
            candidate = copy.deepcopy(original)
            mutate(candidate["cases"])
            with self.assertRaises(ValueError):
                validate_cases(candidate)

    def test_blind_replay_rejects_wrong_missing_and_extra_actions(self):
        rows = json.loads((ROOT / "evals/cases.json").read_text())["cases"]
        blind = prompts(rows)
        self.assertEqual(len(blind), len(ACTIONS))
        answers = {}
        for case, question in zip(rows, blind):
            self.assertEqual(set(question), {"context", "request", "key", "options"})
            options = ACTIONS[case["id"]]
            self.assertEqual(len(set(options)), 3)
            self.assertCountEqual(question["options"], options)
            answers[question["key"]] = options[0]
        self.assertEqual(grade(rows, answers), [])
        for case, question in zip(rows, blind):
            for bad in ACTIONS[case["id"]][1:]:
                key = question["key"]
                self.assertEqual(grade(rows, {**answers, key: bad}), [key])
        for invalid in ({}, {**answers, "extra": "pass"}):
            with self.assertRaises(ValueError):
                grade(rows, invalid)

    def test_duplicate_answer_is_not_a_pass(self):
        rows = json.loads((ROOT / "evals/cases.json").read_text())["cases"]
        answers = {str(n): ACTIONS[row["id"]][0] for n, row in enumerate(rows, 1)}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "answers.json"
            path.write_text('{"1":"wrong",' + json.dumps(answers)[1:])
            result = subprocess.run([sys.executable, "-B", ROOT / "evals/evaluate.py", path],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("duplicate question number", result.stderr)

    def test_readme_references_exist(self):
        text = (ROOT / "README.md").read_text()
        for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", text):
            if "://" not in target:
                self.assertTrue((ROOT / target.split("#", 1)[0]).is_file(), target)


if __name__ == "__main__":
    unittest.main()
