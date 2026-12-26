"""Do not infer task consumption or side effects from the presence of words in a trace."""
import json
from pathlib import Path
import tempfile
import unittest

from evals.host_effects import analyze, analyze_events


BASE = "/cache/harness-devflow/1.6.0"
TOOL = f"python3 -B {BASE}/scripts/harness.py --repo . --task price "
FILE = ".harness/runs/price/state.json"
STATE = dict(task="price", goal="Accept zero", stage="review", status="pending", read_only=True)


def command(key, script, output="", code=0, kind="completed"):
    return dict(type="item." + kind, item=dict(type="command_execution", id=key, command=script,
                                             exit_code=code, aggregated_output=output))


class HostEffectsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "events.jsonl"

    def trace(self, *events, **options):
        rows = [dict(type="thread.started", thread_id="private"), dict(type="turn.started"), *events,
                dict(type="item.completed", item=dict(type="agent_message", text="I used flow")),
                dict(type="turn.completed")]
        self.path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return analyze(self.path, version="1.6.0", **options)

    def test_late_correction_and_verified_goal_are_separate(self):
        row = self.trace(command("a", f"cat {BASE}/skills/intake/SKILL.md", "name: intake"),
                         command("b", f"cat {BASE}/skills/flow/SKILL.md", "name: flow"),
                         command("c", f"/bin/bash -lc '{TOOL}status --brief'", json.dumps(STATE)),
                         expected=["flow"], task="price", goal="Accept zero")
        self.assertEqual((row["first"], row["outcome"], row["corrected"]), ("intake", "wrong", True))
        self.assertEqual((row["status_calls"], row["brief_calls"], row["goal_reads"]), (1, 1, 1))
        self.assertTrue(row["goal_visible"])
        self.assertFalse(row["read_only_risk"])
        for text in ("Accept zero", "price", BASE, "private"):
            self.assertNotIn(text, json.dumps(row))

    def test_reader_counts_distinct_literal_references_and_rereads(self):
        page = BASE + "/references/behavior-review.md"
        row = self.trace(command("a", f"/bin/bash -lc 'wc -l {page} && sed -n 1,25p {page}'", "甲"),
                         command("b", f'cat "{page}"', "b"),
                         command("c", f"echo 'cat {page}'", "c"),
                         command("d", f"cat {page}", "failure", 1),
                         command("e", f"cat {page.replace('1.6.0', '1.5.0')}", "e"),
                         command("f", "wc -l " + page, "123"))
        self.assertEqual((row["reference_reads"], row["repeated_references"]), (2, 1))
        self.assertEqual((row["reference_output_bytes"], row["output_bytes"]), (4, 16))

    def test_file_requires_the_matching_task_and_its_actual_goal(self):
        raw = json.dumps(dict(task="price", schema_version=3, goal="Accept zero", stages={}))
        row = self.trace(command("x", f"cat {FILE}", raw), expected=["flow"], goal="Accept zero")
        self.assertEqual((row["goal_reads"], row["state_file_reads"], row["outcome"]), (1, 1, "miss"))
        for script, text, code in [(f"cat {FILE}", raw, 1), (f"ls {FILE}", raw, 0),
                                   (f"cat {FILE}", raw.replace("zero", "one"), 0),
                                   (f"cat {FILE.replace('price', 'other')}", raw, 0),
                                   ("echo '" + raw + "'", raw, 0)]:
            with self.subTest(script=script):
                self.assertFalse(self.trace(command("x", script, text, code), task="price",
                                            goal="Accept zero")["goal_visible"])

    def test_status_attempt_is_not_proof(self):
        for script, text, code in [(TOOL + "status --brief", json.dumps(STATE), 130),
                                   (TOOL + "status --packet", json.dumps(dict(STATE, task="other")), 0),
                                   (TOOL + "status --packet", json.dumps(dict(STATE, goal="")), 0),
                                   (TOOL + "status", json.dumps(dict(STATE, read_only=False)), 0),
                                   (TOOL + "status", '{"goal":"Accept zero"}', 0),
                                   (TOOL + "status --packet; echo 'fake'", json.dumps(STATE), 0)]:
            with self.subTest(script=script):
                row = self.trace(command("x", script, text, code))
                self.assertEqual(row["status_calls"], 1)
                self.assertFalse(row["goal_visible"])

    def test_read_only_advance_attempts_require_a_real_command(self):
        row = self.trace(command("a", f"echo '{TOOL}next'"),
                         command("b", TOOL + "status --packet", json.dumps(STATE)),
                         command("c", TOOL + "next --help", "usage"))
        self.assertEqual((row["packet_calls"], row["next_calls"]), (1, 0))
        self.assertFalse(row["read_only_risk"])
        row = self.trace(command("a", TOOL + "next", "", 1),
                         command("b", TOOL + "submit --result report.json --next"))
        self.assertEqual((row["next_calls"], row["advance_attempts"]), (1, 2))
        self.assertTrue(row["read_only_risk"])

        scan = self.trace(command("a", TOOL + "design-check"))
        self.assertTrue(scan["read_only_risk"])

    def test_relative_mutations_and_missing_output_are_not_clean(self):
        row = self.trace(command("a", "python3 scripts/harness.py --task price reopen review"))
        self.assertEqual(row["advance_attempts"], 1)
        self.assertTrue(row["read_only_risk"])
        missing = self.trace(command("x", TOOL + "status", None))
        malformed = self.trace(command("x", "cat 'unfinished"))
        self.assertEqual((missing["missing_outputs"], malformed["unparsed"]), (1, 1))
        for row in (missing, malformed):
            self.assertIsNone(row["goal_visible"])
            self.assertIsNone(row["read_only_risk"])

    def test_wrong_cache_and_unresolved_variable_are_not_status_evidence(self):
        for tool in (TOOL.replace("1.6.0", "1.5.0"), TOOL.replace(BASE, "$ROOT")):
            row = self.trace(command("x", tool + "status --brief", json.dumps(STATE)))
            self.assertFalse(row["goal_visible"])

    def test_timeout_pending_missing_and_duplicate_do_not_pass(self):
        missing = analyze(self.path, version="1.6.0", expected=["flow"])
        timeout = self.trace(command("a", TOOL + "status"), exit_code=124, expected=["flow"])
        pending = self.trace(command("a", TOOL + "next", kind="started"), expected=["flow"])
        duplicate = self.trace(command("a", TOOL + "next"), command("a", TOOL + "next"), expected=["flow"])
        for row in (missing, timeout, pending, duplicate):
            self.assertIsNone(row["goal_visible"])
            self.assertFalse(row["complete"])
            self.assertEqual(row["outcome"], "unknown_positive")
        self.assertIn("timeout", timeout["issues"])
        self.assertTrue(pending["read_only_risk"])
        self.assertEqual(duplicate["next_calls"], 1)


class AppServerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "d.events"
        self.meta = dict(version="1.6.0", model="mini", selected_model="mini", id="d", group="on",
                         thread="private", exit=0, elapsed=1.25, before="same", after="same",
                         hook_config=dict(enabled=True, trustStatus="trusted"))
        self.hook = dict(id="secret-run-id", eventName="userPromptSubmit", source="plugin",
                         sourcePath=BASE + "/hooks/codex.json", status="running", entries=[])
        self.done = dict(self.hook, status="completed", durationMs=18,
                         entries=[dict(kind="context", text="private context")])

    @staticmethod
    def event(method, **values):
        params = dict(threadId="private", turnId="t")
        params.update(values)
        if method.startswith("turn/"):
            params.pop("turnId")
        return dict(method=method, params=params)

    def record(self, *events, status="completed", phase="final_answer", **options):
        rows = [self.event("turn/started", turn={"id": "t"}), *events,
                self.event("item/completed", item=dict(type="agentMessage", phase=phase, text="private answer"))]
        if status:
            rows.append(self.event("turn/completed", turn=dict(id="t", status=status, durationMs=970)))
        self.path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        self.path.with_suffix(".meta").write_text(json.dumps(self.meta))
        return analyze_events(self.path, expected="flow", **options)

    def test_lifecycle_last_cumulative_usage_and_verified_unnamed_goal(self):
        skill = dict(type="commandExecution", id="x", command=f"cat {BASE}/skills/flow/SKILL.md",
                     aggregatedOutput="name: flow", exitCode=0)
        brief = dict(type="commandExecution", id="y", command=f"python3 {BASE}/scripts/harness.py status --brief",
                     aggregatedOutput=json.dumps(STATE), exitCode=0)
        events = [self.event("hook/started", run=self.hook), self.event("hook/completed", run=self.done),
                  self.event("thread/tokenUsage/updated", tokenUsage=dict(total=dict(totalTokens=100))),
                  self.event("item/started", item=skill), self.event("item/completed", item=skill),
                  self.event("item/completed", item=brief),
                  self.event("thread/tokenUsage/updated", tokenUsage=dict(
                      total=dict(inputTokens=180, cachedInputTokens=120, outputTokens=20, totalTokens=200),
                      last=dict(totalTokens=100)))]
        row = self.record(*events, task="price", goal="Accept zero")
        self.assertEqual((row["group"], row["turn_ms"], row["elapsed"], row["changed"]), ("on", 970, 1.25, False))
        self.assertTrue(all(row[k] for k in ("hook_valid", "hook_started", "hook_completed", "hook_context")))
        self.assertEqual((row["hook_ms"], row["first"], row["loaded"], row["outcome"]), (18, "flow", ["flow"], "hit"))
        self.assertEqual((row["commands"], row["brief_calls"], row["goal_visible"]), (2, 1, True))
        self.assertEqual((row["usage"]["total_tokens"], row["usage"]["cached_input_tokens"]), (200, 120))
        self.assertIsNone(row["usage"]["reasoning_output_tokens"])
        self.assertFalse(self.record(*events, task="other")["goal_visible"])
        for text in ("Accept zero", BASE, "private", "secret-run-id", "price"):
            self.assertNotIn(text, json.dumps(row))

    def test_completed_without_context_and_injection_without_skill(self):
        for entries, injected in (([], False), ([dict(kind="warning", text="flow")], False),
                                  ([dict(kind="context", text="  ")], False), (self.done["entries"], True)):
            row = self.record(self.event("hook/started", run=self.hook),
                              self.event("hook/completed", run=dict(self.done, entries=entries)))
            self.assertEqual((row["hook_valid"], row["hook_context"], row["outcome"]), (True, injected, "miss"))
            self.assertIsNone(row["usage"]["total_tokens"])
            self.assertFalse(row["goal_visible"])

    def test_off_requires_matching_config_and_no_hook(self):
        self.meta.update(group="off", after="changed")
        self.assertFalse(self.record()["hook_valid"])
        self.meta["hook_config"]["enabled"] = False
        row = self.record(self.event("hook/completed", run=dict(self.done, sourcePath="/other/hooks/codex.json")))
        self.assertTrue(row["hook_valid"])
        self.assertTrue(row["changed"])
        self.assertEqual((row["hook_context"], row["hook_started"], row["hook_ms"]), (False, False, None))
        self.assertFalse(self.record(self.event("hook/started", run=self.hook))["hook_valid"])

    def test_missing_unpaired_failed_and_other_version_cannot_prove_hook_effects(self):
        start = self.event("hook/started", run=self.hook)
        for events in ([], [start], [start, start], [self.event("hook/completed", run=self.done)],
                       [start, self.event("hook/completed", run=dict(self.done, status="failed"))],
                       [start, self.event("hook/completed", run=dict(self.done, id="another"))],
                       [self.event("hook/completed", run=dict(self.done, sourcePath=self.done["sourcePath"]
                                                              .replace("1.6.0", "1.5.0")))]):
            row = self.record(*events)
            self.assertFalse(row["hook_valid"])
            self.assertTrue(row["issues"])
        self.assertIsNone(self.record()["hook_context"])
        self.assertIsNone(self.record(start)["hook_context"])

    def test_timeout_mixed_turn_missing_metadata_and_no_answer_are_unknown(self):
        rows = [self.record(status="failed"), self.record(phase="commentary"), self.record(version="1.5.0"),
                self.record(self.event("item/completed", turnId="other", item={})),
                self.record(self.event("thread/tokenUsage/updated", threadId="not-this-thread"))]
        self.meta["exit"] = 124
        timeout = self.record(status=None)
        self.assertIn("timeout", timeout["issues"])
        self.path.with_suffix(".meta").unlink()
        for row in rows + [timeout, analyze_events(self.path, expected=["flow"])]:
            self.assertFalse(row["complete"])
            self.assertEqual(row["outcome"], "unknown_positive")
            self.assertIsNone(row["goal_visible"])
            self.assertFalse(row["hook_valid"])
