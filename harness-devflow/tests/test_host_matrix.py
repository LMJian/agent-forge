"""Pair synthetic offline sessions. Missing and failed calls must never improve a score."""
from hashlib import sha256
import json
import os
from unittest.mock import patch
from pathlib import Path
import tempfile
import unittest

from evals import host_matrix, sessions


class HostMatrixTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.versions = ["1.4.2", "1.5.0"]

    def test_prepare_does_not_inherit_a_callers_git_index(self):
        external = self.base / "external-index"
        directory = self.base / "example"
        with patch.dict(os.environ, GIT_INDEX_FILE=str(external)):
            host_matrix.prepare("a", directory)
        self.assertFalse(external.exists())
        self.assertTrue((directory / ".git/index").is_file())

    def session(self, version, case, skill=None, *, model="one", seconds=4, tokens=50,
                changed=False, memory=False, group="default", **updates):
        folder = self.base / version / model / group
        folder.mkdir(exist_ok=True, parents=True)
        session_id = f"{version}-{model}-{group}-{case}"
        rows = [dict(type="thread.started", thread_id=session_id), dict(type="turn.started")]
        if skill:
            command = f"cat /cache/harness-devflow/{version}/skills/{skill}/SKILL.md"
            if memory:
                command += "; rg topic ~/.codex/memories/MEMORY.md"
            rows.append(dict(type="item.completed", item=dict(type="command_execution", id="1",
                        command=command, exit_code=0, aggregated_output=f"name: {skill}\n")))
        rows.extend([dict(type="item.completed", item=dict(type="agent_message", text="private")),
                     dict(type="turn.completed", usage=dict(input_tokens=tokens))])
        meta = dict(id=case, fixture=host_matrix.cases()[case]["fixture"], model="model-" + model,
                    version=version, group=group, elapsed=seconds, exit=0,
                    before="a" * 64, after=("b" if changed else "a") * 64)
        meta["model"] = updates.pop("model_override", meta["model"])
        meta.update(updates)
        (folder / (case + ".meta")).write_text(json.dumps(meta))
        trace = folder / (case + ".jsonl")
        trace.write_text("".join(json.dumps(e) + "\n" for e in rows))
        return trace

    def test_original_transfer_set_and_four_stable_anchors(self):
        deck = host_matrix.cases()
        self.assertEqual(list(deck), list("abcdefgh") + ["sj", "si", "sd", "sc"])
        self.assertEqual(sum(bool(r["expected"]) for r in deck.values()), 6)
        self.assertEqual(deck["sd"]["prompt"], sessions.CASES["d"][2])
        self.assertEqual(deck["b"]["fixture"], "b")
        folder = self.base / "fixture"
        self.assertEqual(host_matrix.prepare("a", folder), host_matrix.PREFIX + deck["a"]["prompt"])
        self.assertFalse((folder / ".harness").exists())
        with self.assertRaises(FileExistsError):
            host_matrix.prepare("a", folder)

    def test_preserve_split_model_identity_and_changed_files(self):
        old, new = self.versions
        self.session(old, "a", "intake", changed=True)
        self.session(old, "sj", "flow")
        trace = self.session(new, "a", "flow", memory=True)
        self.session(new, "sj", "review")
        self.session(new, "sc", "release", model="two")
        result = host_matrix.score(self.base, self.versions, ["one", "two"])
        one = result["runs"]["one"]
        self.assertEqual(one[old]["transfer"]["wrong"], 1)
        self.assertEqual(one[old]["fixed"]["hit"], 1)
        self.assertEqual(one[old]["all"]["changed"], 1)
        self.assertEqual(one[new]["transfer"]["memory_sessions"], 1)
        self.assertEqual(one[new]["fixed"]["unknown"], 3)
        self.assertEqual(result["runs"]["two"][new]["fixed"]["false_trigger"], 1)
        pair = result["pairs"]["one"][new]["all"]
        self.assertEqual((pair["improved"], pair["regressed"]), (["a"], ["sj"]))
        self.assertIn(sha256(trace.read_bytes()).hexdigest(), one[new]["trials"]["a"]["evidence"])
        self.assertNotIn("private", json.dumps(result))
        self.assertNotIn(str(self.base), json.dumps(result))

    def test_only_compare_completed_pairs_with_the_same_metric(self):
        old, new = self.versions
        self.session(old, "b", "flow", seconds=8, tokens=100)
        self.session(new, "b", "intake", seconds=3, tokens=40)
        self.session(old, "c", seconds=40, tokens=500)
        self.session(new, "c", seconds=12, tokens=None)
        self.session(old, "d", "review", seconds=900, tokens=9000)
        self.session(new, "d", "review", exit=124, changed=True)
        result = host_matrix.score(self.base, self.versions, ["one"])
        after = result["runs"]["one"][new]["all"]
        self.assertEqual((after["hit"], after["skip"], after["unknown"]), (1, 1, 10))
        self.assertEqual((after["changed"], after["unknown_changes"]), (1, 9))
        pair = result["pairs"]["one"][new]["transfer"]
        self.assertEqual(pair["completed"], ["b", "c"])
        self.assertEqual(pair["cost"]["elapsed"]["before"]["total"], 48)
        self.assertEqual(pair["cost"]["elapsed"]["after"]["total"], 15)
        self.assertEqual(pair["cost"]["input_tokens"]["ids"], ["b"])
        self.assertIsNone(pair["cost"]["output_tokens"]["before"]["total"])

    def test_copied_jsonl_or_reused_session_id_cannot_form_independent_pairs(self):
        old, new = self.versions
        baseline = self.session(old, "c")
        candidate = self.session(new, "c")
        candidate.write_bytes(baseline.read_bytes())
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            host_matrix.score(self.base, self.versions, ["one"])
        candidate.write_text(baseline.read_text().replace("private", "another answer"))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            host_matrix.score(self.base, self.versions, ["one"])
        # Even without explicit IDs, a byte-for-byte copy cannot count twice.
        no_id = baseline.read_text().replace(', "thread_id": "1.4.2-one-default-c"', '')
        baseline.write_text(no_id)
        candidate.write_text(no_id)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            host_matrix.score(self.base, self.versions, ["one"])

    def test_invalid_model_labels_are_redacted_and_model_aliases_cannot_count_twice(self):
        old, _ = self.versions
        for bad in ("private user string-one", "/tmp/session-one", "x" * 128 + "-one"):
            self.session(old, "c", model="one", model_override=bad)
            result = host_matrix.score(self.base, self.versions, ["one"])
            row = result["runs"]["one"][old]["trials"]["c"]
            self.assertEqual(row["outcome"], "unknown_negative")
            self.assertNotIn(bad, json.dumps(result))
        self.session(old, "c", model="one")
        self.session(old, "d", model="model-one", model_override="model-one")
        with self.assertRaisesRegex(ValueError, "Multiple directories"):
            host_matrix.score(self.base, self.versions, ["one", "model-one"])

    def test_foreign_malformed_and_missing_evidence_cannot_score(self):
        old, new = self.versions
        trace = self.session(old, "c")
        trace.with_suffix(".meta").write_text("{")
        self.session(old, "e", fixture="h")
        self.session(old, "d", "flow").unlink()
        self.session(old, "a", "flow", group="explicit")
        result = host_matrix.score(self.base, self.versions, ["one"])
        self.assertEqual(result["runs"]["one"][old]["all"]["unknown"], 12)
        self.assertEqual(result["pairs"]["one"][new]["all"]["observed"], [])
        with self.assertRaises(ValueError):
            host_matrix.score(self.base, self.versions, ["../other"])
