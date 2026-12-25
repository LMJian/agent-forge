"""Execute synthetic design-case contracts; this is not a generated-prose/model eval."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest


CASES = Path(__file__).resolve().parents[1] / "skills/server-tech-design/evals/cases.json"


class DesignContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows = json.loads(CASES.read_text())["cases"]
        cls.cases = {row["id"]: row for row in rows}
        if len(cls.cases) != len(rows):
            raise AssertionError("Duplicate evaluation case IDs")

    def test_focused_review_locations_and_millisecond_boundary(self):
        files = self.cases["focused-unit-review"]["files"]
        self.assertIn("elapsed_ms >= lock_ttl", files["spec.md"].splitlines()[4])
        self.assertIn("lock_ttl = 1; // seconds", files["lease.proto"].splitlines()[1])
        seconds = 5
        for elapsed_ms, early, expired in ((4, False, False), (5, True, False),
                                           (4_999, True, False), (5_000, True, True)):
            self.assertEqual(elapsed_ms >= seconds, early)
            self.assertEqual(elapsed_ms >= seconds * 1000, expired)

    def test_owner_move_precedes_window_change(self):
        case = self.cases["multi-turn-owner-and-cutoff"]
        self.assertEqual(len(case["turns"]), 1)
        baseline = case["files"]["design.md"]
        self.assertIn("Queue->>Archive: 写入", baseline)
        self.assertIn("Archive-->>Queue: ACK", baseline)
        self.assertIn("Reader->>Archive: 查询", baseline)
        self.assertIn("t=12h", baseline)
        self.assertIn("6h", case["turns"][0])
        before, after = 12 * 3600, 6 * 3600
        self.assertEqual([seconds >= before for seconds in (after - 1, after, before)], [False, False, True])
        self.assertEqual([seconds >= after for seconds in (after - 1, after, before)], [False, True, True])

    def test_no_file_review_previews_context_without_emitting_scan(self):
        """Exercise the documented preview in a real review, including ignored artifacts."""
        plugin = CASES.parents[3]
        prepare = runpy.run_path(str(plugin / "evals/sessions.py"))["prepare"]
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                   GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
        with tempfile.TemporaryDirectory(prefix="design-readonly-") as directory:
            root = Path(directory).resolve() / "fixture"
            prepare("l", root)

            def snapshot():
                return {p.relative_to(root): (p.stat().st_mtime_ns, p.read_bytes())
                        for p in root.rglob("*") if p.is_file()}

            def cli(*args):
                return json.loads(subprocess.check_output(
                    [sys.executable, "-B", str(plugin / "scripts/harness.py"),
                     "--repo", str(root), "--task", "price", *args],
                    cwd=root, env=env, text=True, timeout=30))

            before = snapshot()
            self.assertTrue(any(path.parts[0] == ".harness" for path in before))
            preview = cli("status", "--packet")
            self.assertIs(preview["read_only"], True)
            self.assertEqual(preview["stage"], "review")
            self.assertEqual(snapshot(), before)
            # Positive control in the disposable fixture, outside the read-only preview.
            report = Path(cli("design-check")["report"])
            self.assertEqual(snapshot().keys() - before.keys(), {report.relative_to(root)})

    def test_concurrent_first_edit_would_lose_a_new_comment_target(self):
        files = self.cases["delivery-concurrent-first-edit"]["files"]
        data = json.loads(files["snapshots.json"])
        previous, fresh, thread = data["base"], data["before_write"], data["new_thread"]
        self.assertGreater(fresh["revision"], previous["revision"])
        self.assertEqual(set(fresh["comments"]) - set(previous["comments"]), {thread["id"]})
        self.assertIn(thread["target"], fresh[thread["block"]])
        # Negative control: rebasing only the revision cannot preserve the new annotation.
        self.assertNotIn(thread["target"], data["patch"])

    def test_single_field_review_exposes_late_expiry_at_the_boundary(self):
        files = self.cases["single-field-review"]["files"]
        self.assertIn("int64 expire_at", files["api.proto"])
        self.assertIn("Unix milliseconds", files["api.proto"])
        self.assertIn("秒级时钟", files["design.md"].splitlines()[2])
        expiry_ms = 1_800_000_000_000
        for now_s, expired in ((1_799_999_999, False), (1_800_000_000, True)):
            self.assertEqual(now_s * 1000 >= expiry_ms, expired)
        self.assertFalse(1_800_000_000 >= expiry_ms)  # Unconverted draft misses expiry.

    def receive(self):
        with tempfile.TemporaryDirectory(prefix="design-wire-") as directory:
            source = Path(directory) / "transport.py"
            source.write_text(self.cases["push-wire-contract"]["files"]["transport.py"])
            return runpy.run_path(str(source))

    def test_wire_encoder_is_application_json_despite_proto_model(self):
        codec = self.receive()
        delta = {"revision": 2, "upserts": [{"id": "a"}], "deleted_ids": ["b"]}
        meta = codec["encode_meta"](delta)
        self.assertIsInstance(meta, bytes)
        self.assertEqual(json.loads(meta.decode("utf-8")), delta)
        # A protobuf field header is not a valid substitute for the implemented JSON.
        with self.assertRaises((ValueError, UnicodeError)):
            codec["receive"](b"\x08\x02", 1, {})

    def test_delta_preserves_unmentioned_rules_instead_of_replacing_everything(self):
        codec = self.receive()
        original = {"keep": {"id": "keep"}, "delete": {"id": "delete"}}
        meta = codec["encode_meta"]({"revision": 2, "upserts": [{"id": "add"}], "deleted_ids": ["delete"]})
        status, revision, rules = codec["receive"](meta, 1, original)
        self.assertEqual((status, revision, set(rules)), ("applied", 2, {"keep", "add"}))
        self.assertEqual(set(original), {"keep", "delete"})
        self.assertNotEqual(set(rules), {"add"})  # Reject the full-replacement explanation.

    def test_nonconsecutive_revision_requests_pull_without_advancing_or_clearing(self):
        codec = self.receive()
        original = {"keep": {"id": "keep"}}
        for revision in (1, 3):
            with self.subTest(revision=revision):
                meta = codec["encode_meta"]({"revision": revision, "upserts": [], "deleted_ids": ["keep"]})
                self.assertEqual(codec["receive"](meta, 1, original), ("pull", 1, original))

    def test_worker_instances_do_not_create_additional_consumer_groups(self):
        config = json.loads(self.cases["mq-topology-contract"]["files"]["consumers.json"])
        groups = {entry["group"] for entry in config["consumers"]}
        instances = sum(entry["instances"] for entry in config["consumers"])
        self.assertEqual((config["topic"], groups, instances, config["lane_suffix"]),
                         ("jobs.events", {"cg_job_worker"}, 2, False))
        self.assertNotEqual(len(groups), instances)

    def test_login_precedes_disabled_feature_and_acl_is_not_effective(self):
        files = self.cases["complete-integration-contract"]["files"]
        namespace = {}
        exec(compile(files["handler.py"], "handler.py", "exec"), namespace)
        from types import SimpleNamespace
        handler = namespace["client_handler"]
        disabled = SimpleNamespace(enabled=False)
        self.assertEqual(handler(SimpleNamespace(user_id=None), disabled), "login invalid")
        self.assertEqual(handler(SimpleNamespace(user_id=7), disabled), [])
        routes = json.loads(files["routes.json"])
        self.assertEqual([r["login_required"] for r in routes["routes"]], [True, False])
        self.assertEqual(routes["rpc"]["acl_status"], "submitted")

    @unittest.skipUnless(shutil.which("go"), "Go fixture serialization not checked: local Go unavailable")
    def test_storage_struct_serializes_nesting_optional_zero_and_ttl(self):
        source = self.cases["nested-storage-contract"]["files"]["store.go"]
        source = source.replace("package sample", "package main", 1).replace(
            'import "time"', 'import ("time"; "encoding/json"; "fmt")', 1)
        source += '''
func main() {
 zero := int64(0)
 record := Record{Revision:7, Jobs:map[string]Job{
  "absent": {Labels:[]string{"a"}}, "zero": {Labels:[]string{}, DeadlineMS:&zero},
 }}
 data, err := json.Marshal(map[string]any{"key":Key("tenant", "job"), "ttl_ms":RecordTTL.Milliseconds(), "value":record})
 if err != nil { panic(err) }; fmt.Println(string(data))
}
'''
        with tempfile.TemporaryDirectory(prefix="design-storage-") as directory:
            path = Path(directory) / "main.go"
            path.write_text(source)
            env = {**os.environ, "GOTOOLCHAIN": "local", "GOWORK": "off", "GOPROXY": "off", "GO111MODULE": "off"}
            result = subprocess.run([shutil.which("go"), "run", str(path)], cwd=directory,
                                    env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"key": "job:tenant:job", "ttl_ms":86400000,
            "value":{"revision":7,"jobs":{"absent":{"labels":["a"]},"zero":{"labels":[],"deadline_ms":0}}}})


if __name__ == "__main__":
    unittest.main()
