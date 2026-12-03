"""Public CLI professional handoff: actual recon collection, design inputs and guided delivery."""
from pathlib import Path
import shutil
import sys

from harness.engine import Workflow
from harness.storage import atomic_json, read_json
import test_host_execution as support
from test_workflow import RepoCase


# Reuse fixture utilities without inheriting the parent's test methods.
class PublicProfessionalFlowTests(RepoCase):
    cli = support.PortableExecutionTests.cli
    body = support.PortableExecutionTests.body
    checkpoint = support.PortableExecutionTests.checkpoint

    def test_public_standard_backend_flow_reuses_recon_and_finishes_guided_implementation(self):
        self.flow.configure_flow({"profile": "standard", "domain": "backend", "assistance": "guided", "isolation": "checkout",
                                  "stages": {"design_approval": False, "interfaces": False, "integration": False}},
                                 "Standard backend workflow with bundled methods")
        self.cli("next")
        recon = self.cli("use-skill", "recon", "--reason", "Read the existing value contract")
        collected = self.cli("collect-recon", "--scope", ".", "--keyword", "value")
        self.assertEqual(collected["status"], "passed")
        baseline = Path(recon["output_directory"]) / "report.md"
        baseline.write_text("# Existing value contract\nbase.value returns 1; tests/test_base.py asserts it.\nThe new feature must preserve base.value.\n")
        result_path = self.root / ".harness/runs/example/artifacts/recon-result.json"
        atomic_json(result_path, {"status": "pass", "summary": "Read and checked the existing contract", "artifacts": [str(baseline)],
                                  "details": {"phase": "design", "readiness": "READY"}, "tool_runs": [collected["id"]]})
        self.cli("record-skill", "recon", "--result", str(result_path))
        intake = self.body("intake", artifacts=[str(baseline)], details={"acceptance": ["AC-1"], "modules": [{"id": "core", "acceptance": ["AC-1"]}]})
        self.cli("submit", "--result", str(intake))
        self.cli("next")
        design = self.cli("use-skill", "design", "--reason", "Design the feature while preserving the baseline")
        request = read_json(Path(design["request"]))
        self.assertIn(str(baseline), request["input_artifacts"])
        self.assertTrue(request["input_reports"])
        document = Path(design["output_directory"]) / "design.md"
        document.write_text(f"# Feature design\nKeep base.value returning 1. Add feature_core.value returning 2.\nRead baseline: {baseline}\nVerify both contracts with unit tests.\n")
        design_result = self.root / ".harness/runs/example/artifacts/design-result.json"
        atomic_json(design_result, {"status": "pass", "summary": "Defined the feature and regression boundary", "artifacts": [str(document)]})
        self.cli("record-skill", "design", "--result", str(design_result))
        self.cli("submit", "--result", str(self.body("design", artifacts=[str(document)], details={"designs": {"core": str(document)}})))
        self.cli("next")
        audit = self.cli("use-skill", "design_audit", "--reason", "Check the baseline and acceptance coverage")
        audit_doc = Path(audit["output_directory"]) / "audit.md"
        audit_doc.write_text("# Audit\nChecked the unchanged base contract and the new feature expectation; unit tests cover both.\n")
        audit_result = self.root / ".harness/runs/example/artifacts/audit-result.json"
        atomic_json(audit_result, {"status": "pass", "summary": "Checked design coverage", "artifacts": [str(audit_doc)], "findings": []})
        self.cli("record-skill", "design_audit", "--result", str(audit_result))
        self.cli("submit", "--result", str(self.body("design_audit", artifacts=[str(audit_doc)])))
        self.cli("submit", "--result", str(self.body("test_design", details={"scenarios": [{"id": "S-1", "acceptance": ["AC-1"]}]})))
        tasks = self.root / ".harness/runs/example/artifacts/tasks.json"
        atomic_json(tasks, {"core": [{"id": "build", "summary": "Implement feature_core without changing base", "acceptance": ["AC-1"], "verification": "Run the base and feature unit tests"}]})
        self.cli("plan", "--tasks", str(tasks))
        self.cli("next")
        _, receipt = self.implement_module()
        self.checkpoint(receipt)
        module = self.body("implement", completed_tasks=["build"], acceptance=["AC-1"], checks=[receipt["id"]])
        self.cli("submit-module", "core", "--result", str(module))
        self.cli("submit", "--result", str(self.body("implement")))
        self.cli("next")
        self.cli("run-check", "unit")
        final = self.cli("submit", "--result", str(self.body("review")))
        self.assertEqual(final["status"], "complete")
        self.assertEqual(len(self.flow.load()["capability_uses"]), 3)
        self.assertEqual((self.root / "base.py").read_text(), "def value():\n    return 1\n")


class PublicUIReviewTests(RepoCase):
    cli = support.PortableExecutionTests.cli
    body = support.PortableExecutionTests.body

    def setUp(self):
        super().setUp()
        self.flow.abort("Use a review-only fixture")
        example = Path(__file__).resolve().parents[1] / "examples/project-skills/ui-design-review"
        shutil.copytree(example, self.root / ".harness/skills/ui-design-review")
        self.config_path = self.root / ".harness/project.json"
        config = read_json(self.config_path)
        config["workflow"] = {"target": "local"}
        config["stage_checks"]["integration"] = []
        atomic_json(self.config_path, config)
        self.flow = Workflow(self.root, "ui-review")

    def start_review(self, acceptance):
        started = self.cli("start-review", "--base", "HEAD", "--goal", "Review the UI change",
                           "--acceptance", acceptance)
        self.assertEqual(started["workflow"]["capabilities"]["review"], "auto")
        self.assertEqual(started["active_stages"], ["review"])
        self.cli("configure-flow", "--capability", "review=ui-design-review", "--reason", "Review the affected UI")
        packet = self.cli("next")
        self.assertEqual(packet["stage"], "review")
        self.assertEqual(packet["professional_method"]["provider"], "ui-design-review")
        use = self.cli("use-skill", "review", "--reason", "Review project acceptance")
        request = read_json(Path(use["request"]))
        self.assertEqual(request["operation"], "review_code")
        self.assertEqual(request["review_context"]["acceptance"], [acceptance])
        self.assertEqual(Path(use["skill_path"]).read_bytes(),
                         (self.root / ".harness/skills/ui-design-review/SKILL.md").read_bytes())
        return Path(use["output_directory"])

    def record_ui_review(self, output, name, observed, findings, status, *, evidence=(), expected=0):
        artifact = output / f"{name}.md"
        artifact.write_text(observed)
        result = output / f"{name}.json"
        atomic_json(result, {"status": status, "summary": observed, "findings": findings,
                             "artifacts": [str(artifact), *map(str, evidence)]})
        return self.cli("record-skill", "review", "--result", str(result), expected=expected)

    def test_required_ios_runtime_observation_cannot_be_replaced_by_static_evidence(self):
        output = self.start_review("Complete export at the largest supported Dynamic Type size")
        self.write("design-notes.md", "The provided screenshot covers only default type size.\n")
        result = self.record_ui_review(output, "ios-pending", "No export run at the largest size was supplied.",
                                       [{"severity": "blocker", "message": "Required iOS export run is pending."}], "blocked")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self.cli("verify")["status"], "passed")
        bypass = self.body("review", findings=[])
        err = self.cli("submit", "--result", str(bypass), expected=2)
        self.assertIn("Capability review is not complete", err["error"])

    def test_web_contrast_regression_can_be_fixed_and_carried_into_the_stage_report(self):
        contrast = (
            "import json\nfrom pathlib import Path\n"
            "color = json.loads(Path('palette.json').read_text())['text_gray'] / 255\n"
            "luminance = color / 12.92 if color <= 0.04045 else ((color + 0.055) / 1.055) ** 2.4\n"
            "ratio = 1.05 / (luminance + 0.05)\n"
            "print(f'{ratio:.2f}:1 against white')\n"
            "if ratio < 4.5:\n"
            "    raise SystemExit('Ordinary text requires 4.5:1')\n"
        )
        config = read_json(self.config_path)
        config["checks"]["web-contrast"] = {"argv": [sys.executable, "-O", "-c", contrast]}
        config["stage_checks"]["review"].append("web-contrast")
        atomic_json(self.config_path, config)
        self.write("palette.json", '{"text_gray": 89}\n')
        self.commit("Pin the accessible web color baseline")

        output = self.start_review("Keep WCAG 2.2 AA contrast for the ordinary button label")
        self.write("palette.json", '{"text_gray": 136}\n')
        failed = self.cli("run-check", "web-contrast", expected=1)
        self.assertIn("3.54:1", Path(failed["stdout"]).read_text())
        self.assertIn("Ordinary text requires 4.5:1", Path(failed["stderr"]).read_text())
        finding = {"severity": "blocker", "message": "The 12px bold label fell below 4.5:1."}
        self.record_ui_review(output, "web-defect", "The ordinary text color was measured at 3.54:1.", [finding], "blocked")
        prior_evidence = {path: path.read_bytes() for path in (output / "web-defect.md", output / "web-defect.json")}

        self.write("palette.json", '{"text_gray": 118}\n')
        self.assertEqual(self.cli("verify")["status"], "passed")
        resolved = {**finding, "resolved": True}
        err = self.record_ui_review(output, "web-defect", "Rechecked the color pair after the fix.", [resolved], "pass", expected=2)
        self.assertIn("Artifact changed:", err["error"])
        for path, original in prior_evidence.items():
            path.write_bytes(original)

        check = next(run for run in self.flow.load()["runs"] if run["name"] == "web-contrast" and run["status"] == "passed")
        observation = output / "web-contrast-observation.txt"
        observed = Path(check["stdout"]).read_bytes()
        observation.write_bytes(observed)
        result = self.record_ui_review(output, "web-fixed", "Rechecked the color pair after the fix.", [resolved], "pass",
                                       evidence=[observation])
        self.assertEqual(result["status"], "complete")
        self.assertEqual([item["status"] for item in result["history"]], ["blocked"])
        omitted = self.body("review", findings=[])
        err = self.cli("submit", "--result", str(omitted), expected=2)
        self.assertIn("Stage report must incorporate", err["error"])
        lost_resolution = self.body("review", findings=[finding])
        err = self.cli("submit", "--result", str(lost_resolution), expected=2)
        self.assertIn("Unresolved blocker", err["error"])
        report = self.body("review", findings=[resolved])
        observation.write_bytes(b"Evidence changed after review.\n")
        err = self.cli("submit", "--result", str(report), expected=2)
        self.assertIn("Artifact changed:", err["error"])
        self.assertIn(observation.name, err["error"])
        observation.write_bytes(observed)
        self.assertEqual(self.cli("submit", "--result", str(report))["status"], "complete")
        self.assertTrue(all(path.read_bytes() == original for path, original in prior_evidence.items()))
