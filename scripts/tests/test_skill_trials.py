import json
from pathlib import Path
import runpy
import tempfile
import unittest


TOOLS = runpy.run_path(str(Path(__file__).parents[1] / "evals" / "skill_trials.py"))
CASES = json.loads(TOOLS["BANK"].read_text())


class TrialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_blind_inputs_and_adjacent_counterexamples(self):
        self.assertEqual(len({x["id"] for x in CASES}), len(CASES))
        for case in CASES:
            folder = self.folder / case["id"]
            prompt = TOOLS["prepare"](case, folder)
            self.assertNotIn("criteria", prompt)
            self.assertTrue(case["criteria"])
            if case["skill"]:
                self.assertNotIn(case["skill"], prompt)
            self.assertEqual({p.relative_to(folder).as_posix(): p.read_text()
                              for p in folder.rglob("*") if p.is_file()}, case["files"])
            with self.assertRaises(FileExistsError):
                TOOLS["prepare"](case, folder)
        for skill in ("brownfield-recon", "server-tech-design", "lark-context-explore"):
            self.assertEqual({r["kind"] for r in CASES if r["skill"] == skill}, {"focused", "complex"})
        self.assertGreaterEqual(sum(r["skill"] is None for r in CASES), 6)
        with self.assertRaises(ValueError):
            TOOLS["prepare"]({"files": {"../escape": "data"}}, self.folder / "bad")

    def record(self, case, cmd=None, out="", rc=0, complete=True, diagnostic=None, additional=()):
        data = [{"type": "turn.started"}]
        if diagnostic:
            data.append(dict(type="item.completed", item=dict(type="error", message=diagnostic)))
        if cmd:
            data.append(dict(type="item.completed", item=dict(type="command_execution", command=cmd,
                                                               exit_code=rc, aggregated_output=out)))
        for command, output in additional:
            data.append(dict(type="item.completed", item=dict(type="command_execution", command=command,
                                                               exit_code=0, aggregated_output=output)))
        data.append(dict(type="item.completed", item=dict(type="agent_message", text="lark-context-explore")))
        if complete:
            data.append({"type": "turn.completed"})
        path = self.folder / "trace"
        path.write_text("\n".join(map(json.dumps, data)))
        return TOOLS["observe"](case, path)

    def test_read_requires_header_and_command_without_exposing_output(self):
        first = CASES[0]
        name = first["skill"]
        text = "name: " + name + "\nPRIVATE_MARK"
        for root in ("/profile", "/plugins/harness-devflow/1.5.0"):
            cmd = f"cat {root}/skills/{name}/SKILL.md"
            result = self.record(first, cmd, text)
            numbered = self.record(first, cmd.replace("cat ", "nl -ba "), "     2\t" + text)
            self.assertEqual(numbered["issues"], [])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["observed"][0]["bundled"], "plugins" in root)
            self.assertNotIn("PRIVATE_MARK", json.dumps(result))
            self.assertEqual(result["output_chars"], len(text))
            for bad in (self.record(first), self.record(first, cmd, text, 1),
                        self.record(first, cmd, "name: other"), self.record(first, cmd, text, complete=False),
                        self.record(first, cmd.replace("cat", "echo"), text)):
                self.assertTrue(bad["issues"])

    def test_simple_request_requires_no_tool_use(self):
        simple = next(c for c in CASES if c["kind"] == "simple")
        self.assertFalse(self.record(simple)["issues"])
        self.assertIn("unnecessary_tools", self.record(simple, "ls")["issues"])
        self.assertIn("incomplete_turn", self.record(simple, complete=False)["issues"])
        self.assertIn("command_error", self.record(simple, "ls", rc=1)["issues"])

    def test_glob_is_not_a_skill_read(self):
        result = self.record(CASES[0], "rg --files -g 'SKILL.md'", "SKILL.md")
        self.assertEqual(result["issues"], ["wrong_entry"])

    def test_review_trials_are_blind_and_ready_to_prepare(self):
        rows = json.loads(TOOLS["REVIEW_BANK"].read_text())
        self.assertCountEqual([row["id"] for row in rows],
                              ["rv-skill", "rv-plugin", "rv-scope", "rv-clean", "rv-skip"])
        for row in rows:
            folder = self.folder / row["id"]
            prompt = TOOLS["prepare"](row, folder)
            self.assertNotIn("skill-plugin-review", prompt)
            self.assertTrue(row["criteria"])
            self.assertTrue(all(c not in prompt for c in row["criteria"]))
            self.assertEqual({p.relative_to(folder).as_posix(): p.read_text()
                              for p in folder.rglob("*") if p.is_file()}, row["files"])
            if row["id"] == "rv-skip":
                self.assertFalse(self.record(row)["issues"])
                self.assertIn("unnecessary_tools", self.record(row, "ls")["issues"])
            else:
                self.assertEqual(row["skill"], "skill-plugin-review")

    def test_review_material_is_not_another_skill_invocation(self):
        case = next(row for row in json.loads(TOOLS["REVIEW_BANK"].read_text()) if row["id"] == "rv-clean")
        path, text = next(iter(case["files"].items()))
        entry = ("cat /profile/skills/skill-plugin-review/SKILL.md", "name: skill-plugin-review")
        for command in (f"cat {path}", f"nl -ba './{path}'"):
            result = self.record(case, *entry, additional=[(command, text)])
            self.assertEqual(result["issues"], [])
            self.assertEqual(result["observed"], [{"name": case["skill"], "bundled": False}])
            self.assertEqual(result["commands"], 2)
        for command in (f"cat /other/{path}", f"cat ../{path}", f"cat {path} {path}",
                        f"cd other && cat {path}", f"echo {path}", "cat other/SKILL.md"):
            with self.subTest(command=command):
                result = self.record(case, *entry, additional=[(command, text)])
                self.assertIn("uncertain_read", result["issues"])
        self.assertTrue(self.record(case, f"cat {path}", text, additional=[entry])["issues"])
        self.assertTrue(self.record(case, f"{entry[0]} {path}", entry[1])["issues"])
        self.assertTrue(self.record(case, entry[0], "", additional=[(f"cat {path}", text)])["issues"])
        self.assertIn("wrong_entry", self.record(case, "echo " + entry[0], entry[1])["issues"])
        result = self.record(case, f"/bin/bash -lc 'pwd; {entry[0]} && rg --files'", entry[1],
                             additional=[(f"/bin/bash -lc 'nl -ba {path}; ls'", text)])
        self.assertEqual(result["issues"], [])
        self.assertIn("uncertain_read", self.record(case, *entry,
                      additional=[(f"cat {path}", "no data")])["issues"])

    def test_separate_review_reads_require_matching_order_and_headers(self):
        case = next(row for row in json.loads(TOOLS["REVIEW_BANK"].read_text()) if row["id"] == "rv-skill")
        path = "change-brief/SKILL.md"
        cmd = (f"sed -n 1,120p .agents/skills/skill-plugin-review/SKILL.md; "
               f"rg --files -g 'SKILL.md'; nl -ba {path}")
        out = "name: skill-plugin-review\n" + case["files"][path]
        self.assertFalse(self.record(case, cmd, out)["issues"])
        multiline = "/bin/bash -lc '" + cmd.replace("; ", "\n") + "'"
        self.assertFalse(self.record(case, multiline, out)["issues"])
        for bad in (out.split("\n", 1)[1], "name: skill-plugin-review",
                    case["files"][path] + "\nname: skill-plugin-review"):
            self.assertIn("wrong_entry", self.record(case, cmd, bad)["issues"])
        check = "python3 -I .agents/skills/skill-plugin-review/scripts/inspect_target.py " + path + " --kind skill"
        result = self.record(case, cmd, out, additional=[(check, '{"checked": ["SKILL.md"]}')])
        self.assertEqual(result["issues"], [])
        self.assertIn("uncertain_read", self.record(case, cmd, out, additional=[(check, "")])["issues"])

    def test_progress_and_out_of_order_answers_cannot_pass(self):
        case = next(c for c in CASES if c["kind"] == "simple")
        start, end = {"type": "turn.started"}, {"type": "turn.completed"}
        message = {"type": "item.completed", "item": {"type": "agent_message", "text": "progress"}}
        path = self.folder / "events"
        for events in ([message, start, end],
                       [start, dict(message, item=dict(message["item"], phase="commentary")), end],
                       [start, dict(message, item=dict(message["item"], text=False)), end],
                       [start, message, {"type": "item.completed", "item": {"type": "unexpected"}}, end]):
            path.write_text("\n".join(map(json.dumps, events)))
            self.assertIn("incomplete_turn", TOOLS["observe"](case, path)["issues"])

    def test_conflicting_exit_and_status_cannot_prove_a_read(self):
        case = next(row for row in json.loads(TOOLS["REVIEW_BANK"].read_text()) if row["id"] == "rv-skill")
        self.record(case, "cat /profile/skills/skill-plugin-review/SKILL.md", "name: skill-plugin-review")
        path = self.folder / "trace"
        events = [json.loads(line) for line in path.read_text().splitlines()]
        events[1]["item"]["status"] = "failed"
        path.write_text("\n".join(map(json.dumps, events)))
        result = TOOLS["observe"](case, path)
        self.assertIn("command_error", result["issues"])
        self.assertEqual(result["observed"], [])

    def test_context_budget_warning_remains_visible_without_hiding_errors(self):
        simple = next(c for c in CASES if c["kind"] == "simple")
        result = self.record(simple, diagnostic="Skill descriptions were shortened to fit the budget.")
        self.assertFalse(result["issues"])
        self.assertEqual(result["warnings"], ["descriptions_shortened"])
        self.assertIn("item_error", self.record(simple, diagnostic="Permission denied")["issues"])

    def test_field_trials_are_separate_anonymized_and_blind(self):
        rows = json.loads(TOOLS["FIELD_BANK"].read_text())
        ids = {r["id"] for r in rows}
        self.assertTrue({"field-comments", "field-node", "field-revision",
                         "field-visibility", "field-denial", "field-overlap",
                         "field-scopes", "field-thread-tail"} <= ids)
        self.assertEqual(len(rows), len(ids))
        self.assertTrue(ids.isdisjoint(r["id"] for r in CASES))
        for case in rows:
            self.assertIn(case["provenance"], ("projected", "projected_with_counterexample",
                                               "synthetic_control"))
            if case["id"] == "field-denial":
                self.assertEqual(case["provenance"], "synthetic_control")
            self.assertGreaterEqual(len(case["criteria"]), 3)
            self.assertEqual(case["skill"], "lark-context-explore")
            for material in case["files"].values():
                self.assertTrue(material.endswith("\n"))
                self.assertNotIn(r"\n", material)
            # Tripwires for accidentally committed URLs, account details and real cursors.
            text = json.dumps(case, ensure_ascii=False)
            sensitive = r"(?i)https?://|/Users/|[a-z0-9]{20,}|(?<![a-z0-9])(?:ou|oc|om)_[a-z0-9]+|[\w.+-]+@[\w.-]+"
            self.assertNotRegex(text, sensitive)
            for raw in ("身份ou_1a", "oc_ab3", "om_abc", "https://example.invalid", "name@example.org"):
                self.assertRegex(raw, sensitive)
            prompt = TOOLS["prepare"](case, self.folder / case["id"])
            self.assertNotIn(case["skill"], prompt)
            self.assertNotIn(case["provenance"], prompt)
            self.assertTrue(all(c not in prompt for c in case["criteria"]))
