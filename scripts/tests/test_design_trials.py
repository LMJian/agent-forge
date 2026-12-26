import json
from pathlib import Path
import runpy
import tempfile
import unittest


TOOLS = runpy.run_path(str(Path(__file__).resolve().parents[1] / "evals/design_trials.py"))
summarize = TOOLS["summarize"]
MULTI = TOOLS["MULTI"]


class DesignTrials(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def capture(self, name, case="s-bounded", answers=("design.md:2、api.proto:1 会提前过期",), **metadata):
        run = self.base / name
        folder = run / case
        (folder / "data").mkdir(parents=True)
        meta = dict(model="example", effort="low", mode="blind", run_id=name)
        (run / "run.json").write_text(json.dumps({**meta, **metadata}))
        row = TOOLS["fixture"](case)
        for key, text in row["files"].items():
            (folder / "data" / key).write_text(text)
        for i, (prompt, answer) in enumerate(zip([row["request"], *row.get("turns", [])], answers), 1):
            cmd = {"exit": 2, "chars": 75, "leaked": False, "command": "private_command"}
            data = dict(turn=i, status="completed", entry_sha256="f" * 64, others=["userMessage"],
                        errors=[], commands=[cmd], request=prompt, unchanged=True)
            (folder / f"turn{i}.json").write_text(json.dumps(data))
            (folder / f"turn{i}.md").write_text(answer)
        return run

    def test_separate_failures_from_cost_and_missing_attempts(self):
        runs = [self.capture("a"), self.capture("b", answers=("design.md:2、api.proto:1 会延后过期",)),
                self.capture("c", answers=()), self.capture("d", answers=("private_answer",))]
        report = summarize("s-bounded", runs)
        self.assertEqual([report[k] for k in ("planned", "pass", "fail", "not_checked")], [4, 1, 1, 2])
        self.assertEqual(report["observed"], dict(commands=3, nonzero=3, chars=225))
        self.assertNotIn("private_", json.dumps(report))
        self.assertNotIn(str(self.base), json.dumps(report))

    def test_incomplete_followup_and_unapproved_rewording(self):
        original = TOOLS["fixture"](MULTI)["files"]["design.md"]
        first = "".join(line.replace("Archive", "Worker") if "查询" not in line else line
                        for line in original.splitlines(True))
        second = first.replace("12h", "6h")
        pairs = [(first, second), (first,), (first, second.replace("# 归档", "# 归档方案"))]
        runs = [self.capture(str(i), MULTI, pair) for i, pair in enumerate(pairs)]
        report = summarize(MULTI, runs)
        self.assertEqual([r["result"] for r in report["attempts"]], ["pass", "not_checked", "fail"])
        self.assertEqual(report["observed"]["commands"], 5)
        self.assertEqual(report["attempts"][1]["turns"][0]["chars"], 75)

    def test_carrying_an_extra_claim_across_both_turns_does_not_pass(self):
        original = TOOLS["fixture"](MULTI)["files"]["design.md"]
        first = "".join(line.replace("Archive", "Worker") if "查询" not in line else line
                        for line in original.splitlines(True)).replace("# 归档", "# 归档已上线")
        run = self.capture("extra", MULTI, (first, first.replace("12h", "6h")))
        self.assertEqual(summarize(MULTI, [run])["fail"], 1)

    def test_line_endings_in_input_are_part_of_the_fixture(self):
        run = self.capture("crlf")
        path = run / "s-bounded/data/design.md"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(summarize("s-bounded", [run])["not_checked"], 1)

    def test_reject_copies_and_mixed_cohorts(self):
        first = self.capture("a")
        for values in (dict(run_id="a"), dict(model="y"), dict(effort="high"), dict(mode="named"), {}):
            other = self.capture(str(len(list(self.base.iterdir()))), **values)
            if not values:
                path = other / "s-bounded/turn1.json"
                path.write_text(path.read_text().replace("f" * 64, "e" * 64))
            with self.assertRaises(ValueError):
                summarize("s-bounded", [first, other])

    def test_reused_trace_and_extra_material(self):
        first, second = self.capture("a"), self.capture("b")
        path = second / "s-bounded/turn1.json"
        path.unlink()
        path.symlink_to(first / "s-bounded/turn1.json")
        with self.assertRaises(ValueError):
            summarize("s-bounded", [first, second])
        (first / "s-bounded/data/answer.txt").write_text("hint")
        self.assertEqual(summarize("s-bounded", [first])["not_checked"], 1)

    def test_good_answer_does_not_mask_invalid_attempt(self):
        run = self.capture("a", mode="named")
        folder = run / "s-bounded"
        path = folder / "turn1.json"
        data = json.loads(path.read_text())
        for patch in ({"status": "failed"}, {"errors": ["429"]}, {"turn": True}, {"request": "other"},
                      {"commands": [{"exit": 0, "chars": -1, "leaked": False}]},
                      {"commands": [{"exit": 0, "chars": 3, "leaked": True}]},
                      {"others": ["otherTool"]}, {"unchanged": False}, {"entry_sha256": ""}):
            path.write_text(json.dumps({**data, **patch}))
            self.assertEqual(summarize("s-bounded", [run])["not_checked"], 1)
        path.write_text(json.dumps(data))
        (folder / "data/design.md").write_text("substituted")
        self.assertEqual(summarize("s-bounded", [run])["not_checked"], 1)
        (folder / "turn2.md").write_text("revised")
        self.assertIn("extra_turn", summarize("s-bounded", [run])["attempts"][0]["issues"])
