"""One bounded sequential check batch, with explicit deterministic evidence reuse."""
from . import runner
from .engine import current
from .model import HarnessError, require
from .reuse import reuse, validate_source


def ordered_checks(state, module=None):
    stage = current(state)
    names = state["config"]["stage_checks"].get("review" if module else stage, [])
    tiers = {"critical": 0, "regression": 1, "packaging": 2}
    return sorted(names, key=lambda n: tiers[state["config"]["checks"][n].get("tier", "regression")])


def candidate(workflow, state, name, module=None):
    if not state["config"]["checks"][name].get("reuse"):
        return None, "No deterministic reuse policy"
    reason = "No original successful execution"
    inputs_cache = {}
    for source in reversed(state["runs"]):
        if source["kind"] != "check" or source["name"] != name or source["status"] != "passed" or source.get("reused_from"):
            continue
        try:
            validate_source(workflow, state, name, source["id"], module=module, inputs_cache=inputs_cache)
            return source, "Identical declared inputs and unexpired evidence"
        except HarnessError as error:
            reason = str(error)
    return None, reason


def plan(workflow, module=None):
    state = workflow.load()
    stage = current(state)
    require(stage in {"implement", "review", "integration"}, "Plan verification during implementation or final verification")
    require((module is not None) == (stage == "implement"), "Implementation needs --module")
    from .quality import cases, progress
    definitions = cases(workflow, state)
    checks = []
    snapshot = None
    cwd = workflow.root
    if module and state["modules"].get(module, {}).get("worktree"):
        from pathlib import Path
        cwd = Path(state["modules"][module]["worktree"])
    for name in ordered_checks(state, module):
        spec = state["config"]["checks"][name]
        previous = next((r for r in reversed(state["runs"]) if r["kind"] == "check" and r["name"] == name and not r.get("reused_from")), None)
        source, reason = candidate(workflow, state, name, module)
        checks.append({"name": name, "tier": spec.get("tier", "regression"), "proof": spec.get("proof", "component"),
                       "budget": spec.get("budget"),
                       "cases": [c["id"] for c in definitions if c.get("check") == name],
                       "reuse_from": source["id"] if source else None, "reuse_reason": reason,
                       "estimated_seconds": 0 if source else previous.get("duration_seconds") if previous else None})
        if "scope" in spec:
            from .check_scope import collect, select
            if module and not state["modules"].get(module, {}).get("worktree"):
                checks[-1]["scope"] = {"mode": "pending", "reason": "Prepare the module checkout first"}
            else:
                if snapshot is None:
                    snapshot = collect(cwd, state["base_sha"])
                checks[-1]["scope"] = select(cwd, state["base_sha"], spec["scope"], snapshot=snapshot)
    return {"checks": checks, "estimated_seconds": round(sum(c["estimated_seconds"] or 0 for c in checks), 3),
            "unknown_durations": sum(c["estimated_seconds"] is None for c in checks),
            "estimate_basis": "Last actual command durations; excludes unknown checks and manual/device work",
            "test_progress": progress(workflow, state)}


def verify(workflow, module=None, fresh=False):
    state = workflow.load()
    stage = current(state)
    require(stage in {"implement", "review", "integration"}, "Verify during implementation or final verification")
    entered = workflow.enter(stage, recover_checks=module is None)
    # Recovery requires a real execution. Reuse and delivery still enforce strict consistency.
    fresh = fresh or entered["status"] == "stale"
    require((module is not None) == (stage == "implement"), "Implementation needs --module; final verification uses the owning checkout")
    names = ordered_checks(state, module)
    require(names, "Configure real verification commands first")
    results = []
    missing_cases = []
    for name in names:
        receipt = None
        state = workflow.load()
        # Only an explicitly declared deterministic local check can avoid execution.
        # Keep original logs/timestamps; native/device/network checks execute freshly.
        if not fresh:
            source, _ = candidate(workflow, state, name, module)
            if source:
                receipt = reuse(workflow, name, source["id"], module=module)
        if receipt is None:
            receipt = runner.run(workflow, "check", name, module=module)
        results.append({"name": name, "id": receipt["id"], "status": receipt["status"],
                        "error": receipt.get("error"),
                        "reused_from": receipt.get("reused_from")})
        if "scope" in receipt:
            results[-1]["scope"] = receipt["scope"]
        if "analysis" in receipt:
            results[-1]["analysis"] = {"coverage": receipt["analysis"]["coverage"],
                                       "findings_count": len(receipt["analysis"]["findings"])}
        if module is None and receipt["status"] in {"passed", "failed"}:
            from .quality import cases, record_bodies
            from .review_scope import executed
            bodies = []
            for case in cases(workflow, state):
                if case["executor"] != "command" or case["check"] != name:
                    continue
                status = receipt["status"]
                observed = "Configured acceptance command failed"
                if status == "passed":
                    if not state.get("review_context", {}).get("plan"):
                        observed = "Configured acceptance command passed: " + case["expected"]
                    elif executed(workflow.root, [receipt], case["marker"]):
                        observed = f"Assertion {case['marker']} passed in the {case['environment']} check"
                    else:
                        status = "blocked"
                        missing_cases.append(case["id"])
                        observed = f"No passing assertion for {case['marker']} in the check output"
                bodies.append({"case": case["id"], "status": status, "check": receipt["id"],
                               "summary": observed, "observed": observed, "environment": case["environment"],
                               "artifacts": [e["path"] for e in receipt["evidence"]]})
            if bodies:
                record_bodies(workflow, bodies)
        if receipt["status"] != "passed":
            return {"status": receipt["status"], "checks": results, "remaining": names[len(results):]}
    return {"status": "blocked" if missing_cases else "passed", "checks": results, "remaining": [],
            **({"missing_cases": missing_cases} if missing_cases else {}),
            "executed": sum(r["reused_from"] is None for r in results),
            "reused": sum(r["reused_from"] is not None for r in results)}
