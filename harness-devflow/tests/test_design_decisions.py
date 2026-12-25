"""Design approvals on the compact route and the contracts they actually bind."""
import unittest

import test_codex_flow as codex
import test_design_guard as guard
from harness import design_guard
from harness.model import HarnessError
from harness.storage import atomic_json, read_json


class DecisionTests(unittest.TestCase):
    def fixture(self, cls):
        case = cls()
        self.addCleanup(case.doCleanups)
        case.setUp()
        return case

    def approve(self, t, version, files):
        if version == 1:
            t.flow.configure_flow({"stages": {"design_approval": True}}, "Approve message format")
        else:
            t.flow.reopen("intake", "Supersede the previous version of the listed contracts")
        proposal = t.flow.directory / "artifacts" / f"proposal-{version}.json"
        atomic_json(proposal, {"files": files})
        scan = design_guard.check(t.flow, proposal=str(proposal))
        self.assertFalse(scan["errors"])
        t.details["design_changes"] = {
            "scan": scan["report"], "reason": "Revise message types", "interfaces": str(files),
            "storage": "Unchanged", "impact": "Client value format", "verification": "Roundtrip values"}
        body = t.body(f"packet-{version}", details=t.details,
                      artifacts=[str(t.artifact), scan["report"], str(proposal)])
        t.cli("submit", "--result", str(body))
        self.assertEqual(t.cli("next")["action"]["kind"], "approval")
        t.cli("approve", "design_approval", "--actor", "user", "--note",
              f"Approve only the listed message definitions in proposal-{version}.json")
        self.assertEqual(t.cli("next")["stage"], "implement")
        return proposal

    def test_compact_approval_binds_exact_proposal(self):
        t = self.fixture(codex.CodexFlowTests)
        code = 'syntax = "proto3"; message Value { int32 value = 1; }\n'
        proposal = self.approve(t, 1, {"value.proto": code})
        t.write("value.proto", code)
        design_guard.enforce(t.flow, t.flow.load())
        t.write("value.proto", code.replace("int32", "int64"))
        with self.assertRaisesRegex(HarnessError, "Unapproved"):
            design_guard.enforce(t.flow, t.flow.load())
        t.write("value.proto", code)
        proposal.write_text("{}")
        with self.assertRaisesRegex(HarnessError, "Unapproved"):
            design_guard.enforce(t.flow, t.flow.load())

    def test_detected_contract_needs_details_before_requesting_approval(self):
        t = self.fixture(codex.CodexFlowTests)
        t.flow.configure_flow({"stages": {"design_approval": True}}, "Approve new contract")
        t.write("event.proto", "message Event { int32 id = 1; }")
        t.intake()
        self.assertIn("Unapproved design drift", t.cli("next", expected=2)["error"])
        self.assertNotEqual(t.flow.load()["stages"]["design_approval"]["status"], "waiting_human")

    def test_clean_checkout_cannot_request_approval_for_unbound_proposal(self):
        t = self.fixture(codex.CodexFlowTests)
        t.flow.configure_flow({"stages": {"design_approval": True}}, "Approve proposed contract")
        proposal = t.flow.directory / "artifacts" / "proposal.json"
        atomic_json(proposal, {"files": {"event.proto": "message Event {}"}})
        scan = design_guard.check(t.flow, proposal=str(proposal))
        self.assertEqual(len(scan["changes"]), 1)
        for artifact in (scan["report"], str(proposal)):
            with self.subTest(artifact=artifact), self.assertRaisesRegex(HarnessError, "details.design_changes"):
                design_guard.decision(t.flow, t.flow.load(), {"stage": "design_approval", "artifacts": [artifact]})
        body = t.body("unbound", details=t.details, artifacts=[str(t.artifact), scan["report"], str(proposal)])
        t.cli("submit", "--result", str(body))
        self.assertIn("details.design_changes", t.cli("next", expected=2)["error"])
        self.assertNotEqual(t.flow.load()["stages"]["design_approval"]["status"], "waiting_human")

    def test_clean_scan_and_ordinary_evidence_need_no_design_changes(self):
        t = self.fixture(codex.CodexFlowTests)
        t.flow.configure_flow({"stages": {"design_approval": True}}, "Review the proposed approach")
        scan = design_guard.check(t.flow)
        self.assertEqual(scan["changes"], [])
        body = t.body("clean", details=t.details, artifacts=[str(t.artifact), scan["report"]])
        t.cli("submit", "--result", str(body))
        self.assertEqual(t.cli("next")["action"]["kind"], "approval")

    def test_review_only_cannot_approve_a_prospective_scan(self):
        t = self.fixture(guard.DesignGuardTests)
        proposal = t.artifact("proposal.json", {"files": {"value.proto": "message Value {}"}})
        details, artifacts = t.decision(proposal=proposal)
        with self.assertRaisesRegex(HarnessError, "actual checkout"):
            design_guard.decision(t.flow, t.flow.load(),
                                  {"details": {"design_changes": details}, "artifacts": artifacts})

    def test_replacement_cannot_reinstate_old_decision_or_drop_other_contract(self):
        t = self.fixture(codex.CodexFlowTests)
        old = "message Event { int32 id = 1; }"
        new = old.replace("int32", "int64")
        other = "message Item { int32 count = 1; }"
        self.approve(t, 1, {"event.proto": old, "item.proto": other})
        self.approve(t, 2, {"event.proto": new})
        t.write("event.proto", old)
        t.write("item.proto", other)
        self.assertEqual(len(design_guard.check(t.flow)["unapproved"]), 1)
        t.write("event.proto", new)
        design_guard.enforce(t.flow, t.flow.load())
        # Reverting an addition to the empty baseline has no change ID of its own.
        revoked = self.approve(t, 3, {"./event.proto": None})
        with self.assertRaisesRegex(HarnessError, "Unapproved"):
            design_guard.enforce(t.flow, t.flow.load())
        t.flow.reopen("intake", "Revisit the pending work")
        revoked.write_text("{}")
        with self.assertRaisesRegex(HarnessError, "Unapproved"):
            design_guard.enforce(t.flow, t.flow.load())

    def test_proposal_paths_match_git_and_reject_conflicting_aliases(self):
        t = self.fixture(codex.CodexFlowTests)
        proposal = t.flow.directory / "artifacts" / "proposal.json"
        code = "message Event {}"
        atomic_json(proposal, {"files": {"./api//event.proto": code}})
        result = design_guard.scan(t.flow, t.flow.load(), proposal)
        self.assertEqual(list(result["inputs"]), ["api/event.proto"])
        t.write("api/event.proto", code)
        self.assertEqual(result["changes"], design_guard.scan(t.flow, t.flow.load())["changes"])
        atomic_json(proposal, {"files": {"api/event.proto": None, "api/./event.proto": code}})
        with self.assertRaisesRegex(HarnessError, "Duplicate proposal path"):
            design_guard.scan(t.flow, t.flow.load(), proposal)

    def test_declared_policy_preserves_url_and_yaml_indentation(self):
        t = self.fixture(guard.DesignGuardTests)
        t.flow.abort("Prepare policy")
        key = "worker/policy.yaml"
        original = "router:\n  endpoint: https://alpha.example.test/v1\n  enabled: true\n"
        file = t.write(key, original)
        path = t.root / ".harness/project.json"
        config = read_json(path)
        config["contract_paths"] = {"flow": [key]}
        atomic_json(path, config)
        t.commit()
        t.flow = guard.Workflow(t.root, "policy")
        t.flow.start("Review policy", "HEAD", options={"entry": "review", "profile": "light"},
                     acceptance=["Routing"])
        for value in (original.replace("alpha", "beta"), original.replace("  enabled", "enabled")):
            with self.subTest(value=value):
                file.write_text(value)
                with self.assertRaisesRegex(HarnessError, "Unapproved"):
                    design_guard.enforce(t.flow, t.flow.load())

    def test_known_local_receivers_do_not_hide_router_or_storage_calls(self):
        t = self.fixture(guard.DesignGuardTests)
        local = """package example
import (h "net/http"; "math/big"; "sync")
func local(headers h.Header, m *sync.Map, x *big.Int) {
    headers.Get("X-Tag")
    m.Delete("tmp")
    new(big.Int).Set(x)
}
"""
        file = t.write("local.go", local)
        self.assertEqual(t.scan()["changes"], [])
        file.write_text(local + """
func routes(r *Router, redis *Cache) {
    r.GET("/items", handle)
    redis.Set("key", value)
}
""")
        kinds = {change["kind"] for change in t.scan()["changes"]}
        self.assertTrue({"route", "storage"} <= kinds)
        with self.assertRaisesRegex(HarnessError, "Unapproved"):
            design_guard.enforce(t.flow, t.flow.load())
        file.write_text(local.replace('"net/http"', '"example.org/http"'))
        self.assertIn("route", {change["kind"] for change in t.scan()["changes"]})
