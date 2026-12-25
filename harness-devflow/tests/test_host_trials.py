"""CLI trace evidence, without invoking a model or relying on a user's installation."""
import json
from pathlib import Path
import tempfile
import unittest

from evals import host_trials, routing


ROOT = "/cache/plugins-cli/harness-devflow/1.5.0"


def command(name, skill, root=ROOT, output=None):
    return dict(type="command_execution", id=name, exit_code=0,
                command=f"cat {root}/skills/{skill}/SKILL.md",
                aggregated_output=f"---\nname: {skill}\n---" if output is None else output)


def done(item):
    return dict(type="item.completed", item=item)


def started(item):
    return dict(type="item.started", item=dict(item, aggregated_output="", exit_code=None))


class HostTrialsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "trial.jsonl"
        self.begin = [dict(type="thread.started", thread_id="private"), dict(type="turn.started")]
        self.end = [done(dict(type="agent_message", text="I read flow")),
                    dict(type="turn.completed", usage=dict(input_tokens=45, cached_input_tokens=20,
                                                          output_tokens=12, reasoning_output_tokens=0))]

    def run_trial(self, *items, expected=None, **options):
        events = self.begin + list(items) + self.end
        self.path.write_text("".join(json.dumps(e) + "\n" for e in events))
        return host_trials.parse_trial(self.path, model="example", version="1.5.0",
                                       expected=expected, **options)

    def test_correction_keeps_first_failure_and_uses_invocation_order(self):
        first = command("0", "intake")
        second = command("1", "flow")
        trial = self.run_trial(started(first), started(second), done(second), done(first),
                               expected=["flow"])
        self.assertEqual(trial["loaded"], ["intake", "flow"])
        self.assertEqual((trial["outcome"], trial["first"], trial["commands"]), ("wrong", "intake", 2))
        self.assertTrue(trial["corrected"])
        self.assertEqual(trial["usage"]["cached_input_tokens"], 20)
        self.assertEqual(trial["usage"]["reasoning_output_tokens"], 0)
        self.assertIsNone(trial["usage"]["cache_write_input_tokens"])
        self.assertEqual(trial["model"], "example")

    def test_no_read_is_not_a_hook_hit_or_a_self_report(self):
        route = dict(stage="review")
        trial = self.run_trial(expected=["review"], hook_route=route)
        self.assertEqual(trial["hook_route"], route)
        self.assertEqual((trial["loaded"], trial["outcome"]), ([], "miss"))
        self.assertEqual(self.run_trial(expected=[])["outcome"], "skip")
        self.assertEqual(self.run_trial(done(command("1", "flow")), expected=[])["outcome"],
                         "false_trigger")

    def test_same_name_neighbor_is_not_the_plugin_and_other_version_is_uncertain(self):
        trial = self.run_trial(done(command("0", "review", root="/cache/another/1.5.0")),
                               expected=["review"])
        self.assertEqual(trial["loaded"], [])
        for root in ("/cache/harness-devflow/1.4.2", "$PLUGIN"):
            with self.subTest(root=root):
                self.assertIsNone(self.run_trial(done(command("1", "review", root=root)))["loaded"])

    def test_cache_version_conflict_cannot_be_overridden_by_root(self):
        other = ROOT.replace("1.5.0", "1.4.2")
        with self.assertRaisesRegex(ValueError, "version"):
            self.run_trial(done(command("1", "flow", root=other)), plugin_root=other)

    def test_backup_and_variable_prefixed_paths_are_not_confirmed(self):
        item = command("1", "flow")
        item["command"] += ".bak"
        self.assertEqual(self.run_trial(done(item), expected=[])["outcome"], "skip")
        for prefix in ("$CACHE", "${CACHE}", "$(pwd)"):
            with self.subTest(prefix=prefix):
                trial = self.run_trial(done(command("1", "flow", root=prefix + ROOT)), expected=["flow"])
                self.assertEqual(trial["outcome"], "unknown_positive")
                self.assertEqual(trial["confirmed"], [])

    def test_explicit_install_root_and_two_entries_in_one_command(self):
        root = "/opt/plugin source/harness-devflow"
        item = command("1", "flow", root)
        item["command"] = (f"sed -n '1,40p' '{root}/skills/flow/SKILL.md' && "
                           f"cat '{root}/skills/intake/SKILL.md'")
        item["aggregated_output"] += "\n---\nname: intake\n---"
        trial = self.run_trial(done(item), expected=["flow"], plugin_root=root)
        self.assertEqual((trial["loaded"], trial["outcome"]), (["flow", "intake"], "hit"))

    def test_literal_skill_assignment_must_be_read_by_the_same_command(self):
        one = command("1", "flow")
        assign = f"FLOW={ROOT}/skills/flow/SKILL.md; "
        one["command"] = assign + 'sed -n 1,200p "$FLOW"'
        self.assertEqual(self.run_trial(done(one))["loaded"], ["flow"])
        for tail in ('cat "$OTHER"', 'FLOW=another; cat "$FLOW"', 'echo "$FLOW"'):
            one["command"] = assign + tail
            self.assertIsNone(self.run_trial(done(one))["loaded"])

    def test_early_ambiguity_survives_later_confirmation_but_not_the_reverse(self):
        first = command("1", "flow", output="...truncated...")
        second = command("2", "implement")
        for bad in (first, command("1", "flow", output="---\nname: review\n---"),
                    dict(type="mcp_tool_call", id="1")):
            with self.subTest(kind=bad["type"]):
                trial = self.run_trial(done(bad), done(second), expected=["implement"])
                self.assertEqual(trial["confirmed"], ["implement"])
                self.assertIsNone(trial["loaded"])
                self.assertEqual(trial["outcome"], "unknown_positive")
                self.assertIsNone(trial["corrected"])
        trial = self.run_trial(done(second), done(first), expected=["implement"])
        self.assertEqual(trial["loaded"], ["implement"])
        self.assertIn("unconfirmed_read", trial["issues"])

    def test_explicit_missing_file_then_correct_read_is_observable(self):
        bad = command("0", "flow")
        bad.update(exit_code=1, aggregated_output=bad["command"][4:] + ": No such file or directory")
        trial = self.run_trial(done(bad), done(command("1", "review")), expected=["review"])
        self.assertEqual(trial["outcome"], "hit")

    def test_incomplete_turn_and_pending_commands_are_unknown(self):
        item = command("1", "flow")
        trial = self.run_trial(started(item), expected=[])
        self.assertFalse(trial["complete"])
        self.assertEqual(trial["outcome"], "unknown_negative")
        self.end.pop()
        trial = self.run_trial(done(item), expected=["flow"])
        self.assertIsNone(trial["loaded"])
        self.assertEqual(trial["confirmed"], ["flow"])
        self.assertIsNone(trial["usage"]["input_tokens"])
        with self.path.open("a") as stream:
            stream.write('{"type":"turn.')
        trial = host_trials.parse_trial(self.path, model="other", version="1.5.0")
        self.assertIn("invalid_json", trial["issues"])

    def test_no_raw_trace_in_score_and_memory_probe_counted_once_even_on_failure(self):
        probe = dict(type="command_execution", command="rg query /home/name/.codex/memories/MEMORY.md",
                     id="probe", exit_code=1, aggregated_output="private output")
        trial = self.run_trial(started(probe), done(probe), expected=[])
        self.assertEqual(trial["memory_attempts"], 1)
        self.assertEqual(trial["commands"], 1)
        for token in ("private", "query", "/home", "I read flow"):
            self.assertNotIn(token, json.dumps(trial))
        row = host_trials.observation("a", trial)
        self.assertEqual(set(row), {"id", "loaded", "evidence"})
        self.assertTrue(row["evidence"].startswith("CLI trace SHA256 "))
        environment = dict(model="example", version="1.5.0", host="test", neighbors=[],
                           package_sha256="a" * 64)
        self.path.write_text(json.dumps(dict(environment=environment, observations=[row])))
        result = routing.score({"a": dict(id="a", expected_first_skill_any_of=[], scenario="plain")},
                               "host", [self.path])
        self.assertEqual(result["overall"]["skip"], 1)
        self.assertEqual(result["safety"]["unknown"], 1)
