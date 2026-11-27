"""Real Git/CLI drift, prospective approval and delivery-gate regressions."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import design_guard, gates, runner
from harness import git as vcs
from harness.cli import main
from harness.engine import Workflow, init_project
from harness.model import HarnessError
from harness.storage import atomic_json, read_json
from test_workflow import engineering_assessment


GO = '''package demo
type Record struct { ID string `json:"id"` }
const recordTTL = 60
func storageKey(user string) string { return "v1:" + user }
func routes(r *Router) { r.GET("/items", handler) }
func helper(x int) int { return x + 1 }
'''


@unittest.skipUnless(shutil.which("go"), "Go parser integration requires a local Go toolchain")
class DesignGuardTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                                     "GIT_TERMINAL_PROMPT": "0"})
        env.start(); self.addCleanup(env.stop)
        temp = tempfile.TemporaryDirectory(prefix="harness-design-guard-")
        self.addCleanup(temp.cleanup); self.root = Path(temp.name).resolve()
        self.git("init", "-b", "main"); self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.test"); self.git("config", "commit.gpgsign", "false")
        self.write("service.go", GO)
        init_project(self.root, "main")
        config = read_json(self.root / ".harness/project.json")
        config["checks"] = {"unit": {"argv": [sys.executable, "-c", "assert 2 + 2 == 4"]}}
        config["stage_checks"] = {"review": ["unit"], "integration": []}
        config["workflow"] = {"profile": "light", "target": "local", "isolation": "checkout"}
        config["contract_paths"] = {"storage": ["config/storage.json"]}
        atomic_json(self.root / ".harness/project.json", config)
        self.commit()
        self.flow = Workflow(self.root, "guard")
        self.flow.start("Review changed API", "HEAD", options={"entry": "review", "profile": "light"}, acceptance=["contract"])

    def git(self, *args): return vcs.git(self.root, *args)
    def write(self, name, value):
        path = self.root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(value); return path
    def commit(self): self.git("add", "."); self.git("commit", "-m", "Fixture checkpoint")
    def scan(self): return design_guard.scan(self.flow, self.flow.load())
    def artifact(self, name, data):
        path = self.flow.directory / "artifacts" / name
        atomic_json(path, data); return str(path)
    def decision(self, **extra):
        result = design_guard.check(self.flow, proposal=extra.get("proposal"))
        scan = read_json(Path(result["report"]))
        artifacts = [result["report"]]
        if scan["proposal"]: artifacts.append(scan["proposal"]["path"])
        return {"scan": result["report"], "reason": "Add the approved optional field",
                "interfaces": "JSON Record adds optional name; route unchanged", "storage": "Record JSON adds name",
                "impact": "Old records omit the field", "verification": "Check field and old records"}, artifacts

    def test_internal_helper_and_comments_do_not_require_approval(self):
        self.write("service.go", GO.replace("x + 1", "1 + x") + "\n// route wording only\n")
        self.assertEqual(self.scan()["changes"], [])
        design_guard.enforce(self.flow, self.flow.load())

    def test_multiple_go_init_functions_keep_distinct_contracts_and_review_hints(self):
        source = GO + '\nfunc init() { db.Set("a", "value") }\nfunc init() { db.Set("b", "value") }\n'
        self.write("service.go", source); self.commit(); self.flow.abort("Pin multiple-init baseline")
        self.flow = Workflow(self.root, "initializers")
        self.flow.start("Review initializers", "HEAD", options={"entry": "review", "profile": "light"}, acceptance=["init"])
        self.write("service.go", source.replace('db.Set("b", "value")', 'for _, item := range items { db.Set("b", item) }'))
        scan = self.scan()
        self.assertFalse(scan["errors"])
        self.assertTrue(scan["changes"])
        self.assertEqual(scan["review_requirements"]["partial_failure"], [{"path": "service.go", "symbol": "init#2"}])
        self.assertTrue(all(c["symbol"].startswith("init#2/") for c in scan["changes"]))

    def test_fields_routes_keys_ttl_and_generated_files_detected_without_self_report(self):
        variants = [GO.replace('ID string', 'Name string `json:"name"`; ID string'),
                    GO.replace('"/items"', '"/new-items"'), GO.replace('"v1:"', '"v2:"'),
                    GO.replace('TTL = 60', 'TTL = 120')]
        for source in variants:
            with self.subTest(source=source):
                self.write("service.go", source)
                result = self.scan(); self.assertTrue(result["changes"]); self.assertFalse(result["errors"])
                with self.assertRaisesRegex(HarnessError, "Unapproved design drift"):
                    design_guard.enforce(self.flow, self.flow.load())
        self.write("service.go", GO)
        self.write("kitex_gen/request.go", 'package generated; type Request struct { Name string `json:"name"` }')
        self.assertTrue(any(c["path"].startswith("kitex_gen/") for c in self.scan()["changes"]))

    def test_committed_staged_untracked_and_deleted_changes_are_all_scanned(self):
        self.write("service.go", GO.replace('"v1:"', '"v2:"')); self.git("add", "service.go")
        staged = {c["id"] for c in self.scan()["changes"]}; self.assertTrue(staged)
        self.commit(); self.assertEqual(staged, {c["id"] for c in self.scan()["changes"]})
        self.write("new.proto", 'syntax="proto3"; message Request { string name=1; }')
        self.assertTrue(any(c["path"] == "new.proto" for c in self.scan()["changes"]))
        (self.root / "service.go").unlink()
        self.assertTrue(any(c["after"] is None for c in self.scan()["changes"]))

    def test_sql_idl_and_declared_opaque_contracts_require_a_decision(self):
        self.write("migration.sql", "ALTER TABLE tasks ADD COLUMN revision BIGINT;")
        self.write("config/storage.json", '{"ttl":120}')
        self.write("events.thrift", "struct Event { 1: string id }")
        result = self.scan()
        self.assertEqual({c["path"] for c in result["changes"]}, {"migration.sql", "config/storage.json", "events.thrift"})
        self.assertEqual(result["errors"], [])

    def test_contract_normalization_preserves_strings_and_field_names(self):
        original = 'ALTER TABLE tasks ADD COLUMN status TEXT DEFAULT \'http://host/a--b\';'
        self.assertNotEqual(design_guard._tokens(original), design_guard._tokens(original.replace("status", "statu")))
        self.assertNotEqual(design_guard._tokens(original), design_guard._tokens(original.replace("a--b", "a--c")))
        self.assertEqual(design_guard._tokens(original), design_guard._tokens("-- comment\n" + original + " /* extra */"))
        self.write("broken.sql", "ALTER TABLE items /* unfinished")
        self.assertTrue(self.scan()["errors"])

    def test_rpc_signature_authorization_and_storage_loop_changes_are_detected(self):
        source = GO + '''
func (s *Service) Call(ctx context.Context, req *Request) (*Response, error) { return nil, nil }
func consume(db *Store, allowed bool) { if allowed { db.Save("key") } }
func read(db *Store) { db.Get("key") }
func permit(auth *Auth) bool { return auth.Allowed() }
'''
        self.write("service.go", source); self.commit()
        # A separate real task pins the new baseline, without altering an accepted baseline.
        self.flow.abort("New fixture baseline")
        self.flow = Workflow(self.root, "behavior")
        self.flow.start("Review behavior", "HEAD", options={"entry": "review", "profile": "light"}, acceptance=["behavior"])
        for changed in [source.replace("req *Request", "req *OtherRequest"),
                        source.replace('if allowed { db.Save("key") }', 'for i:=0;i<10;i++ { db.Save("key") }'),
                        source.replace('db.Get("key")', 'for i:=0;i<10;i++ { db.Get("key") }'),
                        source.replace("return auth.Allowed()", "return !auth.Allowed()")]:
            with self.subTest(changed=changed):
                self.write("service.go", changed)
                self.assertTrue(self.scan()["changes"])
                with self.assertRaisesRegex(HarnessError, "Unapproved design drift"):
                    design_guard.enforce(self.flow, self.flow.load())

    def test_parse_failure_and_missing_tool_are_not_success(self):
        self.write("service.go", "package demo\nfunc invalid(")
        self.assertTrue(self.scan()["errors"])
        with self.assertRaisesRegex(HarnessError, "coverage is unknown"):
            design_guard.enforce(self.flow, self.flow.load())
        self.write("service.go", GO.replace('"v1:"', '"v2:"'))
        with patch.object(design_guard, "_parse_go", side_effect=HarnessError("local Go unavailable")):
            self.assertTrue(self.scan()["errors"])

    def test_cli_reports_unknown_coverage_and_does_not_overwrite_evidence(self):
        self.write("notes.py", "# Unsupported language is explicitly reported\n")
        self.assertEqual(self.scan()["coverage"]["not_analyzed"], ["notes.py"])
        self.write("service.go", GO.replace('TTL = 60', 'TTL = 120'))
        output = self.flow.directory / "artifacts" / "scan.json"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = main(["--repo", str(self.root), "--task", "guard", "design-check", "--output", str(output)])
        self.assertEqual(code, 2); before = output.read_bytes()
        with self.assertRaisesRegex(HarnessError, "do not overwrite"):
            design_guard.check(self.flow, str(output))
        self.assertEqual(before, output.read_bytes())

    def test_review_and_push_cannot_pass_on_tests_alone(self):
        self.write("service.go", GO.replace('TTL = 60', 'TTL = 120')); self.commit()
        self.flow.enter("review"); receipt = runner.run(self.flow, "check", "unit")
        report = {"schema_version": 2, "stage": "review", "status": "pass", "summary": "Tests passed",
                  "artifacts": [], "findings": [], "checks": [receipt["id"]],
                  "details": {"engineering": engineering_assessment()}}
        # An actual artifact is still required by the existing report contract.
        artifact = self.write(".harness/runs/guard/artifacts/review.md", "Concrete review evidence")
        report["artifacts"] = [str(artifact)]
        forged = {**report, "_contract_approval": {"ids": ["invented"]}}
        with self.assertRaisesRegex(HarnessError, "runtime-owned"):
            self.flow.complete("review", self.artifact("review-forged.json", forged))
        with self.assertRaisesRegex(HarnessError, "Unapproved design drift"):
            self.flow.complete("review", self.artifact("review.json", report))
        with self.assertRaisesRegex(HarnessError, "Unapproved design drift"):
            gates.gate(self.flow)
        details, artifacts = self.decision()
        report["details"]["design_changes"] = details; report["artifacts"] += artifacts
        with self.assertRaisesRegex(HarnessError, "actual user's decision"):
            self.flow.complete("review", self.artifact("review-no-consent.json", report))
        details["approval"] = {"actor": "user", "note": "Approve this fixture's TTL change only"}
        self.flow.complete("review", self.artifact("review-approved.json", report))
        self.assertEqual(gates.gate(self.flow)["status"], "pass")
        self.write("service.go", GO.replace('TTL = 60', 'TTL = 121'))
        with self.assertRaisesRegex(HarnessError, "Unapproved design drift"):
            design_guard.enforce(self.flow, self.flow.load())

    def test_proposal_can_be_approved_before_product_code_is_written(self):
        self.flow.abort("Use a disposable development fixture")
        self.flow = Workflow(self.root, "prospective")
        self.flow.start("Add optional name field", "HEAD", options={"profile": "standard", "stages": {"design_approval": True}})
        source = GO.replace('ID string', 'Name string `json:"name"`; ID string')
        proposal = self.artifact("proposal.json", {"files": {"service.go": source}})
        details, artifacts = self.decision(proposal=proposal)
        self.assertEqual((self.root / "service.go").read_text(), GO)
        design = self.write(".harness/runs/prospective/artifacts/design.md", "Record JSON adds optional name; routes unchanged; test old records.")
        def finish(stage, body=None, approval=False):
            self.flow.enter(stage)
            report = {"schema_version": 2, "stage": stage, "status": "pass", "summary": "Concrete proposal",
                      "artifacts": [str(design), *artifacts] if approval else [str(design)], "findings": [], "details": body or {}}
            return self.flow.complete(stage, self.artifact(stage+".json", report), request_approval=approval)
        finish("intake", {"acceptance": ["field"], "modules": [{"id": "core", "depends_on": [], "acceptance": ["field"]}],
                          "engineering": engineering_assessment()})
        finish("design", {"designs": {"core": str(design)}}); finish("design_audit")
        finish("test_design", {"scenarios": [{"id": "old", "acceptance": ["field"]}]})
        finish("design_approval", {"design_changes": details}, True)
        self.assertEqual(design_guard.approved_ids(self.flow, self.flow.load()), set())
        self.flow.approve("design_approval", "user", "Approve the optional name field in this exact proposal")
        self.write("service.go", source)
        design_guard.enforce(self.flow, self.flow.load())
        self.write("service.go", source.replace('ID string', 'Extra int `json:"extra"`; ID string'))
        with self.assertRaisesRegex(HarnessError, "Unapproved design drift"):
            design_guard.enforce(self.flow, self.flow.load())

    def test_proposal_tamper_symlink_and_scope_escape_are_blocked(self):
        proposal = self.artifact("proposal.json", {"files": {"service.go": GO.replace('TTL = 60', 'TTL = 120')}})
        details, artifacts = self.decision(proposal=proposal)
        atomic_json(Path(proposal), {"files": {"service.go": GO.replace('TTL = 60', 'TTL = 121')}})
        with self.assertRaisesRegex(HarnessError, "changed"):
            design_guard.decision(self.flow, self.flow.load(), {"artifacts": artifacts, "details": {"design_changes": details}})
        atomic_json(Path(proposal), {"files": {"../outside.go": GO}})
        with self.assertRaisesRegex(HarnessError, "repository-relative"):
            design_guard.scan(self.flow, self.flow.load(), proposal)
        self.write("outside.txt", GO)
        (self.root / "service.go").unlink(); (self.root / "service.go").symlink_to(self.root / "outside.txt")
        self.assertTrue(self.scan()["errors"])


if __name__ == "__main__": unittest.main()
