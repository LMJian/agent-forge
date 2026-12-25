"""Codex's short route, technical-risk gate and acceptance ledger through real CLI/Git/checks."""
import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import time
from unittest.mock import patch

from harness import guidance, quality, review_scope, runner, worktrees
from harness import git as vcs
from harness.engine import Workflow
from harness.model import HarnessError, default_config, resolve_workflow
from harness.quality import progress, record_body
from harness.reuse import reuse
from harness.storage import atomic_json, read_json
from harness.verification import verify
import test_host_execution as support
from test_workflow import RepoCase, engineering_assessment


class CodexFlowTests(RepoCase):
    cli = support.PortableExecutionTests.cli

    def setUp(self):
        super().setUp()
        self.flow.abort("Use the new Codex route")
        config = read_json(self.root / ".harness/project.json")
        config["workflow"] = {"profile": "codex", "isolation": "checkout"}
        config["adapters"] = {}
        config["stage_checks"] = {"review": ["unit"], "integration": ["unit"]}
        config["checks"]["unit"]["reuse"] = {
            "context_files": [], "max_age_seconds": 7200, "across_stages": True,
            "assumptions": "Offline deterministic Python behavior; no stage, Git or external state inputs"}
        config["checks"]["unit"]["proof"] = "runtime"
        atomic_json(self.root / ".harness/project.json", config)
        self.commit("Configure Codex local route")
        self.flow = Workflow(self.root, "codex")
        self.cli("start", "--goal", "Implement and verify the public value behavior")
        self.artifact = self.write(".harness/runs/codex/artifacts/decision.md", "Observable value=2; retain old value=1.\n")
        self.details = {"acceptance": ["AC-1"], "modules": [{"id": "core", "acceptance": ["AC-1"]}],
                        "approach": "Add a pure public value function", "verification": "Exercise the public behavior",
                        "journey": {"entry": "Call the public value API", "terminal_outcome": "Caller receives 2",
                                    "steps": [{"id": "value", "outcome": "Public value is 2", "proof": "runtime", "acceptance": ["AC-1"]}]},
                        "feasibility": {"assessment": "Known local Python runtime, no novel algorithm or device dependency", "risks": []},
                        "tasks": {"core": [{"id": "build", "summary": "Implement public behavior", "acceptance": ["AC-1"],
                                            "verification": "Call value and assert 2"}]},
                        "scenarios": [{"id": "value", "acceptance": ["AC-1"], "executor": "command", "check": "unit",
                                       "level": "product", "proof": "runtime", "steps": ["value"],
                                       "oracle": "API requirement specifies 2, independently of its implementation", "environment": "Local Python process",
                                       "procedure": "Invoke public value function", "expected": "Returns 2, retains base value=1"}]}

    def body(self, name, **extra):
        path = self.root / f".harness/runs/codex/artifacts/{name}.json"
        body = {"status": "pass", "summary": name, "artifacts": [str(self.artifact)], "findings": [], **extra}
        body.setdefault("details", {}).setdefault("engineering", engineering_assessment())
        atomic_json(path, body)
        return path

    def intake(self):
        return self.cli("submit", "--result", str(self.body("intake", details=self.details)))

    def implement(self):
        self.intake()
        packet = self.cli("next")
        self.assertEqual(packet["stage"], "implement")
        self.assertEqual(packet["action"]["kind"], "prepare_module")
        _, receipt = self.implement_module()
        self.verify_module("core", receipt)
        self.cli("submit", "--result", str(self.body("implement")))
        self.cli("next")
        return receipt

    def manual(self):
        case = copy.deepcopy(self.details["scenarios"][0])
        case.update(id="appearance", executor="human", reason="Subjective visual judgment after automated behavior checks", batch="final-look")
        case.pop("check")
        self.details["scenarios"].append(case)

    def result(self, status="passed", **extra):
        return {"case": "appearance", "status": status, "summary": "Actual observed outcome",
                "artifacts": [str(self.artifact)], **extra}

    def controlled_module(self, *, reusable=False, wait_for_release=False):
        control = self.write(".harness/runs/codex/control", "pass")
        config = read_json(self.root / ".harness/project.json")
        check = config["checks"]["unit"]
        check["argv"] = [sys.executable, "-c", "from pathlib import Path; assert Path('.harness/runs/codex/control').read_text() == 'pass'"]
        if wait_for_release:
            check["argv"][-1] = "from pathlib import Path\nimport time\nwhile Path('.harness/runs/codex/hold').exists():\n time.sleep(0.01)\nassert Path('.harness/runs/codex/control').read_text() == 'pass'\n"
        if reusable:
            check["reuse"]["context_files"] = [".harness/runs/codex/control"]
        else:
            check.pop("reuse")
        atomic_json(self.root / ".harness/project.json", config)
        self.flow.sync_config("Configure an observed pass/failure control for module verification")
        self.intake()
        self.cli("next")
        _, receipt = self.implement_module()
        return control, receipt

    def test_replacing_runtime_preview_with_build_reopens_intake(self):
        self.configure_preview()
        self.details["scenarios"][0].update(check="preview", environment="Pushed preview")
        self.flow.configure_flow({"target": "pushed", "integration_position": "after_push"}, "Preview required")
        self.intake()
        cfg = read_json(self.root / ".harness/project.json")
        cfg["checks"]["preview"] = {"proof": "build", "argv": [sys.executable, "-c", "pass"]}
        atomic_json(self.root / ".harness/project.json", cfg)
        result = self.flow.sync_config("Preview was replaced by a build")
        self.assertEqual(result["current_stage"], "intake")
        with self.assertRaisesRegex(HarnessError, "check boundary"):
            quality.validate_intake(self.flow, self.flow.load(), self.details, [str(self.artifact)])

    def test_packet_names_actual_regressions_without_claiming_results(self):
        packet = self.cli("next")
        self.assertEqual(packet["engineering"]["eligible_regressions"], ["unit"])
        self.assertEqual(packet["engineering"]["measured_areas"], {})
        self.assertFalse(packet["professional_method"]["required"])
        self.assertEqual(packet["result_template"]["details"]["engineering"]["minimal_change"]["checks"], [])
        self.assertFalse(self.flow.load()["runs"])

    def test_intake_packet_exposes_a_submit_ready_result_shape(self):
        template = self.cli("next")["result_template"]
        self.assertEqual(template["findings"], [])
        self.assertNotIn("stage", template)
        self.assertNotIn("schema_version", template)
        template.update(status="pass", summary="Prove the expected value", artifacts=[str(self.artifact)])
        self.details["engineering"] = engineering_assessment()
        template["details"] = self.details
        body = self.flow.directory / "artifacts/ready.json"
        atomic_json(body, template)
        self.assertEqual(self.cli("submit", "--result", str(body))["current_stage"], "plan")

    def test_short_packet_requires_real_decisions_and_reuses_accepted_task_ids(self):
        packet = self.cli("next")
        self.assertEqual(packet["references"], [])
        template = packet["result_template"]
        details = template["details"]
        case = details["scenarios"][0]
        self.assertEqual((case["check"], case["proof"], case["executor"]), ("unit", "runtime", "command"))
        self.assertFalse(details["journey"]["steps"][0]["proof"])
        self.assertFalse(case["oracle"])
        self.assertIsNone(details["feasibility"]["risks"])
        self.assertEqual((details["approach"], details["verification"]), ("", ""))
        self.assertTrue(all(not item["reason"] and not item["checks"] for item in details["engineering"].values()))
        target = self.flow.directory / "artifacts/short.json"
        atomic_json(target, template)
        self.assertEqual(self.cli("submit", "--result", str(target), "--next", expected=2)["status"], "blocked")
        self.assertEqual(self.flow.load()["stages"]["intake"]["status"], "running")

        # Author only the actual decisions. Linked criterion, module, task and step IDs come from next.
        template.update(summary="Verify the exported value", artifacts=[str(self.artifact)])
        details.update(engineering=engineering_assessment(), feasibility=self.details["feasibility"],
                       approach=self.details["approach"], verification=self.details["verification"])
        details["tasks"]["core"][0].update(summary="Implement value", verification="Assert that value returns 2")
        details["journey"].update(entry="Call value()", terminal_outcome="Caller receives 2")
        details["journey"]["steps"][0].update(proof="runtime", outcome="Return 2 to caller")
        case.update(environment="Local Python", procedure="Call exported value", expected="2",
                    oracle="Value from the independent contract")
        atomic_json(target, template)
        with patch.object(guidance, "work_packet", wraps=guidance.work_packet) as build, \
                patch.object(Workflow, "enter", autospec=True, side_effect=Workflow.enter) as enter:
            packet = self.cli("submit", "--result", str(target), "--next")
            self.assertEqual(build.call_count, 1)
            self.assertEqual([call.args[1] for call in enter.call_args_list], ["plan", "implement"])
        self.assertEqual(packet["action"]["kind"], "prepare_module")
        self.assertEqual(packet["tasks"], details["tasks"]["core"])
        self.assertEqual([ref["stage"] for ref in packet["inputs"]], ["intake"])
        self.assertEqual([ref["stage"] for ref in self.cli("context", "--all")["inputs"]], ["intake", "plan"])
        self.assertNotIn("check_commands", packet)

    def test_template_does_not_guess_product_checks_or_runtime_requirements(self):
        state = self.flow.load()
        config = state["config"]
        for proof in ("build", "artifact", "runtime"):
            config["checks"]["unit"]["proof"] = proof
            details = guidance.intake_template(state)["details"]
            self.assertFalse(details["journey"]["steps"][0]["proof"])
            case = details["scenarios"][0]
            self.assertEqual(case.get("check"), None if proof == "build" else "unit")
        config["checks"]["other"] = {"proof": "artifact"}
        config["stage_checks"]["review"].append("other")
        self.assertNotIn("check", guidance.intake_template(state)["details"]["scenarios"][0])
        config["stage_checks"].update(review=["unit"], integration=["other"])
        state["workflow"].update(integration_position="after_push", target="pushed")
        self.assertNotIn("check", guidance.intake_template(state)["details"]["scenarios"][0])

    def test_submit_next_stops_for_design_consent_and_surfaces_the_actual_contract(self):
        self.flow.configure_flow({"stages": {"design_approval": True}}, "Approval required")
        packet = self.cli("submit", "--result", str(self.body("intake", details=self.details)), "--next")
        self.assertEqual((packet["status"], packet["action"]["kind"]), ("waiting_human", "approval"))
        self.assertEqual([Path(ref).name for ref in packet["references"]], ["design-changes.md"])
        self.assertTrue(all(Path(ref).is_file() for ref in packet["references"]))
        self.assertFalse(self.flow.load()["modules"])

    def test_failed_followup_after_submit_next_is_not_a_failed_submission(self):
        with patch.object(guidance, "advance", side_effect=HarnessError("Follow-up unavailable")):
            error = self.cli("submit", "--result", str(self.body("intake", details=self.details)), "--next", expected=2)
        self.assertIn("Submission recorded", error["error"])
        self.assertEqual(self.flow.load()["stages"]["intake"]["status"], "done")
        self.assertEqual(self.cli("next")["stage"], "implement")

    def test_summary_hashes_completed_check_inputs_once_and_discards_them(self):
        control, receipt = self.controlled_module(reusable=True)
        self.verify_module("core", receipt)
        self.cli("submit", "--result", str(self.body("implement")))
        for stage in ("review", "integration"):
            self.cli("verify")
            self.cli("submit", "--result", str(self.body(stage)))
        with patch.object(vcs, "content_fingerprint", wraps=vcs.content_fingerprint) as inputs, \
                patch.object(vcs, "fingerprint", wraps=vcs.fingerprint) as code:
            result = self.flow.status()
            self.assertEqual((result["status"], result["test_progress"]["passed"]), ("complete", 1))
            self.assertEqual((inputs.call_count, code.call_count), (1, 1))
            control.write_text("changed ignored context")
            self.assertEqual(self.flow.status()["status"], "stale")
            self.assertEqual((inputs.call_count, code.call_count), (2, 2))

    def test_pending_cases_need_no_repository_scan_until_evidence_exists(self):
        self.intake()
        with patch.object(vcs, "fingerprint", wraps=vcs.fingerprint) as code:
            self.assertEqual(self.cli("test-progress")["pending"], 1)
            code.assert_not_called()

    def test_read_only_packets_share_one_worktree_snapshot_per_request(self):
        self.implement()
        for stage in ("review", "integration"):
            self.cli("verify")
            self.cli("submit", "--result", str(self.body(stage)))
        for cmd in ("status", "next"):
            with patch.object(vcs, "fingerprint", wraps=vcs.fingerprint) as observe:
                self.assertEqual(self.cli(cmd)["status"], "complete")
                self.assertEqual(observe.call_count, 1)
        self.write("feature_core.py", "def value(): return 42\n")
        self.assertEqual(self.cli("status")["status"], "stale")

    def test_default_is_short_codex_route_and_autonomous(self):
        cfg = default_config()
        flow = resolve_workflow(cfg)
        self.assertEqual(flow["profile"], "codex")
        self.assertEqual(flow["assistance"], "autonomous")
        self.assertEqual(flow["isolation"], "checkout")
        self.assertEqual([s for s in flow["order"] if flow["enabled"][s]], ["intake", "plan", "implement", "review"])

    def test_autonomous_packet_uses_batch_verification_without_task_checkpoints(self):
        self.intake()
        self.cli("next")
        worktrees.prepare(self.flow, "core")
        packet = self.cli("next")
        self.assertNotIn("checkpoint", packet["action"]["instruction"])
        self.assertEqual(packet["verification_command"][-3:], ["verify", "--module", "core"])
        self.assertEqual(packet["diagnostics"]["next_command"], packet["verification_command"])

    def configure_preview(self):
        import json
        cfg = read_json(self.root / ".harness/project.json")
        cfg["checks"]["preview"] = {
            "argv": [sys.executable, "-c", "from pathlib import Path; assert Path('.harness/runs/ready').exists()"],
            "proof": "runtime"}
        cfg["stage_checks"]["integration"] = ["preview"]
        response = json.dumps({"schema_version": 1, "status": "pass", "summary": "Local push simulation"})
        cfg["adapters"] = {"push": {"effect": "external", "argv": [sys.executable, "-c", f"print({response!r})"]}}
        atomic_json(self.root / ".harness/project.json", cfg)
        self.commit("Configure separate checks")
        self.flow.sync_config("Separate preview from local checks")

    def test_failed_integration_cannot_be_skipped(self):
        self.configure_preview()
        self.implement()
        self.cli("verify")
        self.cli("submit", "--result", str(self.body("review")))
        self.assertEqual(self.cli("verify", expected=1)["status"], "failed")
        with self.assertRaisesRegex(HarnessError, "failed"):
            self.flow.skip("integration", "Integration failed, environment unavailable")
        with self.assertRaisesRegex(HarnessError, "reopen intake"):
            self.flow.configure_flow({"stages": {"integration": False}}, "Service unavailable")
        self.flow.reopen("integration", "Investigate the failure")
        with self.assertRaisesRegex(HarnessError, "failed"):
            self.flow.skip("integration", "Integration service still unavailable")
        self.write(".harness/runs/ready", "preview restored")
        self.assertEqual(self.cli("verify")["status"], "passed")
        self.assertEqual(self.cli("submit", "--result", str(self.body("integration")))["status"], "complete")

    def test_preview_is_required_after_push_and_after_reopen(self):
        self.configure_preview()
        self.details["scenarios"].append({**self.details["scenarios"][0], "id": "preview",
                                           "check": "preview", "environment": "Pushed preview"})
        with self.assertRaisesRegex(HarnessError, "review"):
            quality.validate_intake(self.flow, self.flow.load(), self.details, [str(self.artifact)])
        self.flow.configure_flow({"target": "pushed", "integration_position": "after_push"}, "Preview depends on push")
        self.implement()
        progress = self.cli("test-progress")
        self.assertEqual(progress["pending"], 2)
        self.assertEqual({case["id"]: case["required_by"] for case in progress["cases"]},
                         {"value": "review", "preview": "integration"})
        with self.assertRaisesRegex(HarnessError, "Acceptance incomplete"):
            quality.closure(self.flow, self.flow.load(), stage="review")
        self.cli("verify")
        self.assertEqual(self.cli("submit", "--result", str(self.body("review")))["current_stage"], "push")
        with self.assertRaisesRegex(HarnessError, "intake"):
            self.flow.configure_flow({"stages": {"integration": False}}, "Remove preview")
        self.cli("next")
        receipt = runner.run(self.flow, "adapter", "push", authorization="Local test push simulation")
        self.assertEqual(receipt["status"], "passed")
        result = self.cli("submit", "--result", str(self.body("push", adapter_run=receipt["id"])))
        self.assertEqual((result["current_stage"], result["test_progress"]["pending"]), ("integration", 1))
        with self.assertRaisesRegex(HarnessError, "preview"):
            self.flow.skip("integration", "Unavailable")
        self.assertEqual(self.cli("verify", expected=1)["status"], "failed")
        self.assertEqual(self.cli("status")["test_progress"]["failed"], 1)
        self.write(".harness/runs/ready", "environment ready")
        self.cli("verify")
        first = self.flow.load()["runs"][-1]["id"]
        self.assertEqual(self.cli("submit", "--result", str(self.body("integration")))["status"], "complete")
        again = self.flow.reopen("integration", "Refresh preview on same pinned SHA")
        self.assertEqual(again["stages"]["push"], "done")
        self.assertEqual(again["test_progress"]["remaining"], 1)
        with self.assertRaisesRegex(HarnessError, "integration"):
            quality.record_body(self.flow, {"case": "preview", "status": "passed", "summary": "Old preview run",
                                            "check": first, "artifacts": [str(self.artifact)]})
        self.cli("verify")
        self.assertEqual(self.cli("submit", "--result", str(self.body("integration2")))["status"], "complete")

    def test_preview_only_contract_needs_fresh_commands_and_reopens_on_config_change(self):
        self.configure_preview()
        self.details["scenarios"][0].update(check="preview", environment="Pushed preview")
        self.flow.configure_flow({"target": "pushed", "integration_position": "after_push"}, "Preview needs a push")
        state = self.flow.load()
        state["config"]["checks"]["preview"]["reuse"] = state["config"]["checks"]["unit"]["reuse"]
        with self.assertRaisesRegex(HarnessError, "without reuse"):
            quality.validate_intake(self.flow, state, self.details, [str(self.artifact)])
        self.intake()
        self.assertEqual(quality.closure(self.flow, self.flow.load(), stage="review"), [])
        with self.assertRaisesRegex(HarnessError, "Acceptance incomplete"):
            quality.closure(self.flow, self.flow.load(), stage="integration")
        cfg = read_json(self.root / ".harness/project.json")
        cfg["stage_checks"]["integration"] = []
        atomic_json(self.root / ".harness/project.json", cfg)
        result = self.flow.sync_config("Project changed how the preview is deployed")
        self.assertEqual((result["current_stage"], result["stages"]["intake"]), ("intake", "pending"))

    def test_integration_retry_restores_command_case_after_review(self):
        self.cli("configure-flow", "--enable", "integration", "--reason", "Exercise a post-review check retry")
        self.implement()
        self.cli("verify")
        self.cli("submit", "--result", str(self.body("review")))
        self.cli("next")
        with patch("harness.runner.executors.execute", return_value={
            "exit_code": 1, "timed_out": False, "outcome": "completed",
        }):
            failed = verify(self.flow, fresh=True)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(self.flow.status()["test_progress"]["failed"], 1)
        packet = self.cli("next")
        self.assertEqual(packet["action"]["command"][-2:], ["verify", "--fresh"])
        retried = verify(self.flow)
        self.assertEqual((retried["executed"], retried["reused"], retried["status"]), (1, 0, "passed"))
        self.assertEqual(self.flow.status()["test_progress"]["passed"], 1)
        self.assertEqual(self.cli("submit", "--result", str(self.body("integration")))["status"], "complete")

    def test_command_cases_are_recorded_atomically_without_per_case_repository_scans(self):
        original = self.details["scenarios"][0]
        self.details["scenarios"] = [{**original, "id": "case-" + str(i)} for i in range(8)]
        receipt = self.implement()
        bodies = [{"case": case["id"], "status": "passed", "check": receipt["id"],
                   "summary": "Observed the configured public behavior", "artifacts": [str(self.artifact)]}
                  for case in self.details["scenarios"]]
        with patch.object(self.flow, "save", wraps=self.flow.save) as saved, \
                patch.object(quality, "valid_check", wraps=quality.valid_check) as checked, \
                patch.object(vcs, "fingerprint", wraps=vcs.fingerprint) as scanned:
            result = quality.record_bodies(self.flow, bodies)
        self.assertEqual(result["passed"], 8)
        self.assertEqual(saved.call_count, 1)
        self.assertEqual(checked.call_count, 2)  # Once to record, once to report progress.
        self.assertEqual(scanned.call_count, 2)
        with patch.object(vcs, "fingerprint", wraps=vcs.fingerprint) as scanned:
            self.assertEqual(progress(self.flow, self.flow.load())["passed"], 8)
        self.assertEqual(scanned.call_count, 1)
        with patch.object(quality, "record_bodies", wraps=quality.record_bodies) as recorded:
            self.assertEqual(self.cli("verify")["status"], "passed")
        self.assertEqual(recorded.call_count, 1)
        self.assertEqual(len(recorded.call_args.args[1]), 8)
        state = self.flow.load()
        for case in state["case_results"][-8:]:
            self.assertEqual(case["evidence"], state["runs"][-1]["evidence"])
        with patch.object(quality, "verify_snapshots", wraps=quality.verify_snapshots) as verified:
            self.assertEqual(progress(self.flow, state)["passed"], 8)
        self.assertEqual(verified.call_count, 1)
        Path(receipt["stderr"]).write_text("changed evidence after the previous query")
        self.assertEqual(progress(self.flow, self.flow.load())["stale"], 8)

    def test_invalid_case_batch_does_not_record_a_successful_prefix(self):
        receipt = self.implement()
        good = {"case": "value", "status": "passed", "check": receipt["id"],
                "summary": "Observed value=2", "artifacts": [str(self.artifact)]}
        with self.assertRaisesRegex(HarnessError, "Unknown case"):
            quality.record_bodies(self.flow, [good, {**good, "case": "unknown"}])
        self.assertFalse(self.flow.load().get("case_results"))

    def test_public_cli_finishes_with_one_execution_across_three_stages(self):
        with patch.object(review_scope, "inventory", wraps=review_scope.inventory) as scan:
            first = self.implement()
            self.assertEqual(scan.call_count, 1)
        review = self.cli("verify")
        self.assertEqual((review["executed"], review["reused"]), (0, 1))
        self.assertEqual(review["checks"][0]["reused_from"], first["id"])
        self.assertEqual(self.cli("test-progress")["passed"], 1)
        self.cli("submit", "--result", str(self.body("review")))
        integration = self.cli("verify")
        self.assertEqual((integration["executed"], integration["reused"]), (0, 1))
        result = self.cli("submit", "--result", str(self.body("integration")))
        self.assertEqual(result["status"], "complete")
        runs = self.flow.load()["runs"]
        self.assertEqual(sum(not r.get("reused_from") for r in runs), 1)
        self.assertEqual(self.cli("next")["action"]["kind"], "finished")
        self.write("feature_core.py", "def value():\n    return 3\n")
        # Finished state is not enough after the verified code changes.
        self.assertEqual(self.cli("next")["action"]["kind"], "repair_evidence")

    def test_critical_unproven_algorithm_cannot_reach_implementation(self):
        self.details["feasibility"]["risks"] = [{"id": "alignment", "critical": True,
              "assumption": "Real captured frames align reliably", "status": "unproven"}]
        result = self.cli("submit", "--result", str(self.body("risk", details=self.details)), expected=2)
        self.assertIn("Critical feasibility", str(result))
        self.assertFalse(self.flow.load()["modules"])

    def test_critical_probe_requires_execution_and_observed_artifact(self):
        self.cli("next")
        probe = self.cli("run-check", "unit")
        self.details["feasibility"]["risks"] = [{"id": "runtime", "critical": True,
            "assumption": "Baseline public entry works in selected runtime", "status": "proven",
            "experiment": "Execute baseline public value test", "expected": "value=1", "observed": "Test passed",
            "evidence": [str(self.artifact)], "checks": [probe["id"]]}]
        self.intake()
        self.assertEqual(self.cli("next")["stage"], "implement")

    def test_fake_probe_receipt_rejected(self):
        self.details["feasibility"]["risks"] = [{"id": "runtime", "critical": True, "assumption": "Supported",
            "status": "proven", "experiment": "Probe", "expected": "Pass", "observed": "Claim",
            "evidence": [str(self.artifact)], "checks": ["not-executed"]}]
        result = self.cli("submit", "--result", str(self.body("fake", details=self.details)), expected=2)
        self.assertIn("actual successful", str(result))

    def test_unit_only_coverage_is_not_product_acceptance(self):
        self.details["scenarios"][0]["level"] = "component"
        result = self.cli("submit", "--result", str(self.body("unit-only", details=self.details)), expected=2)
        self.assertIn("product-level", str(result))

    def test_missing_terminal_side_effect_scenario_blocks_intake(self):
        self.details["journey"]["terminal_outcome"] = "Image is saved in Photos"
        self.details["journey"]["steps"].append({"id": "save", "outcome": "Read back saved image", "proof": "runtime", "acceptance": ["AC-1"]})
        result = self.cli("submit", "--result", str(self.body("missing-save", details=self.details)), expected=2)
        self.assertIn("untested steps", str(result))
        self.assertFalse(self.flow.load()["modules"])

    def test_artifact_replay_cannot_prove_native_runtime_even_if_named_product(self):
        config = read_json(self.root / ".harness/project.json")
        config["checks"]["unit"]["proof"] = "artifact"
        atomic_json(self.root / ".harness/project.json", config)
        self.flow.sync_config("Fixture replay only examines saved files")
        self.details["scenarios"][0]["proof"] = "artifact"
        result = self.cli("submit", "--result", str(self.body("wrong-boundary", details=self.details)), expected=2)
        self.assertIn("cannot prove a runtime", str(result))

    def test_build_check_cannot_masquerade_as_runtime(self):
        config = read_json(self.root / ".harness/project.json")
        config["checks"]["unit"]["proof"] = "build"
        atomic_json(self.root / ".harness/project.json", config)
        self.flow.sync_config("Fixture has build evidence only")
        result = self.cli("submit", "--result", str(self.body("build-only", details=self.details)), expected=2)
        self.assertIn("check boundary", str(result))

    def test_current_module_reuses_unchanged_inputs_and_fresh_forces_execution(self):
        self.intake()
        self.cli("next")
        _, first = self.implement_module()
        before = len(self.flow.load()["runs"])
        planned = self.cli("verify-plan", "--module", "core")
        self.assertEqual(len(self.flow.load()["runs"]), before)
        self.assertEqual(planned["checks"][0]["reuse_from"], first["id"])
        self.assertEqual(planned["estimated_seconds"], 0)
        result = self.cli("verify", "--module", "core")
        self.assertEqual((result["executed"], result["reused"]), (0, 1))
        result = self.cli("verify", "--module", "core", "--fresh")
        self.assertEqual((result["executed"], result["reused"]), (1, 0))

    def test_critical_failure_runs_before_broad_regression_and_stops_batch(self):
        config = read_json(self.root / ".harness/project.json")
        config["checks"]["entry-smoke"] = {"argv": [sys.executable, "-c", "raise SystemExit(1)"], "tier": "critical", "proof": "runtime"}
        config["stage_checks"]["review"].append("entry-smoke")
        atomic_json(self.root / ".harness/project.json", config)
        self.flow.sync_config("Run the real entry gate first in the fixture")
        self.intake()
        self.cli("next")
        self.cli("prepare-module", "core")
        planned = self.cli("verify-plan", "--module", "core")
        self.assertEqual([c["name"] for c in planned["checks"]], ["entry-smoke", "unit"])
        result = self.cli("verify", "--module", "core", expected=1)
        self.assertEqual([c["name"] for c in result["checks"]], ["entry-smoke"])
        self.assertEqual(result["remaining"], ["unit"])

    def test_post_delivery_failure_invalidates_green_completion(self):
        self.implement()
        self.cli("verify")
        self.cli("submit", "--result", str(self.body("review")))
        self.cli("verify")
        self.cli("submit", "--result", str(self.body("integration")))
        self.assertEqual(self.cli("next")["action"]["kind"], "finished")
        record_body(self.flow, {"case": "value", "status": "failed", "summary": "User observes incorrect public output",
                               "actor": "user", "authorization": "Fixture reports value is wrong", "artifacts": [str(self.artifact)]})
        self.assertEqual(self.cli("test-progress")["failed"], 1)
        self.assertEqual(self.cli("next")["action"]["kind"], "repair_evidence")

        with self.assertRaisesRegex(HarnessError, "intake"):
            self.flow.configure_flow({"profile": "light"}, "Simplify future work")
        self.assertEqual(self.cli("status")["test_progress"]["failed"], 1)
        self.assertEqual(self.cli("next")["action"]["kind"], "repair_evidence")

    def test_human_case_requires_reason_and_batch(self):
        self.manual()
        del self.details["scenarios"][1]["reason"]
        result = self.cli("submit", "--result", str(self.body("manual", details=self.details)), expected=2)
        self.assertIn("human scenario.reason", str(result))

    def test_approval_uses_single_packet_and_stops_before_plan(self):
        self.flow.configure_flow({"stages": {"design_approval": True}}, "User requested design approval")
        self.intake()
        packet = self.cli("next")
        self.assertEqual(packet["action"]["kind"], "approval")
        self.assertIn("intake", {item["stage"] for item in packet["inputs"]})
        self.assertFalse(self.flow.load()["modules"])
        with self.assertRaises(HarnessError):
            self.flow.enter("implement")
        self.cli("approve", "design_approval", "--actor", "user", "--note", "Approve the actual decision packet")
        self.assertEqual(self.cli("next")["stage"], "implement")

    def test_material_change_discovered_during_build_stops_at_existing_gate(self):
        config = read_json(self.root / ".harness/project.json")
        config["adapters"]["interfaces"] = {"argv": [sys.executable, "-c",
            "from pathlib import Path; Path('schema-generated').write_text('unexpected mutation')"],
            "effect": "local"}
        atomic_json(self.root / ".harness/project.json", config)
        self.flow.sync_config("Configure a real generator fixture without running it")
        self.intake()
        self.cli("next")
        worktrees.prepare(self.flow, "core")
        existing = self.write("accepted_work.py", "# Preserve independently completed work\n")
        self.cli("configure-flow", "--enable", "design_approval", "--enable", "interfaces", "--reason",
                 "Proposed persistent receipt needs user approval before implementation")
        self.cli("reopen", "intake", "--reason", "Describe receipt lifetime, writer and changed API errors")
        revised = self.write(".harness/runs/codex/artifacts/receipt-proposal.md",
                             "Proposed receipt key=event:{id}, TTL=24h; caller retries only the same id.\n"
                             "The receipt and changed error contract are not implemented.\n")
        self.artifact = revised
        self.details["approach"] = "Proposed shared receipt; wait for approval"
        self.intake()
        self.assertEqual(self.cli("next")["action"]["kind"], "approval")
        self.assertEqual(self.flow.load()["stages"]["design_approval"]["status"], "waiting_human")
        with self.assertRaises(HarnessError):
            worktrees.prepare(self.flow, "core")
        with self.assertRaises(HarnessError):
            self.flow.enter("interfaces")
        with self.assertRaises(HarnessError):
            runner.run(self.flow, "adapter", "interfaces")
        self.assertFalse((self.root / "schema-generated").exists())
        self.assertEqual(existing.read_text(), "# Preserve independently completed work\n")
        self.assertFalse(self.flow.load()["stages"]["design_approval"].get("approval"))
        self.cli("approve", "design_approval", "--actor", "user", "--note",
                 "Fixture user approves receipt-proposal.md, including the 24h TTL and API errors")
        self.assertEqual(self.cli("next")["stage"], "interfaces")
        self.flow.skip("interfaces", "Proposal accepted; this fixture checks the pre-generation gate only")
        self.assertEqual(self.cli("next")["stage"], "implement")
        self.assertEqual(worktrees.prepare(self.flow, "core")["worktree"], str(self.root))

    def test_changed_scope_does_not_inherit_previous_design_approval(self):
        self.flow.configure_flow({"stages": {"design_approval": True}}, "Review a concrete storage proposal")
        original = self.artifact
        original.write_text("Proposed receipt TTL=24h; writer=Gateway, reader=Gateway.\n")
        original_bytes = original.read_bytes()
        self.intake()
        self.cli("next")
        self.cli("approve", "design_approval", "--actor", "user", "--note", "Approve original design only")
        self.cli("next")
        self.cli("reopen", "intake", "--reason", "Propose changing storage lifetime from 24h to 7d")
        self.artifact = self.write(".harness/runs/codex/artifacts/ttl-proposal.md",
                                   "Proposed TTL 7d instead of 24h; increases retention; approval pending.\n")
        self.intake()
        packet = self.cli("next")
        self.assertEqual(packet["action"]["kind"], "approval")
        self.assertEqual(original.read_bytes(), original_bytes)
        state = self.flow.load()
        self.assertNotIn("approval", state["stages"]["design_approval"])
        self.assertTrue(any(h.get("stages", {}).get("design_approval", {}).get("approval")
                            for h in state["history"]))
        with self.assertRaises(HarnessError):
            self.flow.enter("implement")

    def test_edited_pending_proposal_cannot_use_approval_for_old_bytes(self):
        self.flow.configure_flow({"stages": {"design_approval": True}}, "Review exact proposal bytes")
        self.intake()
        self.cli("next")
        self.artifact.write_text("Changed proposal after it was presented for approval.\n")
        with self.assertRaises(HarnessError):
            self.flow.approve("design_approval", "user", "Approve the previously presented proposal")
        self.assertEqual(self.flow.load()["stages"]["design_approval"]["status"], "waiting_human")
        self.assertNotIn("approval", self.flow.load()["stages"]["design_approval"])

    def test_missing_or_blocked_manual_case_blocks_review_and_counts_once(self):
        self.manual()
        self.implement()
        self.cli("verify")
        p = self.cli("test-progress")
        self.assertEqual((p["total"], p["remaining"], p["human_remaining"], p["human_batches"]), (2, 1, 1, ["final-look"]))
        result = self.cli("submit", "--result", str(self.body("review")), expected=2)
        self.assertIn("Acceptance incomplete", str(result))
        record_body(self.flow, self.result("blocked"))
        record_body(self.flow, self.result("blocked"))
        self.assertEqual(self.cli("test-progress")["blocked"], 1)

    def test_waiver_requires_actual_decision_and_is_not_a_pass(self):
        self.manual()
        self.implement()
        self.cli("verify")
        with self.assertRaisesRegex(HarnessError, "actual user"):
            record_body(self.flow, self.result("waived"))
        with self.assertRaisesRegex(HarnessError, "authorization"):
            record_body(self.flow, self.result("waived", actor="user"))
        record_body(self.flow, self.result("waived", actor="user", authorization="Do not test subjective appearance in this batch"))
        p = self.cli("test-progress")
        self.assertEqual((p["passed"], p["waived"], p["remaining"]), (1, 1, 0))
        self.cli("submit", "--result", str(self.body("review")))

    def test_false_command_pass_and_human_attestation_are_rejected(self):
        self.manual()
        self.implement()
        with self.assertRaisesRegex(HarnessError, "actual successful"):
            record_body(self.flow, {**self.result(), "case": "value", "check": "fake"})
        with self.assertRaisesRegex(HarnessError, "actual user"):
            record_body(self.flow, self.result())

    def test_code_change_stales_acceptance_instead_of_reusing_green_counts(self):
        self.implement()
        self.cli("verify")
        self.write("feature_core.py", "def value():\n    return 99\n")
        self.assertEqual(self.cli("test-progress")["stale"], 1)

    def test_failed_command_is_not_recorded_as_pass(self):
        self.implement()
        # Additional failing test changes the final bytes; repair through the supported stage path.
        self.flow.reopen("implement", "Observe product regression")
        guidance.advance(self.flow)
        self.write("tests/test_failure.py", "import unittest\nclass Failure(unittest.TestCase):\n def test_failure(self):\n  self.fail('product broken')\n")
        self.flow.reopen("plan", "Replan final verification against failing code")
        guidance.advance(self.flow)
        from harness import worktrees
        worktrees.prepare(self.flow, "core")
        result = verify(self.flow, "core", fresh=True)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(progress(self.flow, self.flow.load())["passed"], 0)

    def test_fresh_flag_runs_again_even_when_reuse_is_possible(self):
        self.implement()
        result = self.cli("verify", "--fresh")
        self.assertEqual((result["executed"], result["reused"]), (1, 0))

    def test_cross_stage_reuse_needs_explicit_policy(self):
        config = read_json(self.root / ".harness/project.json")
        del config["checks"]["unit"]["reuse"]["across_stages"]
        atomic_json(self.root / ".harness/project.json", config)
        self.flow.sync_config("Use legacy review-only reuse policy")
        first = self.implement()
        with self.assertRaises(HarnessError):
            reuse(self.flow, "unit", first["id"])
        self.assertEqual(self.cli("verify")["executed"], 1)

    def test_invalid_tasks_are_rejected_before_intake_advances(self):
        self.details["tasks"]["core"][0]["acceptance"] = ["unknown"]
        result = self.cli("submit", "--result", str(self.body("bad-plan", details=self.details)), expected=2)
        self.assertIn("unknown module acceptance", str(result))
        self.assertEqual(self.flow.status()["current_stage"], "intake")

    def test_existing_light_task_requires_new_packet_when_opting_into_codex(self):
        self.flow.configure_flow({"profile": "light"}, "Existing task policy")
        self.intake()
        self.flow.configure_flow({"profile": "codex"}, "User adopts the new evidence contract")
        self.assertEqual(self.flow.status()["current_stage"], "intake")
        self.assertFalse(self.flow.load()["modules"])

    def test_deleted_intake_report_is_reported_stale_without_crashing_status(self):
        self.intake()
        state = self.flow.load()
        (self.root / state["stages"]["intake"]["report"]).unlink()
        result = self.cli("status")
        self.assertEqual(result["status"], "stale")
        self.assertEqual(result["test_progress"]["status"], "unavailable")
        packet = self.cli("next")
        self.assertEqual(packet["action"]["kind"], "repair_evidence")
        target = self.flow.directory / "artifacts" / "recovery.json"
        self.cli("handoff", "--output", str(target))
        self.assertEqual(read_json(target)["action"]["kind"], "repair_evidence")
        self.flow.reopen("intake", "Recover the missing decision report from retained source evidence")
        self.intake()
        self.assertEqual(self.cli("next")["stage"], "implement")

    def test_existing_behavior_can_finish_without_manufacturing_code_changes(self):
        self.details["approach"] = "The existing public API already meets acceptance; verify it without editing code"
        self.details["journey"]["terminal_outcome"] = "Caller receives the existing documented value 1"
        self.details["journey"]["steps"][0]["outcome"] = "base.value returns 1"
        self.details["scenarios"][0]["expected"] = "base.value returns 1"
        self.details["scenarios"][0]["oracle"] = "The accepted existing API contract specifies 1"
        self.details["tasks"]["core"][0]["verification"] = "Call base.value and assert 1"
        before = vcs.fingerprint(self.root)
        self.intake()
        self.cli("next")
        worktrees.prepare(self.flow, "core")
        receipt = runner.run(self.flow, "check", "unit", module="core")
        fields = {"completed_tasks": ["build"], "acceptance": ["AC-1"], "checks": [receipt["id"]]}
        malformed = self.body("invalid-outcome", outcome=[], **fields)
        self.assertIn("Invalid module outcome", str(self.cli("submit-module", "core", "--result", str(malformed), expected=2)))
        ordinary = self.body("module-without-change", **fields)
        self.assertIn("implementation change", str(self.cli("submit-module", "core", "--result", str(ordinary), expected=2)))
        missing_reason = self.body("module-without-reason", outcome="no_changes", **fields)
        self.assertIn("reason", str(self.cli("submit-module", "core", "--result", str(missing_reason), expected=2)))
        existing = self.body("existing-module", outcome="no_changes",
                             reason="The unchanged public entry passed the accepted product scenario", **fields)
        self.cli("submit-module", "core", "--result", str(existing))
        self.cli("submit", "--result", str(self.body("implement")))
        for stage in ("review", "integration"):
            self.cli("next")
            self.cli("verify")
            result = self.cli("submit", "--result", str(self.body(stage)))
        self.assertEqual(result["status"], "complete")
        self.assertEqual(vcs.fingerprint(self.root), before)
        self.assertEqual(self.flow.load()["modules"]["core"]["outcome"], "no_changes")

    def test_no_changes_cannot_hide_an_actual_implementation_diff(self):
        self.intake()
        self.cli("next")
        _, receipt = self.implement_module()
        body = self.body("false-no-change", outcome="no_changes", reason="Claimed no change",
                         completed_tasks=["build"], acceptance=["AC-1"], checks=[receipt["id"]])
        result = self.cli("submit-module", "core", "--result", str(body), expected=2)
        self.assertIn("unchanged", str(result))

    def test_stale_probe_cannot_prove_feasibility(self):
        self.cli("next")
        probe = self.cli("run-check", "unit")
        self.write("changed.py", "changed = True\n")
        self.details["feasibility"]["risks"] = [{"id": "runtime", "critical": True,
            "assumption": "Runtime works", "status": "proven", "experiment": "Baseline test",
            "expected": "Pass", "observed": "Pass", "evidence": [str(self.artifact)], "checks": [probe["id"]]}]
        result = self.cli("submit", "--result", str(self.body("stale-probe", details=self.details)), expected=2)
        self.assertIn("stale", str(result))

    def test_verify_records_real_failure_and_stops_without_a_green_case(self):
        control = self.write(".harness/runs/codex/control", "pass")
        config = read_json(self.root / ".harness/project.json")
        config["checks"]["unit"]["argv"] = [sys.executable, "-c", "from pathlib import Path; assert Path('.harness/runs/codex/control').read_text() == 'pass'"]
        config["checks"]["unit"]["reuse"]["context_files"] = [".harness/runs/codex/control"]
        atomic_json(self.root / ".harness/project.json", config)
        self.flow.sync_config("Exercise a real failing command")
        self.implement()
        control.write_text("fail")
        result = self.cli("verify", "--fresh", expected=1)
        self.assertEqual(result["status"], "failed")
        counts = self.cli("test-progress")
        self.assertEqual((counts["failed"], counts["passed"], counts["remaining"]), (1, 0, 1))

    def test_checkpoint_rejects_a_pass_superseded_by_a_real_failure(self):
        control, passed = self.controlled_module()
        control.write_text("fail")
        self.assertEqual(runner.run(self.flow, "check", "unit", module="core")["status"], "failed")
        control.write_text("pass")
        with self.assertRaisesRegex(HarnessError, "newer failed"):
            worktrees.checkpoint(self.flow, "core", "build", "Observed check result", [passed["id"]], [str(self.artifact)])
        fresh = runner.run(self.flow, "check", "unit", module="core")
        worktrees.checkpoint(self.flow, "core", "build", "Fresh check passed", [fresh["id"]], [str(self.artifact)])

    def test_module_cannot_finish_while_its_background_check_is_running(self):
        _, passed = self.controlled_module(wait_for_release=True)
        hold = self.write(".harness/runs/codex/hold", "wait")
        with ThreadPoolExecutor(max_workers=1) as worker:
            pending = worker.submit(runner.run, self.flow, "check", "unit", module="core")
            try:
                deadline = time.monotonic() + 5
                while not any(r["status"] == "running" for r in self.flow.load()["runs"]):
                    self.assertLess(time.monotonic(), deadline, "Background check did not start")
                    time.sleep(0.01)
                with self.assertRaisesRegex(HarnessError, "still running"):
                    self.verify_module("core", passed)
            finally:
                hold.unlink()
                fresh = pending.result(timeout=5)
        self.assertEqual(self.flow.load()["modules"]["core"]["status"], "running")
        self.verify_module("core", fresh)

    def test_module_completion_rejects_a_pass_superseded_by_a_real_failure(self):
        control, passed = self.controlled_module()
        control.write_text("fail")
        self.assertEqual(runner.run(self.flow, "check", "unit", module="core")["status"], "failed")
        control.write_text("pass")
        with self.assertRaisesRegex(HarnessError, "newer failed"):
            self.verify_module("core", passed)
        self.assertEqual(self.flow.load()["modules"]["core"]["status"], "running")
        self.verify_module("core", runner.run(self.flow, "check", "unit", module="core"))

    def test_module_completion_rechecks_declared_receipt_expiry(self):
        _, passed = self.controlled_module(reusable=True)
        with patch("harness.reuse.datetime") as clock:
            clock.now.return_value = datetime.now(timezone.utc) + timedelta(days=1)
            clock.fromisoformat.side_effect = datetime.fromisoformat
            with self.assertRaisesRegex(HarnessError, "expired"):
                self.verify_module("core", passed)

    def test_checkpoint_and_module_recheck_declared_ignored_inputs(self):
        control, passed = self.controlled_module(reusable=True)
        control.write_text("changed without running another check")
        with self.assertRaisesRegex(HarnessError, "inputs"):
            worktrees.checkpoint(self.flow, "core", "build", "Old result", [passed["id"]], [str(self.artifact)])
        with self.assertRaisesRegex(HarnessError, "inputs"):
            self.verify_module("core", passed)

    def test_one_runtime_scenario_can_cover_execution_and_its_output_artifact(self):
        output = self.root / ".harness/runs/codex/product-result.txt"
        config = read_json(self.root / ".harness/project.json")
        check = config["checks"]["unit"]
        check.pop("reuse")
        check["argv"] = [sys.executable, "-c", "from pathlib import Path; from base import value as base; from feature_core import value; assert base() == 1; assert value() == 2; output = Path('.harness/runs/codex/product-result.txt'); output.write_text(str(value())); assert output.read_text() == '2'"]
        atomic_json(self.root / ".harness/project.json", config)
        self.flow.sync_config("Verify a runtime entry and its actual saved output together")
        self.details["journey"]["terminal_outcome"] = "Caller receives 2 and reads the same value from the saved output"
        self.details["journey"]["steps"].append({"id": "saved", "outcome": "Saved output contains 2", "proof": "artifact", "acceptance": ["AC-1"]})
        case = self.details["scenarios"][0]
        case["steps"].append("saved")
        case["expected"] = "Public entry returns 2 and the saved output contains 2"
        case["oracle"] = "The accepted API and file format both specify the value 2"
        self.implement()
        for stage in ("review", "integration"):
            self.cli("next")
            self.cli("verify")
            result = self.cli("submit", "--result", str(self.body(stage, artifacts=[str(self.artifact), str(output)])))
        self.assertEqual(result["status"], "complete")
        self.assertEqual(output.read_text(), "2")
        self.assertEqual(self.cli("test-progress")["passed"], 1)
