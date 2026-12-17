"""Real counterexamples for isolation and swallowed dependency errors, plus report gates."""
import json
from pathlib import Path
import shutil
import sys
import unittest

from harness import design_guard, gates, review_evidence, runner
from harness.engine import Workflow
from harness.model import HarnessError
from harness.storage import atomic_json, read_json
from test_workflow import RepoCase, engineering_assessment
import test_design_guard as guard_support


SERVICE = '''
def listeners(grants, broken=False):
    visible = []
    for name, allowed in grants.items():
        if not allowed:
            if broken: raise PermissionError(name)
            continue
        visible.append(name)
    return visible

def proxy_lookup(fault=False, installed=True, broken=False):
    if fault:
        if broken: return None, None
        return None, TimeoutError("relation query failed")
    if installed is None: return None, None
    return {"installed": installed}, None

def task_result(fault=False, installed=True, broken=False):
    relation, error = proxy_lookup(fault, installed, broken)
    if error: return "retry"
    if not relation or not relation["installed"]: return "pause"
    return "continue"
'''
CASES = '''import sys
sys.path.insert(0, ".")
from service import listeners, task_result
from pathlib import Path
broken = "BROKEN = True" in Path("service.py").read_text()
assert listeners({"health": True, "location": False}, broken) == ["health"], "healthy listener was lost"
assert task_result() == "continue"
assert task_result(installed=False) == "pause"
assert task_result(installed=None) == "pause"
assert task_result(fault=True, broken=broken) == "retry", "lookup failure was mistaken for disabled"
print("mixed_success=health; ready=continue; confirmed_unavailable=pause; empty_success=pause; dependency_error=retry")
'''


class ReviewEvidenceTests(RepoCase):
    def setUp(self):
        super().setUp()
        self.flow.abort("Use a service-boundary review fixture")
        self.write("service.py", SERVICE)
        self.write("tests/behavior_cases.py", CASES)
        config = read_json(self.root / ".harness/project.json")
        config["workflow"] = {"profile": "light", "target": "local", "isolation": "checkout"}
        config["checks"]["counterexamples"] = {"argv": [sys.executable, "tests/behavior_cases.py"]}
        config["stage_checks"] = {"review": ["unit", "counterexamples"], "integration": []}
        atomic_json(self.root / ".harness/project.json", config)
        self.commit("Boundary fixture")
        self.flow = Workflow(self.root, "evidence")
        self.flow.start("Check batch and dependency semantics", "HEAD", options={"entry": "review", "profile": "light"}, acceptance=["isolation"])
        self.flow.enter("review")

    def source(self, role="consumer", path="service.py", symbol="listeners"):
        lines = (self.root / path).read_text().splitlines()
        line = next(i for i, text in enumerate(lines, 1) if text.startswith(f"def {symbol}("))
        return {"path": path, "line": line, "symbol": symbol, "role": role}

    def body(self):
        areas = {}
        for area, scenarios in review_evidence.AREAS.items():
            cases = {}
            for scenario in scenarios:
                action = {"mixed_success": "preserve_successful_items", "ready": "continue", "dependency_error": "retry"}.get(scenario, "pause")
                cases[scenario] = {"input": "Fault-specific grants or relation result", "expected": "Preserve independent items and unknown-state distinction",
                                   "expected_action": action, "observed": "Actual assertions passed; see counterexamples stdout",
                                   "check": "counterexamples", "test": {"path": "tests/behavior_cases.py", "line": 6, "symbol": "boundary_assertions"}}
            areas[area] = {"status": "verified", "reason": "Batch permission isolation and relation-to-state mapping changed",
                           "oracle": "Accepted contract: permission belongs to each connector; a failed query does not establish disabled",
                           "sources": [self.source()], "mock_boundary": "Local service/proxy functions execute; external network/store are not exercised",
                           "coverage_gaps": [], "cases": cases}
        areas["dependency_outcomes"]["sources"] += [self.source("producer", symbol="proxy_lookup")]
        return {"schema_version": 2, "stage": "review", "status": "pass", "summary": "Review with boundary evidence",
                "artifacts": [str(self.write(".harness/runs/evidence/artifacts/review.md", "Observed isolation and error propagation"))],
                "findings": [], "checks": [r["id"] for r in self.flow.load()["runs"] if r["status"] == "passed"],
                "details": {"engineering": engineering_assessment(), "behavior_review": areas}}

    def execute_checks(self):
        return runner.run(self.flow, "check", "unit"), runner.run(self.flow, "check", "counterexamples")

    def complete_report(self, report):
        return self.flow.complete("review", str(self.write(".harness/runs/evidence/artifacts/result.json", json.dumps(report))))

    def test_good_implementation_and_real_evidence_complete_review_and_push_gate(self):
        self.assertTrue(all(r["status"] == "passed" for r in self.execute_checks()))
        report = self.body()
        self.assertEqual(self.complete_report(report)["status"], "complete")
        self.assertEqual(gates.gate(self.flow)["status"], "pass")
        self.assertTrue(any(e["path"] == "service.py" for e in self.flow.load()["stages"]["review"]["evidence"]))

    def test_behavioral_cases_require_more_than_a_green_static_or_build_receipt(self):
        self.execute_checks()
        report, state = self.body(), self.flow.load()
        for proof in ("static", "build"):
            state["config"]["checks"]["counterexamples"]["proof"] = proof
            with self.subTest(proof=proof), self.assertRaisesRegex(HarnessError, "behavioral review check"):
                review_evidence.validate(self.flow, state, report, {})

    def test_bad_batch_implementation_fails_the_counterexample_while_happy_tests_pass(self):
        self.write("service.py", SERVICE+"\nBROKEN = True\n")
        normal, targeted = self.execute_checks()
        self.assertEqual(normal["status"], "passed"); self.assertEqual(targeted["status"], "failed")
        with self.assertRaisesRegex(HarnessError, "Invalid or failed|Missing required"):
            self.complete_report(self.body())

    def test_swallowed_query_error_fails_the_real_counterexample(self):
        source = SERVICE.replace('if broken: return None, None', 'if True: return None, None')
        self.write("service.py", source)
        normal, targeted = self.execute_checks()
        self.assertEqual(normal["status"], "passed"); self.assertEqual(targeted["status"], "failed")
        self.assertIn("mistaken for disabled", Path(targeted["stderr"]).read_text())

    def test_wrong_old_oracles_cannot_pass_even_with_green_checks(self):
        self.execute_checks()
        for area, scenario, wrong in [("partial_failure", "mixed_success", "reject_batch"),
                                      ("dependency_outcomes", "dependency_error", "pause")]:
            with self.subTest(area=area):
                report = self.body(); report["details"]["behavior_review"][area]["cases"][scenario]["expected_action"] = wrong
                with self.assertRaisesRegex(HarnessError, "preserve unrelated|unknown, not confirmed"):
                    self.complete_report(report)

    def test_fixture_and_test_sources_cannot_prove_production_behavior(self):
        for path in ("fixtures/store.py", "service_test.py", "store.test.ts"):
            with self.subTest(path=path):
                self.write(path, SERVICE)
                with self.assertRaisesRegex(HarnessError, "mock/test"):
                    review_evidence.anchor(self.flow, self.source(path=path), "producer", production=True)

    def test_mock_only_sources_and_missing_states_or_boundaries_are_blocked(self):
        self.execute_checks()
        for mutation in ("mock", "producer", "empty", "boundary", "gap", "line", "receipt", "unverified"):
            with self.subTest(mutation=mutation):
                report = self.body(); item = report["details"]["behavior_review"]["dependency_outcomes"]
                if mutation == "mock": item["sources"][1]["path"] = "tests/behavior_cases.py"
                if mutation == "producer": item["sources"] = item["sources"][:1]
                if mutation == "empty": del item["cases"]["empty_success"]
                if mutation == "boundary": del item["mock_boundary"]
                if mutation == "gap": item["coverage_gaps"] = ["Proxy query error conversion was not inspected"]
                if mutation == "line": item["sources"][1]["line"] = 99999
                if mutation == "receipt": item["cases"]["dependency_error"]["check"] = "not-run"
                if mutation == "unverified": item["status"] = "unverified"
                with self.assertRaises(HarnessError): self.complete_report(report)

    def test_non_applicable_local_loop_needs_reason_and_matching_code_but_no_new_test(self):
        report = self.body(); item = report["details"]["behavior_review"]["partial_failure"]
        item.update(status="not_applicable", reason="This loop formats one value; no independent entities are processed")
        report["details"]["behavior_review"] = {"partial_failure": item}
        scan = {"review_requirements": {"partial_failure": [{"path": "service.py", "symbol": "listeners"}]}}
        self.assertEqual(review_evidence.validate(self.flow, self.flow.load(), report, scan), ["service.py"])
        item["coverage_gaps"] = ["The producer's error conversion has not been inspected"]
        with self.assertRaisesRegex(HarnessError, "coverage gaps"):
            review_evidence.validate(self.flow, self.flow.load(), report, scan)
        item["coverage_gaps"] = []
        del item["reason"]
        with self.assertRaises(HarnessError): review_evidence.validate(self.flow, self.flow.load(), report, scan)

    def test_scan_can_require_more_anchors_than_the_supplemental_limit(self):
        symbols = [f"transform_{i}" for i in range(93)]
        self.write("transforms.py", "\n".join(f"def {name}(): return {i}" for i, name in enumerate(symbols)))
        sources = [{"path": "transforms.py", "symbol": name, "role": "consumer", "line": i + 1}
                   for i, name in enumerate(symbols)]
        scan = {"review_requirements": {"partial_failure": [
            {"path": source["path"], "symbol": source["symbol"]} for source in sources
        ]}}
        item = {"status": "not_applicable", "reason": "Each transform formats one value",
                "oracle": "There is no independent batch item", "sources": sources}
        report = {"details": {"behavior_review": {"partial_failure": item}}}
        state = self.flow.load()
        self.assertEqual(review_evidence.validate(self.flow, state, report, scan), ["transforms.py"])
        item["sources"] = sources[:-1]
        with self.assertRaisesRegex(HarnessError, "explain every changed function"):
            review_evidence.validate(self.flow, state, report, scan)
        item["sources"] = sources + [self.source()] * (review_evidence.MAX_SUPPLEMENTAL_SOURCES + 1)
        with self.assertRaisesRegex(HarnessError, "bounded concrete code anchors"):
            review_evidence.validate(self.flow, state, report, scan)

    def test_empty_findings_do_not_clear_automatically_flagged_missing_evidence(self):
        self.execute_checks(); report = self.body(); del report["details"]["behavior_review"]
        scan = {"review_requirements": {"partial_failure": [{"path": "service.py", "symbol": "listeners"}]}}
        with self.assertRaisesRegex(HarnessError, "Missing behavior review evidence"):
            review_evidence.validate(self.flow, self.flow.load(), report, scan)


@unittest.skipUnless(shutil.which("go"), "Go syntax hint integration requires a local Go toolchain")
class GoReviewHintTests(unittest.TestCase):
    def setUp(self):
        fixture = guard_support.DesignGuardTests(methodName="test_internal_helper_and_comments_do_not_require_approval")
        fixture.setUp(); self.addCleanup(fixture.doCleanups); self.fixture = fixture

    def test_only_changed_functions_trigger_conditional_review_requirements(self):
        f = self.fixture
        baseline = guard_support.GO + '\nfunc authorize(provider *Provider, items []string) { for _, item := range items { provider.GetAccountAccess(item) } }\n'
        f.write("service.go", baseline); f.commit(); f.flow.abort("Pin hint baseline")
        f.flow = Workflow(f.root, "hints")
        f.flow.start("Review access semantics", "HEAD", options={"entry": "review", "profile": "light"}, acceptance=["hints"])
        f.write("service.go", baseline.replace("x + 1", "1 + x"))
        self.assertEqual(f.scan()["review_requirements"], {})
        f.write("service.go", baseline.replace("provider.GetAccountAccess(item)", "provider.GetAccountAccess(item + item)"))
        hints = f.scan()["review_requirements"]
        self.assertEqual(set(hints), {"partial_failure", "dependency_outcomes"})
        self.assertEqual(hints["partial_failure"], [{"path": "service.go", "symbol": "authorize"}])
        f.write("service.go", baseline)
        f.write("service_test.go", 'package demo\nfunc TestLoop() { for _, item := range []string{"health"} { _ = item } }\n')
        for path in ("testdata/demo.go", "api/fixtures/sample.go", "tests/helper.go", "test/util.go"):
            f.write(path, 'package demo\nfunc sample(items []int) { for _, x := range items { client.Query(x) } }\n')
        f.write("fixtures/record.go", 'package demo\ntype Record struct { ID string `json:"id"` }\n')
        scan = f.scan()
        self.assertEqual(scan["review_requirements"], {})
        self.assertIn("fixtures/record.go", {change["path"] for change in scan["changes"]})

    def test_actual_completion_rejects_green_checks_without_flagged_evidence(self):
        f = self.fixture
        baseline = guard_support.GO + '\nfunc collect(items []string) { for _, item := range items { _ = item } }\n'
        f.write("service.go", baseline); f.commit(); f.flow.abort("Pin loop baseline")
        f.flow = Workflow(f.root, "missing")
        f.flow.start("Review loop", "HEAD", options={"entry": "review", "profile": "light"}, acceptance=["batch"])
        f.write("service.go", baseline.replace("_ = item", "_ = item + item"))
        self.assertEqual(f.scan()["changes"], [])  # No contract approval obscures the review check.
        f.flow.enter("review"); receipt = runner.run(f.flow, "check", "unit")
        self.assertEqual(receipt["status"], "passed")
        artifact = f.write(".harness/runs/missing/artifacts/review.md", "No findings; behavior evidence omitted")
        report = {"schema_version": 2, "stage": "review", "status": "pass", "summary": "Green checks",
                  "artifacts": [str(artifact)], "findings": [], "checks": [receipt["id"]],
                  "details": {"engineering": engineering_assessment()}}
        with self.assertRaisesRegex(HarnessError, "Missing behavior review evidence"):
            f.flow.complete("review", f.artifact("review.json", report))

    def test_removed_function_can_be_reviewed_from_a_pinned_baseline_extract(self):
        f = self.fixture
        baseline = guard_support.GO + '\nfunc collect(items []string) { for _, item := range items { _ = item } }\n'
        f.write("service.go", baseline); f.commit(); f.flow.abort("Pin removed-loop baseline")
        f.flow = Workflow(f.root, "removed")
        f.flow.start("Review removed helper", "HEAD", options={"entry": "review", "profile": "light"}, acceptance=["removal"])
        f.write("service.go", guard_support.GO)
        scan = f.scan()
        self.assertEqual(scan["review_requirements"]["partial_failure"], [{"path": "service.go", "symbol": "collect"}])
        path = ".harness/runs/removed/artifacts/baseline.go"; f.write(path, baseline)
        source = {"path": path, "line": len(baseline.splitlines()), "symbol": "collect", "role": "consumer",
                  "origin": {"repository": str(f.root), "revision": f.flow.load()["base_sha"], "path": "service.go"}}
        report = {"details": {"behavior_review": {"partial_failure": {
            "status": "not_applicable", "reason": "Unused formatting helper removed; no remaining batch operation",
            "oracle": "Accepted deletion has no batch API outcome", "sources": [source]}}}}
        self.assertEqual(review_evidence.validate(f.flow, f.flow.load(), report, scan), [path])
        source["origin"]["revision"] = "unpinned"
        with self.assertRaisesRegex(HarnessError, "explain every changed function"):
            review_evidence.validate(f.flow, f.flow.load(), report, scan)


if __name__ == "__main__": unittest.main()
