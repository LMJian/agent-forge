"""Stage-specific references with content IDs; acknowledging reads never validates work."""
from pathlib import Path

from .engine import current, stage_order
from .model import digest, require
from .storage import file_lock


DEPENDENCIES = {
    "intake": (), "design": ("intake",), "design_audit": ("intake", "design"),
    "test_design": ("intake", "design", "design_audit"), "design_approval": ("intake", "design", "design_audit", "test_design"),
    "interfaces": ("intake", "design", "test_design"), "plan": ("intake", "design", "test_design", "interfaces"),
    "implement": ("intake", "plan", "design", "test_design", "interfaces"),
    "review": ("intake", "plan", "design", "test_design", "implement"),
    "integration": ("intake", "test_design", "review", "push"),
    "push": ("review", "integration"), "pr": ("intake", "review", "integration", "push"),
    "monitor": ("pr",), "release": ("review", "integration", "monitor"),
    "deploy": ("release", "push", "pr"), "knowledge": ("intake", "design", "review", "integration", "deploy"),
}


def stage_documents(state, packet):
    """Extra reading for the current action. The stage Skill owns the ordinary path."""
    root = Path(__file__).resolve().parent.parent
    stage, action = packet["stage"], packet["action"]
    policy = state["workflow"]
    refs = root / "references"
    runtime = root / "skills/flow/references/runtime.md"
    if action["kind"] == "finished":
        return []
    if action["kind"] in {"repair_evidence", "inspect_execution", "diagnose"}:
        return [str(runtime)]
    if action["kind"] == "approval":
        if action.get("scope") == "branch":
            return [str(refs / "branch-consent.md")]
        return [str(refs / "design-changes.md" if stage == "design_approval" else runtime)]
    paths = []
    if stage in {"intake", "review"}:
        scope = packet.get("review_scope", {})
        if state.get("observation") or state.get("mr") or scope.get("required") or scope.get("unscanned_count"):
            paths.append(refs / "review-scope.md")
        if policy["domain"] in {"frontend", "mixed"}:
            paths.append(refs / "ui-review.md")
        config = state["config"]
        if any("budget" in config["checks"][name] for name in config["stage_checks"].get("review", [])):
            paths.append(refs / "engineering-budgets.md")
    if stage in {"design", "design_audit", "design_approval", "interfaces"} or (
            stage == "intake" and policy["enabled"]["design_approval"]):
        paths.append(refs / "design-changes.md")
    method = packet.get("professional_method")
    if method and method["provider"] != "builtin" and not (method["slot"] == "recon" and method["requested"] == "auto"):
        paths.append(refs / "capabilities.md")
    if policy["profile"] == "codex" and stage in {"intake", "review", "integration"}:
        from .quality import preview_checks
        progress = packet.get("test_progress") or {}
        if (preview_checks(state) or progress.get("human_remaining") or
                any(case["executor"] != "command" for case in progress.get("cases", []))):
            paths.append(refs / "codex-workflow.md")
    return [str(path) for path in paths]


def references(workflow, state, *, all_inputs=False, module=None):
    stage = current(state)
    wanted = set(DEPENDENCIES.get(stage, ()))
    result = []
    intake_tasks = None
    for name in stage_order(state):
        item = state["stages"][name]
        if not item.get("report") or not (all_inputs or name in wanted):
            continue
        report = workflow.report_for(state, name)
        if not all_inputs and state["workflow"]["profile"] == "codex" and len(state["modules"]) == 1:
            if name == "intake":
                intake_tasks = report["details"].get("tasks")
            if name == "plan" and intake_tasks and report["details"]["tasks"] == intake_tasks:
                # One module has no wave ordering to explain. A revised plan stays visible.
                continue
        artifacts = report["artifacts"]
        if name == "design" and module is not None:
            designs = report.get("details", {}).get("designs", {})
            artifacts = [designs[module]] if module in designs else artifacts
        # Current bytes still undergo normal stale checks; this ID describes accepted evidence.
        content_id = digest({"epoch": item["epoch"], "evidence": item.get("evidence", []), "artifacts": artifacts})
        previous = state.get("context_reads", {}).get(name)
        result.append({"stage": name, "report": item["report"], "artifacts": artifacts,
                       "content_id": content_id, "read_status": "unchanged" if previous == content_id else
                       ("changed" if previous else "unread")})
    return result


def acknowledge(workflow, content_id):
    with file_lock(workflow.lock_path):
        state = workflow.load()
        workflow.consistent(state)
        # Include module-filtered design references as well as the complete history view.
        candidates = references(workflow, state, all_inputs=True)
        for module in state["modules"]:
            candidates.extend(references(workflow, state, module=module))
        item = next((r for r in candidates if r["content_id"] == content_id), None)
        require(item, "Unknown or changed context ID; read the current reference before acknowledging it")
        state.setdefault("context_reads", {})[item["stage"]] = content_id
        workflow.save(state, "context_read", stage=item["stage"], content_id=content_id)
        return {"stage": item["stage"], "read_status": "unchanged", "content_id": content_id}
