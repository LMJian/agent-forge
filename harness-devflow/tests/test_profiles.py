"""Task-scoped routes, delivery endpoints and optional isolation with real Git/checks."""
import json
import contextlib
import io
from pathlib import Path
import sys

from harness import knowledge, runner, worktrees
from harness.cli import main
from harness.engine import Workflow
from harness.model import HarnessError, default_config, resolve_workflow, validate_config
from harness.storage import atomic_json, read_json
from test_workflow import RepoCase


class ProfileTests(RepoCase):
    def setUp(self):
        super().setUp()
        config = read_json(self.root / ".harness/project.json")
        config["workflow"] = {"assistance": "autonomous"}
        config["stage_checks"]["integration"] = []
        atomic_json(self.root / ".harness/project.json", config)
        self.commit("Use default workflow policy")
        self.flow.sync_config("Use task-selected profiles")
        self.flow.configure_flow({"profile": "light"}, "Small reversible feature")

    def light_intake(self):
        self.finish("intake", details={"acceptance": ["AC-1"],
                    "modules": [{"id": "core", "acceptance": ["AC-1"]}],
                    "approach": "Extend the existing value function with a focused module",
                    "verification": "Assert the new observable return value in a unit test"})

    def light_review(self):
        self.light_intake()
        self.plan_tasks()
        self.flow.enter("implement")
        wt, receipt = self.implement_module()
        self.assertEqual(wt, self.root)
        self.verify_module("core", receipt)
        self.finish("implement")
        self.flow.enter("review")
        receipt = runner.run(self.flow, "check", "unit")
        return self.flow.complete("review", str(self.report("review", checks=[receipt["id"]])))

    def adapters(self):
        config = read_json(self.root / ".harness/project.json")
        responses = {
            "push": {"summary": "Local push simulation"},
            "pr": {"summary": "Local PR simulation", "external_id": "42", "url": "https://example.test/pr/42"},
            "monitor": {"summary": "Local merge simulation", "state": "merged"},
            "deploy": {"summary": "Local deployment simulation", "deployment_id": "fixture-deploy",
                       "deployment": {"target": "fixture", "environment": "local", "version": "v1"}},
        }
        for stage, result in responses.items():
            response = {"schema_version": 1, "status": "pass", **result}
            config["adapters"][stage] = {"argv": [sys.executable, "-c", "print(" + repr(json.dumps(response)) + ")"],
                                         "effect": "read" if stage == "monitor" else "external"}
        config["stage_checks"]["integration"] = ["unit"]
        atomic_json(self.root / ".harness/project.json", config)
        self.commit("Configure explicit local provider fixtures")
        self.flow.sync_config("Configure endpoint tests before implementation")
        self.flow.configure_flow({"stages": {"integration": False}}, "No additional suite in this fixture")

    def finish_adapter(self, stage):
        self.flow.enter(stage)
        receipt = runner.run(self.flow, "adapter", stage, authorization="Execute the explicit local test fixture")
        self.assertEqual(receipt["status"], "passed", receipt)
        return self.flow.complete(stage, str(self.report(stage, adapter_run=receipt["id"])))

    def test_light_intake_lists_engineering_without_a_resource_budget(self):
        from harness import guidance
        from harness.engineering import AREAS
        packet = guidance.advance(self.flow)
        self.assertEqual(packet["stage"], "intake")
        self.assertEqual(set(packet["engineering"]["areas"]), set(AREAS))
        self.assertIn("minimal_change.checks", packet["engineering"]["instruction"])
        self.light_intake()
        self.assertEqual(self.flow.status()["stages"]["intake"], "done")
        plan = guidance.advance(self.flow)
        self.assertEqual(plan["action"]["completion"][-3:], ["plan", "--tasks", "<tasks.json>"])
        self.plan_tasks()
        self.assertEqual(guidance.advance(self.flow)["stage"], "implement")

    def test_retrying_a_manual_failure_cannot_erase_it_by_skip_or_disable(self):
        self.flow.configure_flow({"stages": {"integration": True}}, "Verify the real integration")
        self.light_review()
        self.flow.enter("integration")
        self.flow.fail("integration", "Observed wrong result")
        self.flow.enter("integration")
        with self.assertRaisesRegex(HarnessError, "failed"):
            self.flow.skip("integration", "Retry started")
        self.flow.reopen("integration", "Recheck integration")
        with self.assertRaisesRegex(HarnessError, "failed"):
            self.flow.skip("integration", "Retry opened")
        with self.assertRaisesRegex(HarnessError, "reopen intake"):
            self.flow.configure_flow({"stages": {"integration": False}}, "Disable after failure")
        self.assertEqual(self.flow.status()["current_stage"], "integration")
        self.flow.reopen("intake", "Authorized scope change removes integration")
        updated = self.flow.configure_flow({"stages": {"integration": False}}, "New scope")
        self.assertEqual(updated["current_stage"], "intake")
        self.assertEqual(updated["stages"]["integration"], "skipped")

    def test_monitor_handle_survives_resume_and_cannot_be_overwritten_accidentally(self):
        from harness.cli import execute, parser
        from harness import guidance

        self.adapters()
        self.flow.configure_flow({"target": "merged"}, "Observe a simulated PR")
        self.light_review()
        self.finish_adapter("push")
        self.finish_adapter("pr")

        def record(handle, *extra):
            return execute(parser().parse_args(["--repo", str(self.root), "--task", self.flow.task,
                           "record-monitor", "--provider", "fixture", "--handle", handle, *extra]))

        first = record("one")
        self.assertEqual(first["monitor"], {"provider": "fixture", "handle": "one"})
        self.assertEqual(record("one")["revision"], first["revision"])
        self.assertEqual(guidance.advance(self.flow)["monitor"], first["monitor"])
        with self.assertRaises(HarnessError):
            record("two")
        with self.assertRaises(HarnessError):
            record("two", "--replace-handle", "stale")
        record("two", "--replace-handle", "one")
        self.flow.abort("Stop test task only")
        self.assertEqual(guidance.inspect(self.flow)["monitor"]["handle"], "two")
        self.assertEqual(guidance.advance(self.flow)["monitor"]["handle"], "two")

    def test_light_flow_finishes_locally_without_worktrees_or_human_gates(self):
        result = self.light_review()
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["active_stages"], ["intake", "plan", "implement", "review"])
        self.assertFalse((self.root / ".harness/worktrees").exists())
        self.assertFalse(any(e["action"] == "request_approval" for e in self.flow.load()["events"]))
        self.assertTrue((self.root / "feature_core.py").exists())

    def test_compact_intake_still_requires_approach_and_verification(self):
        self.flow.enter("intake")
        report = self.report("intake", details={"acceptance": ["AC-1"],
                              "modules": [{"id": "core", "acceptance": ["AC-1"]}]})
        with self.assertRaisesRegex(HarnessError, "approach"):
            self.flow.complete("intake", str(report))

    def test_planning_requires_actionable_tasks_and_acceptance_coverage(self):
        self.light_intake()
        path = self.root / ".harness/runs/example/artifacts/bad-tasks.json"
        atomic_json(path, {"core": [{"id": "build", "summary": "Build", "verification": "Test", "acceptance": ["unknown"]}]})
        with self.assertRaisesRegex(HarnessError, "unknown module acceptance"):
            self.flow.plan(str(path))
        result = self.plan_tasks()
        self.assertEqual(result["current_stage"], "implement")

    def test_module_report_must_finish_planned_task_ids(self):
        self.light_intake()
        self.plan_tasks()
        self.flow.enter("implement")
        _, receipt = self.implement_module()
        report = self.report("implement", module="core", completed_tasks=["unplanned"],
                             acceptance=["AC-1"], checks=[receipt["id"]])
        with self.assertRaisesRegex(HarnessError, "planned task IDs"):
            worktrees.complete(self.flow, "core", str(report))

    def test_completed_local_pr_merged_and_deployed_endpoints_can_be_extended(self):
        self.adapters()
        self.assertEqual(self.light_review()["status"], "complete")
        original_review = self.flow.load()["stages"]["review"]["epoch"]
        result = self.flow.configure_flow({"target": "pr"}, "Now deliver the verified change for review")
        self.assertEqual(result["current_stage"], "push")
        self.assertEqual(self.flow.load()["stages"]["review"]["epoch"], original_review)
        with self.assertRaises(HarnessError):
            self.flow.skip("push", "Cannot silently remove the selected delivery target")
        self.finish_adapter("push")
        result = self.finish_adapter("pr")
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["stages"]["monitor"], "skipped")
        result = self.flow.configure_flow({"target": "merged"}, "Now wait for the PR to merge")
        self.assertEqual(result["current_stage"], "monitor")
        self.assertEqual(self.finish_adapter("monitor")["status"], "complete")
        result = self.flow.configure_flow({"target": "deployed"}, "Now prepare deployment")
        self.assertEqual(result["current_stage"], "release")
        self.flow.enter("release")
        checks = {k: {"status": "pass", "evidence": "Local fixture release evidence"}
                  for k in ("verification", "rollback", "observability", "risks")}
        detail = {"checklist": checks, "local_checks": [{"id": "local-regression", "receipt": "unaccepted"}]}
        with self.assertRaisesRegex(HarnessError, "completed review or integration"):
            self.flow.complete("release", str(self.report("release", details=detail)), request_approval=True)
        review_receipt = self.flow.report_for(self.flow.load(), "review")["checks"][0]
        detail["local_checks"][0]["receipt"] = review_receipt
        detail["deployment"] = {"target": "fixture", "environment": "local", "version": "v1"}
        path = self.report("release", details=detail)
        result = self.flow.complete("release", str(path), request_approval=True)
        self.assertEqual(result["status"], "waiting_human")
        with self.assertRaises(HarnessError):
            self.flow.enter("deploy")
        self.flow.approve("release", "fixture", "Approve this local deployment packet",
                          decision=dict(result["decision_template"], status="approved", actor="fixture", source="msg:1"))
        execution = self.flow.enter("deploy")["decision_template"]
        receipt = runner.run(self.flow, "adapter", "deploy", authorization="确认部署",
                             decision=dict(execution, status="approved", actor="fixture", source="msg:2"),
                             deployment_scope={"target": "fixture", "environment": "local", "version": "v1"})
        self.assertEqual(receipt["status"], "passed", receipt)
        report = self.report("deploy", adapter_run=receipt["id"])
        self.assertEqual(self.flow.complete("deploy", str(report))["status"], "complete")

    def test_release_binds_target_and_separates_readiness_from_execution(self):
        self.adapters()
        path = self.root / ".harness/project.json"
        config = read_json(path)
        target = {"target": "billing", "environment": "staging", "version": "v1"}
        observed = self.flow.directory / "deployed-version"
        config["adapters"]["deploy"]["argv"] = [sys.executable, "-c",
            'import json,os,sys; req=json.load(open(os.environ["HARNESS_REQUEST"])); '
            'actual=dict(req["release"]["deployment"], version=open(sys.argv[1]).read()); '
            'print(json.dumps(dict(schema_version=1, status="pass", summary="Local fixture",'
            'deployment_id="d1", deployment=actual)))', str(observed)]
        atomic_json(path, config)
        self.commit("Select the fixture deployment target")
        self.flow.sync_config("Check deployment scope")
        self.flow.configure_flow({"target": "deployed"}, "Approved local fixture exercise")
        self.light_review()
        for stage in ("push", "pr", "monitor"):
            self.finish_adapter(stage)
        self.flow.enter("release")
        checks = {key: {"status": "pass", "evidence": "Fixture readiness"}
                  for key in ("verification", "rollback", "observability", "risks")}
        for key in (None, "target", "environment", "version", "region"):
            incomplete = {"checklist": checks}
            if key:
                incomplete["deployment"] = dict(target, **{key: "us" if key == "region" else " "})
            self.flow.complete("release", str(self.report("release", details=incomplete)), request_approval=True)
            with self.assertRaisesRegex(HarnessError, "reopen release"):
                self.flow.approve("release", "user", "Approve readiness")
            self.flow.reopen("release", "Specify the release destination and version")
            self.flow.enter("release")
        report = self.report("release", details={"checklist": checks, "deployment": target})
        self.flow.complete("release", str(report), request_approval=True)
        release = dict(self.flow.status()["decision_template"], status="approved", actor="user", source="msg:1")
        for note in ("不批准发布，禁止部署", "禁止上线", "Do not approve this release", "pending approval"):
            with self.assertRaisesRegex(HarnessError, "refusal"):
                self.flow.approve("release", "user", note, decision=release)
        self.flow.approve("release", "user", "Approve this release packet, do not deploy", decision=release)
        execution = dict(self.flow.enter("deploy")["decision_template"], status="approved", actor="user", source="msg:2")
        state = self.flow.load()
        approved = state["stages"]["release"]["approval"]
        self.assertEqual(approved["actor"], "user")
        self.assertEqual(approved["note"], "Approve this release packet, do not deploy")
        self.assertEqual(approved.pop("deployment"), target)
        atomic_json(self.flow.path, state)  # Simulate a pre-upgrade approval without a bound target.
        with self.assertRaisesRegex(HarnessError, "reopen release"):
            runner.run(self.flow, "adapter", "deploy", authorization="Deploy v1 to staging")
        approved["deployment"] = target
        atomic_json(self.flow.path, state)
        approved.pop("decision")
        atomic_json(self.flow.path, state)  # Older approval with scope, but no structured decision.
        with self.assertRaisesRegex(HarnessError, "reopen release"):
            runner.run(self.flow, "adapter", "deploy", authorization="Deploy v1 to staging", decision=execution)
        approved["decision"] = release
        atomic_json(self.flow.path, state)
        with self.assertRaisesRegex(HarnessError, "--decision"):
            runner.run(self.flow, "adapter", "deploy", authorization="部署申请尚未获批", deployment_scope=target)
        for note in ("禁止部署", "Approve this release packet, do not deploy", "批准方案，先不要上线",
                     "批准发布方案", "pending", "等待部署审批", "Awaiting approval to deploy"):
            with self.assertRaises(HarnessError):
                runner.run(self.flow, "adapter", "deploy", authorization=note, deployment_scope=target, decision=execution)

        from harness.cli import execute, parser

        def deploy(note, scope):
            return execute(parser().parse_args(["--repo", str(self.root), "--task", self.flow.task,
                           "run-adapter", "deploy", "--authorization", note, "--deployment-scope", scope,
                           "--decision", json.dumps(execution)]))

        for scope in (dict(target, version="v2"), dict(target, environment="production"),
                      dict(target, target="search"), {"target": "billing"}, dict(target, extra="v2")):
            with self.assertRaisesRegex(HarnessError, "deployment-scope"):
                deploy("Deploy v2 to staging only", json.dumps(scope))
        with self.assertRaisesRegex(HarnessError, "Duplicate"):
            deploy("确认部署", '{"version":"v2","target":"billing","environment":"staging","version":"v1"}')
        self.assertFalse(any(r["stage"] == "deploy" for r in self.flow.load()["runs"]))
        observed.write_text("v2")
        mismatch = runner.run(self.flow, "adapter", "deploy", authorization="Deploy v1 to staging",
                              deployment_scope=target, decision=execution)
        self.assertEqual(mismatch["status"], "unresolved")
        self.assertIn("approved target", mismatch["error"])
        runner.reconcile(self.flow, mismatch["id"], "Staging fixture reset after readback mismatch")
        observed.write_text("v1")
        rc = deploy("Deploy v1 to staging, do not push", json.dumps(target))
        self.assertEqual(rc["deployment_scope"], target)
        self.assertEqual(rc["status"], "passed", rc["error"])
        self.assertEqual(rc["authorization"], "Deploy v1 to staging, do not push")
        self.assertEqual(rc["response"]["deployment"], target)
        self.assertEqual(rc["release"]["head"], self.git("rev-parse", "HEAD"))
        self.assertEqual(rc["release"]["approval_digest"], self.flow.load()["stages"]["release"]["approval"]["digest"])
        self.assertEqual(self.flow.complete("deploy", str(self.report("deploy", adapter_run=rc["id"])))["status"], "complete")

    def test_release_decisions_block_unapproved_and_stale_deployments(self):
        from unittest.mock import patch
        from harness.cli import execute, parser

        self.adapters()
        self.flow.configure_flow({"target": "deployed"}, "Exercise local release adapter only")
        self.light_review()
        for stage in ("push", "pr", "monitor"):
            self.finish_adapter(stage)

        def cli(*args):
            return execute(parser().parse_args(["--repo", str(self.root), "--task", self.flow.task, *args]))

        def submit_release():
            self.flow.enter("release")
            checks = {k: {"status": "pass", "evidence": "Fixture readiness"}
                      for k in ("verification", "rollback", "observability", "risks")}
            target = {"target": "fixture", "environment": "local", "version": "v1"}
            path = self.report("release", details={"checklist": checks, "deployment": target})
            self.flow.complete("release", str(path), request_approval=True)
            template = cli("status")["decision_template"]
            self.assertEqual(template, cli("next")["decision_template"])
            self.assertEqual(template["status"], "pending")
            self.assertEqual(template["deployment"], target)
            return dict(template, actor="user", status="approved", source="message:release-1")

        def approve(decision, note="批准发布方案，先不要上线"):
            return cli("approve", "release", "--actor", "user", "--note", note, "--decision", json.dumps(decision))

        def deploy(decision, note="确认部署"):
            return cli("run-adapter", "deploy", "--authorization", note, "--decision", json.dumps(decision))

        release = submit_release()
        with self.assertRaisesRegex(HarnessError, "--decision"):
            cli("approve", "release", "--actor", "user", "--note", "发布申请尚未获得批准")
        for note in ("发布申请尚未获得批准", "如果检查通过就批准发布", "撤销发布批准", "Approval is pending"):
            with self.subTest(note=note), self.assertRaises(HarnessError):
                approve(release, note)
        for changed in ({"status": "pending"}, {"status": "rejected"}, {"status": "unknown"},
                        {"actor": "different"}, {"source": ""}, {"deployment": {"environment": "local"}},
                        {"expires_at": "2000-01-01T00:00:00Z"}, {"expires_at": "2099-01-01"}):
            with self.subTest(changed=changed), self.assertRaises(HarnessError):
                approve(dict(release, **changed))
        self.assertEqual(cli("status")["status"], "waiting_human")
        approve(dict(release, expires_at="2099-01-01T00:00:00Z"))
        first = dict(cli("next")["decision_template"], status="approved", actor="user", source="message:deploy-1")
        with patch("harness.consent.decision_time", return_value="2099-01-01T00:00:00+00:00"):
            packet = cli("next")
            self.assertNotIn("decision_template", packet)
            self.assertEqual(packet["action"]["kind"], "repair_evidence")
            self.assertIn("expired", packet["action"]["problems"][0]["reason"])
        with patch.object(runner, "decision_time", return_value="2099-01-01T00:00:00+00:00"):
            with self.assertRaisesRegex(HarnessError, "expired.*reopen release"):
                deploy(first)

        self.flow.reopen("release", "Readiness expired before execution")
        renewed = submit_release()
        with self.assertRaisesRegex(HarnessError, "binding"):
            approve(release)
        approve(dict(renewed, source="message:release-2", expires_at="2099-01-01T00:00:00Z"), "同意")
        next_deploy = dict(cli("next")["decision_template"], status="approved", actor="user", source="message:deploy-2")
        with self.assertRaisesRegex(HarnessError, "binding"):
            deploy(first)
        self.flow.reopen("deploy", "Deployment consent withdrawn ahead of execution")
        current = dict(cli("next")["decision_template"], status="approved", actor="user", source="message:deploy-3")
        with self.assertRaisesRegex(HarnessError, "binding"):
            deploy(next_deploy)
        for note in ("部署申请尚未获批", "检查通过后部署", "已撤销部署授权", "仅批准发布方案",
                     "请勿部署", "别部署", "只允许查看部署状态", "等测试完成再部署",
                     "Deploy if approved", "Deployment permission revoked", "Deploy v2 to local"):
            with self.subTest(note=note), self.assertRaises(HarnessError):
                deploy(current, note)
        for changed in ({"status": "pending"}, {"status": "rejected"}, {"status": None},
                        {"action": "release"}, {"source": "unknown"}, {"actor": " "}, {"revoked": True},
                        {"expires_at": "2000-01-01T00:00:00Z"}, {"expires_at": "later"},
                        {"deployment": dict(current["deployment"], environment="production")}):
            with self.subTest(changed=changed), self.assertRaises(HarnessError):
                deploy(dict(current, **changed))
        with self.assertRaisesRegex(HarnessError, "Duplicate"):
            cli("run-adapter", "deploy", "--authorization", "确认部署",
                "--decision", '{"status":"pending","status":"approved"}')
        self.assertFalse(any(r["stage"] == "deploy" for r in self.flow.load()["runs"]))
        stamps = ["2098-01-01T00:00:00.010000+00:00", "2098-01-01T00:00:00.900000+00:00",
                  "2098-01-01T00:00:00.910000+00:00"]
        with patch.object(runner, "decision_time", side_effect=stamps), patch.object(runner.executors, "execute") as run:
            expired = deploy(dict(current, expires_at="2098-01-01T00:00:00.100Z"))
            run.assert_not_called()
            self.assertEqual((expired["status"], expired["outcome"]), ("failed", "denied"))
            self.assertIn("expired", expired["error"])
            self.assertEqual(expired["dispatch_checked_at"], stamps[1])
        execution = dict(current, expires_at="2099-01-01T00:00:00Z")
        receipt = deploy(execution, "Deploy fixture v1 to local")
        self.assertEqual(receipt["status"], "passed", receipt)
        self.assertEqual(receipt["decision"], execution)
        with self.assertRaisesRegex(HarnessError, "already passed"):
            deploy(execution)
        self.assertEqual([r["status"] for r in self.flow.load()["runs"] if r["stage"] == "deploy"],
                         ["failed", "passed"])
        self.assertEqual(receipt["deployment_scope"], current["deployment"])
        with patch("harness.consent.decision_time", return_value="2100-01-01T00:00:00+00:00"):
            packet = cli("next")
            self.assertNotIn("decision_template", packet)
            self.assertEqual(packet["action"]["kind"], "execute_skill")
            result = self.report("deploy", adapter_run=receipt["id"])
            self.assertEqual(self.flow.complete("deploy", str(result))["status"], "complete")

    def test_remote_integration_position_is_respected_and_reopen_uses_task_order(self):
        self.adapters()
        self.flow.configure_flow({"target": "pr", "integration_position": "after_push",
                                  "stages": {"integration": True}}, "Test the pushed preview environment")
        self.assertEqual(self.light_review()["current_stage"], "push")
        self.assertEqual(self.finish_adapter("push")["current_stage"], "integration")
        self.flow.enter("integration")
        receipt = runner.run(self.flow, "check", "unit")
        self.flow.complete("integration", str(self.report("integration", checks=[receipt["id"]])))
        result = self.flow.reopen("integration", "Rerun environment verification")
        self.assertEqual(result["stages"]["push"], "done")
        self.assertEqual(result["current_stage"], "integration")

    def test_local_integration_precedes_push_and_reopening_it_invalidates_push(self):
        self.adapters()
        self.flow.configure_flow({"target": "pr", "stages": {"integration": True}}, "Run local suite before delivery")
        self.assertEqual(self.light_review()["current_stage"], "integration")
        self.flow.enter("integration")
        receipt = runner.run(self.flow, "check", "unit")
        self.flow.complete("integration", str(self.report("integration", checks=[receipt["id"]])))
        self.finish_adapter("push")
        result = self.flow.reopen("integration", "Recheck the integration evidence")
        self.assertEqual(result["stages"]["push"], "pending")

    def test_auto_isolation_uses_worktrees_for_multiple_modules(self):
        self.flow.configure_flow({"isolation": "auto"}, "Fixture explicitly selects auto isolation; module consent is recorded before creation")
        self.finish("intake", details={"acceptance": ["AC-1"], "approach": "Two independent modules",
                    "verification": "Run module unit tests", "modules": [
                        {"id": "core", "acceptance": ["AC-1"]}, {"id": "api", "acceptance": ["AC-1"]}]})
        self.plan_tasks()
        self.flow.enter("implement")
        info = worktrees.prepare(self.flow, "core")
        self.assertNotEqual(Path(info["worktree"]), self.root)
        self.assertEqual(self.flow.load()["execution_mode"], "worktree")
        with self.assertRaisesRegex(HarnessError, "one module"):
            self.flow.configure_flow({"isolation": "checkout"}, "Try unsupported shared checkout")

    def test_local_knowledge_is_searchable_without_claiming_human_approval(self):
        self.flow.configure_flow({"stages": {"knowledge": True}}, "Retain local implementation notes")
        self.light_review()
        result = self.finish("knowledge", details={"outcome": "draft"})
        self.assertEqual(result["status"], "complete")
        matches = knowledge.search(self.root, "reusable")["results"]
        self.assertTrue(matches)
        self.assertFalse(matches[0]["human_approved"])

    def test_no_changes_needs_no_approval_and_creates_no_knowledge_snapshot(self):
        self.flow.configure_flow({"stages": {"knowledge": True}, "knowledge_approval": True}, "Review reusable notes if any")
        self.light_review()
        result = self.finish("knowledge", details={"outcome": "no_changes"})
        self.assertEqual(result["status"], "complete")
        self.assertFalse((self.root / ".harness/knowledge").exists())

    def test_reopening_core_keeps_excluded_stages_excluded(self):
        self.light_review()
        result = self.flow.reopen("intake", "Change the intended behavior")
        self.assertEqual(result["stages"]["design_approval"], "skipped")
        self.assertEqual(result["stages"]["release"], "skipped")
        self.assertEqual(result["waves"], [])

    def test_changed_plan_after_inline_implementation_requires_replanning(self):
        self.light_review()
        state = self.flow.load()
        plan = self.flow.report_for(state, "plan")
        path = Path(plan["artifacts"][0])
        path.write_text(path.read_text() + "\n")
        self.assertEqual(self.flow.status()["status"], "stale")

    def test_defaults_and_invalid_profile_combinations(self):
        config = default_config()
        standard = resolve_workflow(config, {"profile": "standard"})
        self.assertTrue(standard["enabled"]["design"])
        self.assertFalse(standard["enabled"]["design_approval"])
        release = resolve_workflow(config, {"profile": "release"})
        self.assertEqual(release["target"], "deployed")
        self.assertTrue(release["enabled"]["design_approval"])
        invalid = [{"profile": "unknown"}, {"target": "local", "integration_position": "after_push", "stages": {"integration": True}},
                   {"stages": {"review": False}}, {"profile": "light", "stages": {"design_approval": True}},
                   {"stages": {"knowledge": "yes"}}]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(HarnessError):
                validate_config({**config, "workflow": value})

    def test_cli_start_selects_a_real_light_route(self):
        self.flow.abort("Use the public CLI entry for this fixture")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--repo", str(self.root), "--task", "cli-task", "start", "--goal", "Small fix",
                         "--profile", "light", "--target", "local", "--enable", "knowledge"])
        result = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(result["active_stages"], ["intake", "plan", "implement", "review", "knowledge"])
        self.assertEqual(Workflow(self.root, "cli-task").load()["schema_version"], 3)

    def test_doctor_ignores_unselected_external_dependencies(self):
        path = self.root / ".harness/project.json"
        config = read_json(path)
        config["adapters"]["deploy"] = {"argv": ["missing-deployment-fixture"], "effect": "external"}
        atomic_json(path, config)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["--repo", str(self.root), "doctor", "--profile", "light", "--target", "local"]), 0)
        self.assertEqual(json.loads(out.getvalue())["status"], "pass")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            main(["--repo", str(self.root), "doctor", "--profile", "release"])
        result = json.loads(out.getvalue())
        self.assertIn("adapters.push", result["missing_configuration"])
        self.assertIn("missing-deployment-fixture", result["missing_executables"][0])

    def test_completed_task_cannot_reactivate_over_another_active_task(self):
        self.light_review()
        Workflow(self.root, "second").start("Another task on the same branch", options={"profile": "light"})
        before = self.flow.path.read_bytes()
        with self.assertRaisesRegex(HarnessError, "active task"):
            self.flow.configure_flow({"target": "pr"}, "Extend old task")
        self.assertEqual(self.flow.path.read_bytes(), before)
        with self.assertRaisesRegex(HarnessError, "active task"):
            self.flow.reopen("review", "Recheck old task")

    def test_unsupported_state_is_rejected_without_modifying_it(self):
        state = self.flow.load()
        state["schema_version"] = 1
        atomic_json(self.flow.path, state)
        before = self.flow.path.read_bytes()
        with self.assertRaisesRegex(HarnessError, "Unsupported task schema_version"):
            self.flow.status()
        self.assertEqual(before, self.flow.path.read_bytes())

    def test_explicit_worktree_is_available_for_a_single_light_module(self):
        self.flow.configure_flow({"isolation": "worktree"}, "Keep this change isolated")
        self.light_intake()
        self.plan_tasks()
        self.flow.enter("implement")
        info = worktrees.prepare(self.flow, "core")
        self.assertNotEqual(Path(info["worktree"]), self.root)

    def test_checkout_test_failure_cannot_complete_the_module(self):
        self.light_intake()
        self.plan_tasks()
        self.flow.enter("implement")
        _, receipt = self.implement_module(fail=True)
        with self.assertRaises(HarnessError):
            self.verify_module("core", receipt)
        self.assertEqual(self.flow.status()["modules"]["core"]["status"], "running")
        self.write("feature_core.py", "def value():\n    return 2\n")
        self.commit("Repair observed checkout test failure")
        receipt = runner.run(self.flow, "check", "unit", module="core")
        self.verify_module("core", receipt)
        self.assertEqual(self.flow.status()["modules"]["core"]["status"], "merged")
