"""CLI delivery regression with Git, a temporary remote and explicit acceptance."""
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from harness import design_guard, gates, mr_checks
from harness.engine import Workflow
from harness.model import HarnessError
from harness.storage import atomic_json, read_json
from test_workflow import RepoCase, engineering_assessment

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/harness.py"


class ReviewDeliveryTests(RepoCase):
    def setUp(self):
        super().setUp()
        self.flow.abort("Start the existing-change review fixture")
        self.flow = Workflow(self.root, "review-delivery")
        self.write("product.py", "def visible(authorized):\n    return authorized\n")
        self.write("assert_delivery.py", """from product import visible
assert visible(True)
print("PASS TestVisibleForAuthorizedUser")
assert not visible(False)
print("PASS TestDeniedAfterRevocation")
print("    --- PASS: TestNeverRan/child (0.01s)")
print("ok example.com/tests # omitted TestNeverRan")
""")
        self.commit("Implement the visible outcome")
        self.before = (self.root / ".harness/project.json").read_bytes()
        self.remote = self.root / ".git/fixture-remote.git"
        self.git("init", "--bare", str(self.remote))
        self.git("remote", "add", "origin", str(self.remote))

    def cli(self, *args, expected=0, stdin=None):
        result = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(self.root),
                                 "--task", self.flow.task, *args], input=stdin, text=True,
                                capture_output=True, timeout=45)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stderr if expected == 2 else result.stdout)

    def plan(self, missing=False):
        return {
            "decisions": [
                {"id": "old-policy", "status": "superseded", "source": "Fixture initial draft",
                 "statement": "Return previously authorized results."},
                {"id": "current-policy", "status": "accepted", "source": "Fixture latest user decision",
                 "supersedes": ["old-policy"],
                 "statement": "Require current device authorization before returning results."},
            ],
            "journey": {"entry": "Call the read endpoint", "terminal_outcome": "Return only currently authorized results",
                        "steps": [{"id": "read", "outcome": "Enforce current permission",
                                   "acceptance": ["current-policy"], "proof": "runtime"}]},
            "scenarios": [
                {"id": "visible", "acceptance": ["current-policy"], "level": "product", "executor": "command",
                 "check": "task-e2e", "steps": ["read"], "proof": "runtime", "environment": "local-fixture",
                 "procedure": "Read with permission", "expected": "Record visible", "oracle": "Approved device policy",
                 "marker": "TestVisibleForAuthorizedUser"},
                {"id": "revoked", "acceptance": ["current-policy"], "level": "product", "executor": "command",
                 "check": "task-e2e", "steps": ["read"], "proof": "runtime", "environment": "local-fixture",
                 "procedure": "Clear permission and read", "expected": "No record", "oracle": "Approved device policy",
                 "marker": "TestNeverRan" if missing else "TestDeniedAfterRevocation"},
            ],
        }

    def task_config(self, script="assert_delivery.py"):
        return {
            "checks": {"task-e2e": {"argv": [sys.executable, script], "proof": "runtime", "environment": "local-fixture"}},
            "stage_checks": {"review": ["task-e2e"], "integration": ["task-e2e"]},
            "adapters": {"push": {"argv": [sys.executable, "{plugin_root}/adapters/git_push.py", "--remote", "origin"],
                                  "effect": "external"}},
        }

    def input(self, name, data):
        path = self.flow.directory / "artifacts" / name
        atomic_json(path, data)
        return str(path)

    def start_review(self, target, *, missing=False):
        config = self.input("task.json", self.task_config())
        plan = self.input("plan.json", self.plan(missing))
        return self.cli("start-review", "--goal", "Review the delivery fixture", "--base", "main",
                        "--target", target, "--review-plan", plan, "--task-config", config)

    def submit_stage(self, stage, run_ids, *, expected=0, **extra):
        details = engineering_assessment()
        details["minimal_change"]["checks"] = self.flow.load()["config"]["stage_checks"]["review"]
        path = self.report(stage, details={"engineering": details}, checks=run_ids, **extra)
        body = read_json(path)
        del body["schema_version"], body["stage"]
        atomic_json(path, body)
        return self.cli("submit", "--result", str(path), expected=expected)

    def verify(self):
        return [item["id"] for item in self.cli("verify", "--fresh")["checks"]]

    def hook(self, expected=0):
        sha = self.git("rev-parse", "HEAD")
        ref = "refs/heads/feature/example"
        return self.cli("check-push", stdin=f"{ref} {sha} {ref} {'0' * 40}\n", expected=expected)

    def test_local_target_refuses_git_hook_after_review_and_integration(self):
        self.start_review("local")
        self.cli("next")
        self.submit_stage("review", self.verify())
        self.cli("next")
        self.submit_stage("integration", self.verify())
        self.assertIn("local-only", self.hook(expected=2)["error"])
        self.assertEqual(self.git("ls-remote", "origin"), "")

    def test_review_plan_to_real_push_requires_markers_and_pre_push_integration(self):
        self.start_review("pushed", missing=True)
        self.cli("next")
        blocked = self.cli("verify", expected=1)
        self.assertEqual(blocked["checks"][0]["status"], "passed")
        self.assertEqual(blocked["missing_cases"], ["revoked"])
        self.assertIn("Acceptance incomplete",
                      self.submit_stage("review", [blocked["checks"][0]["id"]], expected=2)["error"])

        new_config, new_plan = self.task_config(), self.plan()
        new_config["checks"]["revoke-e2e"] = new_config["checks"].pop("task-e2e")
        new_config["checks"]["integration-revoke"] = new_config["checks"]["revoke-e2e"].copy()
        new_config["stage_checks"] = {"review": ["revoke-e2e"], "integration": ["integration-revoke"]}
        new_plan["scenarios"][0]["check"] = "revoke-e2e"
        new_plan["scenarios"][1]["check"] = "integration-revoke"
        self.cli("configure-review", "--review-plan", self.input("new-plan.json", new_plan),
                 "--task-config", self.input("new-task.json", new_config),
                 "--reason", "Fixture selected the exact assertion for the latest authorization rule")
        self.assertEqual(self.cli("test-progress")["pending"], 2)
        packet = self.cli("next")
        self.assertEqual(packet["review_context"]["acceptance"], ["current-policy"])
        self.submit_stage("review", self.verify())
        self.assertEqual(self.cli("test-progress")["pending"], 1)
        self.assertIn("integration stage", self.hook(expected=2)["error"])
        self.assertEqual(self.git("ls-remote", "origin"), "")
        self.cli("next")
        self.submit_stage("integration", self.verify())
        self.assertEqual(self.hook()["status"], "pass")
        self.cli("next")
        self.cli("install-git-hook")
        receipt = self.cli("run-adapter", "push", "--authorization", "Push to this disposable fixture only")
        self.assertEqual(receipt["status"], "passed")
        self.submit_stage("push", [], adapter_run=receipt["id"])
        sha = self.git("rev-parse", "HEAD")
        self.assertEqual(self.git("ls-remote", "origin"), f"{sha}\trefs/heads/feature/example")
        self.assertEqual((self.root / ".harness/project.json").read_bytes(), self.before)
        self.flow = Workflow(self.root, "next-local-review")
        self.start_review("local")
        self.assertIn("local-only", self.hook(expected=2)["error"])
        self.assertEqual(self.git("ls-remote", "origin"), f"{sha}\trefs/heads/feature/example")

    def test_explicit_after_push_integration_does_not_block_the_prerequisite_push(self):
        config, plan = self.task_config(), self.plan()
        config["checks"]["preview"] = {**config["checks"]["task-e2e"], "environment": "preview-fixture"}
        config["stage_checks"]["integration"] = ["preview"]
        plan["scenarios"][1].update(check="preview", environment="preview-fixture")
        self.cli("start-review", "--goal", "Review the preview fixture", "--base", "main",
                 "--target", "pushed", "--integration-position", "after_push",
                 "--review-plan", self.input("plan.json", plan), "--task-config", self.input("task.json", config))
        self.cli("next")
        self.submit_stage("review", self.verify())
        pending = self.cli("test-progress")["cases"][0]
        self.assertEqual((pending["id"], pending["required_by"], pending["status"]), ("revoked", "integration", "pending"))
        self.assertEqual(self.hook()["status"], "pass")

    def test_updated_plan_cannot_reuse_same_command_and_marker(self):
        config, plan = self.task_config(), self.plan()
        config["checks"]["task-e2e"]["reuse"] = {
            "context_files": [], "max_age_seconds": 7200, "assumptions": "Deterministic local test"}
        self.cli("start-review", "--goal", "Review fixture", "--base", "main", "--target", "pushed",
                 "--review-plan", self.input("plan.json", plan), "--task-config", self.input("config.json", config))
        self.cli("next")
        initial = self.cli("verify")["checks"][0]["id"]
        self.submit_stage("review", [initial])
        plan["decisions"][1].update(statement="Re-evaluate device authorization for every result.", source="Latest fixture decision")
        self.cli("configure-review", "--review-plan", self.input("revised.json", plan), "--reason", "Apply the new decision")
        self.cli("next")
        refused = self.cli("reuse-check", "task-e2e", "--from", initial, expected=2)
        self.assertIn("Review plan changed", refused["error"])
        observed = self.cli("verify")
        self.assertEqual((observed["executed"], observed["reused"]), (1, 0))
        self.assertEqual(self.cli("test-progress")["passed"], 2)

    def test_internal_change_needs_current_case_evidence(self):
        self.start_review("local")
        self.cli("next")
        run_id = self.verify()[0]
        changes = [{"id": "hint", "kind": "flow_review"}]
        evidence = {"internal_changes": {"hint": {"case": "revoked", "reason": "Read result remains identical"}}}
        state = self.flow.load()
        self.assertEqual(design_guard.review_approvals(self.flow, state, evidence, changes)[0], {"hint"})
        run = next(item for item in state["runs"] if item["id"] == run_id)
        Path(run["stdout"]).write_text("Changed output\n")
        with self.assertRaisesRegex(HarnessError, "current, passing case evidence"):
            design_guard.review_approvals(self.flow, state, evidence, changes)

    def test_missing_script_and_another_mr_target_are_rejected_before_execution(self):
        config = self.input("broken.json", self.task_config("missing.py"))
        error = self.cli("start-review", "--goal", "Review", "--base", "main", "--acceptance", "Check record",
                         "--task-config", config, expected=2)["error"]
        self.assertIn("script does not exist", error)
        self.assertFalse(self.flow.path.exists())
        config = self.task_config()
        config["adapters"]["push"]["argv"].extend(["--remote-branch", "other/feature"])
        mr = {"url": "https://code.example/team/service/merge_requests/12", "source": "feature/example",
              "head": self.git("rev-parse", "HEAD"), "base": self.git("rev-parse", "main"),
              "target_sha": self.git("rev-parse", "main")}
        with patch.object(mr_checks, "begin", return_value=mr), self.assertRaisesRegex(HarnessError, "bundled Git adapter"):
            self.flow.start("Review", options={"entry": "review", "profile": "light", "target": "pushed",
                                               "stages": {"design_approval": False, "interfaces": False}},
                            mr=mr["url"], review_plan=self.plan(), task_config=config)
        self.assertFalse(self.flow.path.exists())
        self.assertEqual(self.git("ls-remote", "origin"), "")

    def test_mr_push_checks_actual_push_url_before_start(self):
        mr = {"url": "https://code.example/team/service/merge_requests/12", "source": "feature/example",
              "head": self.git("rev-parse", "HEAD"), "base": self.git("rev-parse", "main"),
              "target_sha": self.git("rev-parse", "main")}
        self.git("remote", "set-url", "origin", "git@code.example:team/service.git")
        self.git("remote", "set-url", "--push", "origin", "git@code.example:team/other.git")
        options = {"entry": "review", "profile": "light", "target": "pushed",
                   "stages": {"design_approval": False, "interfaces": False}}
        with patch.object(mr_checks, "begin", return_value=mr):
            with self.assertRaisesRegex(HarnessError, "checkout's origin"):
                self.flow.start("Review", options=options, mr=mr["url"],
                                review_plan=self.plan(), task_config=self.task_config())
            self.assertFalse(self.flow.path.exists())
            self.git("remote", "set-url", "--push", "origin", "git@code.example:team/service.git")
            self.flow.start("Review", options=options, mr=mr["url"],
                            review_plan=self.plan(), task_config=self.task_config())
        self.assertEqual(self.flow.load()["mr"]["source"], "feature/example")
        ref, sha = "refs/heads/feature/example", mr["head"]
        hook_input = f"{ref} {sha} {ref} {sha}\n"
        with self.assertRaisesRegex(HarnessError, "Git hook destination"):
            gates.check_push(self.root, hook_input)
        with self.assertRaisesRegex(HarnessError, "checkout's origin"):
            gates.check_push(self.root, hook_input, remote_url="git@code.example:team/other.git")
        with self.assertRaisesRegex(HarnessError, "integration stage"):
            gates.check_push(self.root, hook_input, remote_url="git@code.example:team/service.git")
