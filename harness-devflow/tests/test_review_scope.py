"""Real CLI, Git, test runner and gate. The two hosting services are fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from harness import gates, mr_checks, review_scope
from harness.engine import Workflow
from harness.model import HarnessError
from harness.storage import atomic_json, read_json
from test_workflow import RepoCase, engineering_assessment

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/harness.py"
LINK = "https://code.example/team/service/merge_requests/12"


class ScopeTests(RepoCase):
    def setUp(self):
        super().setUp()
        self.flow.abort("Start a separate existing-change review")
        self.flow = Workflow(self.root, "scope")
        config = read_json(self.root / ".harness/project.json")
        config["stage_checks"]["integration"] = []
        config["workflow"] = {}
        config["checks"]["unit"]["argv"].append("-v")
        atomic_json(self.root / ".harness/project.json", config)
        self.commit("Configure real local checks")
        self.git("branch", "-f", "main", "HEAD")
        self.base = self.git("rev-parse", "main")
        self.source = {"path": ".harness/runs/scope/artifacts/requirement.md", "quote": "Existing callers receive one."}
        self.write(self.source["path"], self.source["quote"])

    def cli(self, *args, expected=0):
        command = [sys.executable, str(SCRIPT), "--repo", str(self.root), "--task", self.flow.task]
        result = subprocess.run([*command, *args], text=True, capture_output=True, timeout=90)
        self.assertEqual(result.returncode, expected, (result.stderr or result.stdout)[:700])
        return json.loads(result.stderr if expected == 2 else result.stdout)

    def submit(self, details, warnings=(), expected=0):
        path = self.report("review", details=details, findings=[{"severity": "warning", "message": m} for m in warnings])
        result = read_json(path)
        del result["stage"], result["schema_version"]
        atomic_json(path, result)
        return self.cli("submit", "--result", str(path), expected=expected)

    def test_full_review_rejects_branch_only_history_even_after_a_green_run(self):
        self.write("feature.py", "def ReportReadCallback(): pass\n")
        self.commit("Only this feature has the callback")
        introduced = self.git("rev-parse", "HEAD")
        self.write("tests/test_legacy.py", "from test_base import TestBase\n# legacy callback\n")
        self.git("add", "tests")
        self.write("feature.py", "def ReportReadCallback(): pass\n# legacy callback\n")
        self.write("tests/test_sample.py", "# 兼容历史数据\n")
        self.cli("start-review", "--base", "HEAD", "--target-ref", "main", "--goal", "Review current feature",
                 "--acceptance", "待确认是否保留回传")
        packet = self.cli("next")
        scope = self.cli("review-scope")
        trace = self.cli("review-origin", "--path", "feature.py", "--symbol", "ReportReadCallback")
        self.assertFalse(trace["in_baseline"])
        self.assertEqual(trace["first_change_in_path"], introduced)
        self.assertEqual(packet["review_scope"]["id"], scope["id"])
        self.assertEqual(scope["base_sha"], self.base)
        self.assertEqual(set(scope["items"]), {"compatibility:feature.py", "compatibility:tests/test_legacy.py",
                                              "compatibility:tests/test_sample.py", "acceptance:1"})
        self.assertEqual(self.cli("verify")["status"], "passed")
        self.assertIn("scope_review", self.submit({}, expected=2)["error"])
        decision = {"status": "verified", "reason": "Preserve the existing value for old users", "source": self.source,
                    "origin": {"kind": "baseline", "path": "feature.py", "symbol": "ReportReadCallback",
                               "breakage": "Old consumers cannot read the result"},
                    "cases": {"legacy_input": {"check": "unit", "baseline": "1", "observed": "1", "marker": "test_value"}}}
        items = {key: decision for key in scope["items"]}
        items["acceptance:1"] = {"status": "deferred", "reason": "Callback decision remains open"}
        body = {"scope_review": {"id": scope["id"], "items": items}}
        # The packet names the inventory review_scope. Submission contains the assessment.
        reversed_key = self.submit({"review_scope": body["scope_review"]}, expected=2)["error"]
        self.assertIn("details.review_scope", reversed_key)
        self.assertIn("details.scope_review", reversed_key)
        self.assertIn("items", reversed_key)
        warning = ["Callback decision remains open"]
        self.assertIn("missing from baseline", self.submit(body, warning, 2)["error"])
        # Remove the unsupported feature and sample; retain a real baseline regression.
        (self.root/"feature.py").unlink()
        (self.root/"tests/test_sample.py").unlink()
        self.write("tests/test_legacy.py", """import unittest
from base import value
class Existing(unittest.TestCase):
    def test_legacy_input(self):
        self.assertEqual(value(), 1)
""")
        self.commit("Drop branch-only compatibility")
        self.assertEqual(self.cli("verify")["status"], "passed")
        self.assertIn("stale scope_review", self.submit(body, warning, 2)["error"])
        fresh = self.cli("review-scope")
        body["scope_review"] = {"id": fresh["id"], "items": {k: items[k] for k in fresh["items"]}}
        decision["origin"].update(path="base.py", symbol="def value():")
        case = decision["cases"]["legacy_input"]
        case["marker"] = "test_never_executed"
        self.assertIn("executed regression", self.submit(body, warning, 2)["error"])
        case["marker"] = "test_legacy_input"
        case["observed"] = "changed result"
        error = self.submit(body, warning, 2)["error"]
        self.assertIn("compatibility:tests/test_legacy.py/legacy_input", error)
        self.assertIn("failing baseline", error)
        case["observed"] = "1"
        self.assertIn("unresolved warning", self.submit(body, expected=2)["error"])
        self.assertEqual(self.submit(body, warning)["status"], "complete")
        self.assertEqual(gates.gate(self.flow)["status"], "pass")

    def test_platform_status_cannot_be_promoted_by_local_success(self):
        config = read_json(self.root / ".harness/project.json")
        config["checks"]["lint"] = {"argv": [sys.executable, "-m", "tabnanny", "feature.py"]}
        config["stage_checks"]["review"].append("lint")
        atomic_json(self.root / ".harness/project.json", config)
        self.git("remote", "add", "origin", "git@code.example:team/service.git")
        self.write("feature.py", "enabled = True\n")
        self.commit("MR version")
        remote = self.git("rev-parse", "HEAD")
        self.write("feature.py", "enabled = False\n")
        self.commit("Candidate")
        local = self.git("rev-parse", "HEAD")
        tool = self.write(".git/fakes/bytedcli", """#!%s
import sys, json
assert sys.argv[1:3] == ['-j','codebase'] and sys.argv[-2:] == ['-R','team/service']
data=json.load(open('.git/platform.json'))
if sys.argv[3:5]==['mr','view']:
    result=data['mr']
else:
    assert sys.argv[3:6]==['checks','list','--commit'] and data['ci']['ref']['commit']==sys.argv[6]
    result=data['ci']
print(json.dumps({'status':'success','data':result}))
""" % sys.executable)
        tool.chmod(0o755)
        def platform(sha, *states):
            rows = [{"CommitId": sha, "Name": name, "Conclusion": status, "Annotations": [{"Path": "feature.py"}]}
                    for name, status in states]
            atomic_json(self.root / ".git/platform.json", {
                "mr": {"merge_request": {"Number": 12, "Status": "open", "Title": "Enable", "Description": "First version",
                                         "SourceBranchName": "feature/example", "TargetBranchName": "main"},
                       "version": {"SourceCommitId": sha, "TargetCommitId": self.base}},
                "ci": {"ref": {"commit": sha}, "check_runs": rows, "total_count": len(rows)}})
        with patch.dict(os.environ, PATH=str(tool.parent) + os.pathsep + os.environ["PATH"]):
            platform(remote, ("Lint", "failure"), ("Lint", "success"), ("Coverage", "cancelled"))
            self.cli("start-review", "--mr", LINK, "--goal", "Review candidate", "--acceptance", "Existing value")
            packet = self.cli("next")
            self.assertEqual(packet["mr"]["base"], self.base)
            self.assertEqual(self.cli("verify")["status"], "passed")
            self.assertIn("description", self.submit({}, expected=2)["error"])
            warnings = ["Coverage cancelled", "Description still says enabled"]
            lint = {"state": "failure", "status": "unrelated", "reason": "Unrelated"}
            mr = {"description": "outdated", "contract": warnings[1], "head": remote,
                  "description_id": packet["mr"]["description_id"], "checks": {
                      "Lint": lint, "Coverage": {"state": "cancelled", "status": "pending", "reason": warnings[0]}}}
            details = {"mr_review": mr}
            self.assertIn("unrelated path", self.submit(details, warnings, 2)["error"])
            lint.update(status="local_fix", reason="Removed unsupported switch", check="unit", reproduction="value stays one")
            self.assertIn("matching lint", self.submit(details, warnings, 2)["error"])
            lint.update(check="lint", reproduction="Python indentation check passed")
            self.assertEqual(self.submit(details, warnings)["status"], "complete")
            self.assertEqual(self.cli("mr-status", expected=1)["status"], "head_mismatch")
            self.assertEqual(gates.gate(self.flow)["status"], "pass")
            platform(local, ("Lint", "failure"), ("Lint", "running"))
            self.assertEqual(self.cli("mr-status", expected=1)["status"], "failed")
            with self.assertRaisesRegex(HarnessError, "source changed"):
                gates.gate(self.flow)
            platform(local, ("Lint", "succeeded"))
            self.assertEqual(self.cli("mr-status", expected=1)["outstanding"]["Coverage"]["state"], "missing")
            platform(local, ("Lint", "succeeded"), ("Coverage", "succeeded"))
            self.assertEqual(self.cli("mr-status")["status"], "passed")
            self.write("next.py", "value = 3\n")
            self.commit("Unrelated later local work")
            self.assertEqual(self.cli("mr-status")["expected"], local)
            data = read_json(self.root / ".git/platform.json")
            data["mr"]["version"]["TargetCommitId"] = remote
            atomic_json(self.root / ".git/platform.json", data)
            moved = self.cli("mr-status", expected=1)
            self.assertEqual(moved["status"], "target_mismatch")
            self.assertEqual(moved["expected_target_sha"], self.base)
            self.assertEqual(moved["target_sha"], remote)

    def test_branch_sdk_sample_and_unsettled_quote_are_not_release_evidence(self):
        for path, symbol in [("base.py", "250: optional"), ("base.py", "reporting.written_at"),
                             ("tests/test_base.py", "test_value")]:
            with self.assertRaises(HarnessError):
                review_scope.provenance(self.root, self.base, {
                    "kind": "baseline", "path": path, "symbol": symbol, "breakage": "Unsupported caller"}, [])
        self.write(self.source["path"], "待确认 " + self.source["quote"])
        with self.assertRaisesRegex(HarnessError, "Unsettled"):
            review_scope.evidence(self.root, self.source, [])
        for env in ("ppe_demo", "prod"):
            quote = "independent consumer client-a v1 in " + env
            self.write(self.source["path"], quote)
            proof = {**self.source, "quote": quote, "kind": "release", "version": "v1", "consumer": "client-a",
                     "environment": env, "exit": "v1 retired", "breakage": "v1 cannot decode"}
            if env == "prod":
                review_scope.provenance(self.root, self.base, proof, [])
            else:
                with self.assertRaisesRegex(HarnessError, "independent releases"):
                    review_scope.provenance(self.root, self.base, proof, [])

    def observation_checks(self):
        path = self.root / ".harness/project.json"
        config = read_json(path)
        config["checks"]["unit"]["budget"] = {
            "workload": {"path": "lookup"}, "inputs": [],
            "metrics": {"business_io_delta": {"area": "io", "unit": "count", "min": 0, "max": 0}}}
        atomic_json(path, config)
        assessment = engineering_assessment()
        assessment["io"] = {"reason": "Compare operation counts per request", "checks": ["unit"]}
        return assessment

    def test_observation_intake_requires_sources_even_when_the_emitter_is_unchanged(self):
        assessment = self.observation_checks()
        self.cli("start", "--base", "main", "--profile", "light", "--observation", "--goal", "Measure lookup age")
        self.assertIn("observation_fields", self.cli("next")["engineering"]["instruction"])
        details = {"acceptance": ["age when known"], "approach": "Reuse the lookup response",
                   "verification": "Compare reads with and without the observer",
                   "modules": [{"id": "core", "depends_on": [], "acceptance": ["age when known"]}]}
        with self.assertRaisesRegex(HarnessError, "business I/O delta"):
            self.flow.complete("intake", str(self.report("intake", details=details)))
        details["engineering"] = assessment
        with self.assertRaisesRegex(HarnessError, "observation_fields"):
            self.flow.complete("intake", str(self.report("intake", details=details)))
        details["observation_fields"] = {"age": {"source": "response.timestamp"}}
        with self.assertRaisesRegex(HarnessError, "age.missing"):
            self.flow.complete("intake", str(self.report("intake", details=details)))
        details["observation_fields"]["age"]["missing"] = "omit"
        self.flow.complete("intake", str(self.report("intake", details=details)))
        self.write("fields.py", "def fields(response): return {'age': response.timestamp}\n")
        scope = self.cli("review-scope")
        item = {"status": "verified", "reason": "Capture age",
                "source": {"path": "fields.py", "quote": "response.timestamp"}}
        with self.assertRaisesRegex(HarnessError, "independent requirement"):
            review_scope.validate(self.flow, self.flow.load(), {"details": {
                "scope_review": {"id": scope["id"], "items": {"reporting:<task>": item}}}})
        changed = {"age": {"source": "new store", "missing": "zero"}}
        with self.assertRaisesRegex(HarnessError, "reopen intake"):
            review_scope.validate(self.flow, self.flow.load(), {"details": {"observation_fields": changed}})

    def test_reporting_invariants_and_count_gap_on_the_public_cli(self):
        assessment = self.observation_checks()
        path = self.root / ".harness/project.json"
        config = read_json(path)
        config["checks"]["other"] = {"argv": [sys.executable, "-m", "unittest", "discover",
                                              "-s", "tests", "-p", "test_base.py", "-v"]}
        config["stage_checks"]["review"].append("other")
        atomic_json(path, config)
        self.write("events.py", """def call(stage, telemetry):
    if stage == 'early':
        return 'error'
    telemetry.rpc += 1
    if telemetry.enabled:
        try:
            telemetry.send_event(stage)
        except (TimeoutError, ValueError):
            pass
    return 'error' if stage == 'cursor' else 'ok'
""")
        self.write("tests/test_events.py", """import json, os, unittest
from pathlib import Path
from events import call
class Sink:
    def __init__(self, enabled=True):
        self.enabled, self.rpc, self.sent, self.writes = enabled, 0, 0, 0
    def send_event(self, stage):
        if stage == 'failure': raise ValueError()
        if stage == 'timeout': raise TimeoutError()
        self.sent += 1

class Contract(unittest.TestCase):
    delta = 0

    @classmethod
    def tearDownClass(cls):
        Path(os.environ["HARNESS_METRICS_FILE"]).write_text(json.dumps({
            "workload": {"path": "lookup"},
            "measurements": {"business_io_delta": {"value": cls.delta, "unit": "count"}}}))

    def run_call(self, stage, enabled=True):
        sink = Sink(enabled)
        result = call(stage, sink)
        Contract.delta += abs(sink.rpc - int(stage != "early")) + sink.writes
        return result, sink.rpc, sink.sent
    def test_switch(self):
        self.assertEqual(self.run_call('ok'), ('ok', 1, 1))
        self.assertEqual(self.run_call('ok', False), ('ok', 1, 0))
    def test_early(self):
        self.assertEqual(self.run_call('early'), ('error', 0, 0))
    def test_cursor(self):
        self.assertEqual(self.run_call('cursor'), ('error', 1, 1))
    def test_failure(self):
        self.assertEqual(self.run_call('failure'), ('ok', 1, 0))
    def test_timeout(self):
        self.assertEqual(self.run_call('timeout'), ('ok', 1, 0))
""")
        self.cli("start-review", "--target-ref", "main", "--goal", "Review instrumentation", "--observation",
                 "--acceptance", "Do not change tool results")
        self.cli("next")
        original = (self.root / "events.py").read_text()
        self.write("events.py", original.replace("rpc += 1", "rpc += 1\n    telemetry.writes += 1"))
        self.assertEqual(self.cli("verify", expected=1)["status"], "failed")
        receipt = self.flow.load()["runs"][-1]
        self.assertEqual(receipt["exit_code"], 0)
        self.assertIn("business_io_delta", receipt["error"])
        self.write("events.py", original)
        self.flow.reopen("review", "Removed the redundant write")
        self.cli("next")
        self.assertEqual(self.cli("verify")["status"], "passed")
        scope = self.cli("review-scope")
        cases = {}
        gap = "Validation never reaches the RPC. A cursor failure occurs after the event."
        item = {"reason": gap, "source": self.source, "status": "verified", "cases": cases}
        data = {"engineering": assessment, "scope_review": {"id": scope["id"], "items": {"reporting:<task>": item}}}
        self.assertIn("observation_fields", self.submit(data, expected=2)["error"])
        data["observation_fields"] = {"action": {"source": "current operation", "missing": "skip event"}}
        item["status"] = "not_applicable"
        self.assertIn("cannot be waived", self.submit(data, expected=2)["error"])
        item["status"] = "verified"
        for key, name, count, result in (("on_off", "switch", 1, "ok"), ("early_failure", "early", 0, "error"),
                                         ("post_rpc_failure", "cursor", 1, "error")):
            cases[key] = {"check": "unit", "marker": "test_" + name, "entries": 1, "rpc_calls": count,
                          "events": count, "baseline": result, "observed": result}
        self.assertIn("counterexamples", self.submit(data, [gap], 2)["error"])
        for mode in ("failure", "timeout"):
            cases["send_" + mode] = dict(cases["on_off"], marker="test_" + mode, events=0)
        cases["send_timeout"] = {"not_applicable": "no incidents seen"}
        self.assertIn("cannot be waived", self.submit(data, [gap], 2)["error"])
        cases["send_timeout"] = dict(cases["on_off"], marker="test_timeout", events=0)
        self.assertIn("event count gaps", self.submit(data, expected=2)["error"])
        cases["post_rpc_failure"]["observed"] = "ok"
        self.assertIn("differs", self.submit(data, [gap], 2)["error"])
        cases["post_rpc_failure"]["observed"] = "error"
        timeout = cases["send_timeout"]
        cases["early_failure"]["events"] = 1
        cases["send_timeout"] = dict(timeout, events=2)
        self.assertIn("event count gaps", self.submit(data, expected=2)["error"])
        cases["early_failure"]["events"] = 0
        cases["send_timeout"] = dict(timeout, entries=0)
        self.assertIn("at least one request", self.submit(data, [gap], 2)["error"])
        cases["send_timeout"] = dict(timeout, check="other", marker="test_value")
        self.assertIn("business_io_delta", self.submit(data, [gap], 2)["error"])
        cases["send_timeout"] = timeout
        self.assertEqual(self.submit(data, [gap])["status"], "complete")

    def test_storage_boundary_and_idempotency_evidence(self):
        self.write("store.py", """def save(rows, value):
    if len(value.encode()) <= 8:
        rows[value] = value
""")
        self.commit("Old storage contract")
        self.cli("start-review", "--base", "HEAD", "--goal", "Assess write metadata",
                 "--acceptance", "Preserve existing writes")
        self.write("store.py", """schema = 'ALTER TABLE messages ADD stamp INT'
def save(rows, value, stamp=0):
    if len(value.encode()) <= 8:
        rows[value] = (value, stamp)
def read(row):
    return row[0] if isinstance(row, tuple) else row
""")
        self.write("tests/test_store.py", """import unittest
from store import save, read
class Storage(unittest.TestCase):
    def setUp(self):
        self.rows = {}
    def test_boundary(self):
        save(self.rows, 'abcde中', 1)
        self.assertIn('abcde中', self.rows)
    def test_retry(self):
        save(self.rows, 'same', 1)
        save(self.rows, 'same', 2)
        self.assertEqual(len(self.rows), 1)
    def test_old(self):
        self.assertEqual(read('old'), 'old')
    def test_copy(self):
        save(self.rows, 'item', 12)
        self.assertEqual(read(dict(self.rows)['item']), 'item')
    def test_mixed(self):
        for v in ('x'*9, 'valid'):
            save(self.rows, v)
        self.assertEqual(list(self.rows), ['valid'])
""")
        self.cli("next")
        self.assertEqual(self.cli("verify")["status"], "passed")
        scope = self.cli("review-scope")
        cases = {}
        item = {"reason": "Keep each payload and deduplication key stable", "source": self.source,
                "status": "verified", "cases": cases}
        data = {"scope_review": {"id": scope["id"], "items": {"storage:store.py": item}}}
        for key, test, result in (("size_boundary", "boundary", "fits"), ("retry_identity", "retry", "one key"),
                                  ("old_data", "old", "old"), ("copy_filter", "copy", "item"),
                                  ("mixed_batch", "mixed", "valid")):
            cases[key] = {"check": "unit", "marker": "test_" + test, "baseline": result, "observed": result}
        for key in ("size_boundary", "retry_identity"):
            case = cases.pop(key)
            self.assertIn("counterexamples", self.submit(data, expected=2)["error"])
            cases[key] = case
        self.assertEqual(self.submit(data)["status"], "complete")

    def test_scanner_ignores_documentation_strings_and_validation_skips_history(self):
        self.write("parser.py", 'import re\npattern = re.compile("legacy|fallback")\n')
        self.write("tests/test_parser.py", 'sample = """legacy example\n# compatibility\n"""\n')
        self.assertEqual(review_scope.inventory(self.root, {"base_sha": self.base})["items"], {})
        with patch.object(review_scope, "origin", side_effect=AssertionError("unnecessary history lookup")):
            review_scope.provenance(self.root, self.base, {"kind": "baseline", "path": "base.py",
                                    "symbol": "def value():", "breakage": "Existing reader fails"}, [])

    def test_storage_false_positive_requires_the_actual_code(self):
        self.write("request.go", 'package api\ntype Request struct { Name string }\n')
        self.commit("API model")
        self.write("request.go", 'package api\ntype Request struct { Name string ' + chr(96) + 'json:"name"' + chr(96) + ' }\n')
        state = {"base_sha": self.git("rev-parse", "HEAD")}
        scope = review_scope.inventory(self.root, state)
        item = {"status": "not_applicable", "reason": "Request JSON never enters storage", "source": self.source}
        report = {"details": {"scope_review": {"id": scope["id"], "items": {"storage:request.go": item}}}}
        with self.assertRaisesRegex(HarnessError, "flagged code"):
            review_scope.validate(self.flow, state, report)
        item["source"] = {"path": "request.go", "quote": self.root.joinpath("request.go").read_text()}
        self.assertEqual(review_scope.validate(self.flow, state, report), ["request.go"])

    def test_marker_must_identify_a_completed_case(self):
        path = self.write("stderr.log", "=== RUN   test_early\n--- SKIP: test_early\n"
                          "test_early_extra ... ok\ncheck test_early started\n--- PASS: test_real (0.01s)\n")
        runs = [{"evidence": [{"path": str(path)}]}]
        self.assertFalse(review_scope.executed(self.root, runs, "test_early"))
        self.assertTrue(review_scope.executed(self.root, runs, "test_real"))

    def test_same_field_on_another_request_is_not_an_existing_caller(self):
        self.assertFalse(review_scope.has_symbol("struct Read { 17: optional string CallID }",
                                                 "7: optional string CallID", "Read"))
        original = "struct Callback {\n  7: optional string CallID\n}\n"
        self.write("service.thrift", original)
        self.commit("Callback only")
        base = self.git("rev-parse", "HEAD")
        self.write("service.thrift", original + "struct Read {\n  7: optional string CallID\n}\n")
        self.commit("Read starts passing the field")
        self.cli("start-review", "--base", base, "--goal", "Trace request changes", "--acceptance", "Trace read")
        args = ["review-origin", "--path", "service.thrift", "--symbol", "7: optional string CallID"]
        self.assertIn("owner", self.cli(*args, expected=2)["error"])
        self.assertTrue(self.cli(*args, "--owner", "Callback")["in_baseline"])
        read = self.cli(*args, "--owner", "Read")
        self.assertFalse(read["in_baseline"])
        self.assertEqual(read["first_change_in_path"], self.git("rev-parse", "HEAD"))

    def test_nested_fixture_cannot_use_unrelated_top_level_field(self):
        self.write("summary.go", 'package store\ntype Summary struct { Generated int64 }\n')
        self.commit("The existing format only has a top-level time")
        base = self.git("rev-parse", "HEAD")
        self.write("tests/test_sample.py", """legacy = '{"reporting":{"generated_at":200}}'\n""")
        scan = review_scope.inventory(self.root, {"base_sha": base})
        nested = scan["items"]["compatibility:tests/test_sample.py"]["objects"]
        proof = {"kind": "baseline", "path": "summary.go", "symbol": "Generated int64", "breakage": "Missing time"}
        with self.assertRaisesRegex(HarnessError, "nested object reporting"):
            review_scope.provenance(self.root, base, proof, [], nested)

    def test_wire_storage_and_reporting_require_distinct_risks(self):
        self.write("record.go", "package store\ntype Value struct { ID string }\n")
        self.commit("Record before instrumentation")
        base = self.git("rev-parse", "HEAD")
        self.write("record.go", 'package store\ntype Value struct { When int ' + chr(96) + 'json:"when"' + chr(96) + ' }\n'
                   'func save() { gopool.CtxGo(ctx, func(){ telemetry.SendEvent(Digest(value)) }) }\n')
        self.write("info.thrift", "struct Info {\n 250: optional string context\n}\n")
        scope = review_scope.inventory(self.root, {"base_sha": base})
        self.assertEqual(set(scope["items"]), {"wire:info.thrift", "mechanism:record.go", "storage:record.go",
                                               "reporting:record.go", "identity:record.go"})
        self.assertEqual(set(scope["items"]["storage:record.go"]["cases"]),
                         {"old_data", "mixed_batch", "retry_identity", "copy_filter", "size_boundary"})
        self.assertNotIn("send_timeout", scope["items"]["reporting:record.go"]["cases"])
        state = {"base_sha": base, "observation": True}
        observed = review_scope.inventory(self.root, state)
        self.assertEqual(observed["items"]["reporting:<task>"]["paths"], ["info.thrift", "record.go"])
        state["review_context"] = {"acceptance": ["Use existing results only"]}
        self.assertNotEqual(observed["id"], review_scope.inventory(self.root, state)["id"])


class DecisionTests(unittest.TestCase):
    def test_github_rollup_and_empty_checks(self):
        meta = {"state": "OPEN", "isCrossRepository": False, "title": "Title", "headRefName": "feature", "baseRefName": "main",
                "headRefOid": "a"*40, "baseRefOid": "b"*40, "statusCheckRollup": []}
        with (patch.object(mr_checks, "identity", return_value=("team/project", "pull", "77")),
                patch.object(mr_checks, "query", return_value=meta)):
            link = "https://github.com/team/project/pull/77"
            self.assertTrue(mr_checks.pending(mr_checks.snapshot(None, link)))
            meta["isCrossRepository"] = True
            with self.assertRaisesRegex(HarnessError, "Fork"):
                mr_checks.snapshot(None, link)
            meta["isCrossRepository"] = False
            meta["statusCheckRollup"] = [{"context": "verify", "state": "SUCCESS"},
                                         {"name": "lint", "conclusion": "CANCELLED"}]
            self.assertEqual(set(mr_checks.pending(mr_checks.snapshot(None, link))), {"lint"})

    def test_generic_fix_permission_is_not_consent(self):
        for note in ("Use harness-devflow to fix and push", "按最新方案 review，修复并 push", "待确认是否兼容", "Approve", "同意修复所有问题", "Do not approve the RPC"):
            with self.assertRaises(HarnessError):
                review_scope.assert_decision(note)
        self.assertTrue(review_scope.protects_existing("分支 SDK 已生成，保留编号"))
        self.assertFalse(review_scope.protects_existing("移除旧协议兼容层"))
        review_scope.assert_decision("批准新增 250 号公共字段")
        review_scope.assert_decision("Approve", pinned=True)
        review_scope.assert_decision("批准新增公共字段，先不要 push")
        review_scope.assert_decision("Approve the field, do not push")
