"""Small, deterministic work packets for guided and autonomous agents."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import uuid

from . import git as vcs
from .engine import current, human_gate, stage_order
from .hosts import resolve
from .model import CAPABILITY_STAGES, REPORT_SCHEMA, HarnessError, require, strings
from .storage import atomic_json, file_lock, inside, read_json


def command(workflow, *args) -> list[str]:
    return [sys.executable, str(Path(__file__).resolve().parent.parent / "scripts/harness.py"),
            "--repo", str(workflow.root), "--task", workflow.task, *args]


def packet(workflow, state: dict, summary: dict | None = None, *, with_context=True, code=None, brief=False) -> dict:
    # A single read under the task lock. Never retain a fingerprint across writes or requests.
    stage = current(state)
    current_runs = ([r for r in state["runs"] if r["stage"] == stage and r["epoch"] == state["stages"][stage]["epoch"]]
                    if stage else [])
    latest_runs = {}
    for run in reversed(current_runs):
        latest_runs.setdefault((run["kind"], run["name"], run.get("module")), run)
    latest_checks = {name: run for (kind, name, module), run in latest_runs.items() if kind == "check" and module is None}
    # Brief answers don't expose a code fingerprint. Only live receipt checks need
    # it here. summary() independently validates all completed stages and cases.
    if not brief or any(run["status"] == "passed" for run in latest_checks.values()):
        code = code or vcs.fingerprint(workflow.root)
    summary = workflow.summary(state, code=code) if summary is None else summary
    failed = [run for run in latest_runs.values() if run["status"] == "failed"
              and (run["kind"] != "check" or run["name"] in state["config"]["stage_checks"].get(
                  "review" if run.get("module") else stage, []))]
    with_context = with_context and not brief
    result = work_packet(workflow, state, summary, with_context=with_context, code=code, failed=failed, brief=brief)
    if with_context:
        from .context import references, stage_documents
        result["references"] = stage_documents(state, result)
        if result["action"]["kind"] not in {"finished", "repair_evidence", "inspect_execution"}:
            result["inputs"] = references(workflow, state, module=result.get("module"))
    if state.get("monitor"):
        result["monitor"] = state["monitor"]
    action = result["action"]
    stale = {issue["stage"] for issue in summary["stale"]}
    blockers = list(summary["stale"])
    if action["kind"] in {"approval", "diagnose"}:
        blocked_stage = action.get("stage") or stage
        default = "Approval is pending" if action["kind"] == "approval" else "The current stage failed"
        reason = action.get("reason") or state["stages"][blocked_stage].get("reason") or default
        blockers.append({"stage": blocked_stage, "reason": reason})
    if action["kind"] == "inspect_execution":
        blockers.extend({"stage": run["stage"], "reason": f"{run['name']} is {run['status']}", "receipt": run["id"]}
                        for run in action["runs"][:5])
    failures = [r for r in reversed(state["runs"]) if r["status"] in {"failed", "unresolved"}][:5]
    if not blockers:
        if result.get("module"):
            failed.sort(key=lambda run: run.get("module") != result["module"])
        blockers.extend({"stage": stage, "reason": run.get("error") or f"{run['name']} failed", "receipt": run["id"],
                         **({"module": run["module"]} if run.get("module") else {})} for run in failed[:5])
    evidence = []
    upstream_stale = "configuration" in stale or state["aborted"]
    for name in stage_order(state):
        item = state["stages"][name]
        upstream_stale = upstream_stale or name in stale
        if item.get("report"):
            status = "historical" if upstream_stale else "pending_approval" if item["status"] == "waiting_human" else "current"
            evidence.append({"stage": name, "report": item["report"], "status": status})
    latest_analysis = [r for r in latest_checks.values() if "analysis" in r]
    names = state["config"]["stage_checks"].get(stage, [])
    invalid_checks = {}
    for name, run in latest_checks.items():
        if run["status"] == "passed" and (name in names or "analysis" in run):
            try:
                workflow.check_receipt(state, run, stage, result["fingerprint"])
            except (HarnessError, OSError) as error:
                invalid_checks[name] = {"stage": stage, "reason": str(error)[:500], "receipt": run["id"]}
    next_command = action.get("command") or action.get("completion")
    if action["kind"] == "repair_evidence" and next_command is None:
        next_command = (command(workflow, "sync-config", "--reason", "<intentional change>") if "configuration" in stale
                        else command(workflow, "reopen", blockers[0]["stage"], "--reason", "<verified cause>"))
    elif action["kind"] == "inspect_execution":
        from .runner import needs_reconciliation
        interrupted = next((run for run in action["runs"] if needs_reconciliation(run)), None)
        next_command = (command(workflow, "reconcile-run", interrupted["id"], "--reason", "<observed outcome>")
                        if interrupted else command(workflow, "status"))
    elif action["kind"] in {"implement_task", "submit_module"}:
        if blockers:
            next_command = command(workflow, "verify-plan", "--module", result["module"])
        elif result["assistance"] == "autonomous" and not any(
                r.get("module") == result["module"] for r in current_runs):
            next_command = result["verification_command"]
        # Otherwise finish the actual task/checkpoint or inspect the existing receipts.
        # Inspecting context again cannot establish a pass or justify rerunning checks.
    elif stage in {"review", "integration"} and action["kind"] in {"execute_skill", "diagnose"}:
        invalid_required = [invalid_checks[name] for name in names if name in invalid_checks]
        if blockers or not names:
            next_command = command(workflow, "verify-plan")
        elif invalid_required:
            next_command = command(workflow, "verify", "--fresh")
        elif any(latest_checks.get(name, {}).get("status") != "passed" for name in names):
            next_command = command(workflow, "verify")
        blockers.extend(invalid_required[:5])
    elif action["kind"] != "finished" and next_command is None:
        next_command = command(workflow, "context")
    if brief:
        result["diagnostics"] = {"blockers": blockers}
        preview = brief_preview(result)
        preview.update(branch=state["branch"], repository=state["repository"])
        if stage == "review" and not state.get("review_context"):
            context = {"base_sha": state["base_sha"]}
            if not summary["stale"] and not state["aborted"] and state["stages"]["intake"]["status"] == "done":
                context["acceptance"] = workflow.report_for(state, "intake")["details"]["acceptance"]
            preview["review_context"] = context
        return preview
    result["diagnostics"] = {
        "stage": stage, "blockers": blockers, "evidence": evidence, "next_command": next_command,
        "recent_failures": [{"name": r["name"], "stage": r["stage"], "receipt": r["id"],
                             "error": (r.get("error") or "")[:280], "stderr": r.get("stderr")}
                            for r in failures],
        "static_checks": [{"name": r["name"], "receipt": r["id"], "status": r["status"],
                           "current": (r["status"] == "passed" and r["name"] not in invalid_checks
                                       and "configuration" not in stale and not state["aborted"]),
                           "scope": r.get("scope"),
                           "coverage": r["analysis"]["coverage"], "findings": r["analysis"]["findings"][:10],
                           "findings_count": len(r["analysis"]["findings"])} for r in latest_analysis],
    }
    return result


def intake_template(state):
    """Suggest linked IDs and an unambiguous command binding. Never assert product behavior."""
    from .engineering import AREAS
    from .quality import preview_checks
    cfg = state["config"]
    checks = {name: cfg["checks"][name].get("proof") for name in cfg["stage_checks"].get("review", [])}
    candidates = [name for name, proof in checks.items() if proof in {"runtime", "artifact"}]
    scenario = {"id": "primary", "acceptance": ["AC-1"], "level": "product", "steps": ["result"],
                "executor": "", "proof": "", "environment": "", "procedure": "", "expected": "", "oracle": ""}
    if len(candidates) == 1 and not preview_checks(state):
        name = candidates[0]
        scenario.update(executor="command", check=name, proof=checks[name])
    details = {
        "acceptance": ["AC-1"], "modules": [{"id": "core", "acceptance": ["AC-1"]}],
        "tasks": {"core": [{"id": "implement", "acceptance": ["AC-1"], "summary": "", "verification": ""}]},
        "feasibility": {"assessment": "", "risks": None},
        "engineering": {area: {"reason": "", "checks": []} for area in AREAS},
        "journey": {"entry": "", "terminal_outcome": "",
                    "steps": [{"id": "result", "acceptance": ["AC-1"], "outcome": "", "proof": ""}]},
        "scenarios": [scenario],
    }
    enabled = state["workflow"]["enabled"]
    if not enabled["design"]:
        details["approach"] = ""
    if not enabled["test_design"]:
        details["verification"] = ""
    if state.get("observation"):
        details["observation_fields"] = {}
    return {"status": "pass", "summary": "", "artifacts": [], "findings": [], "details": details}


def work_packet(workflow, state: dict, summary: dict, *, with_context: bool, code: str | None, failed: list,
                brief=False) -> dict:
    from .cli import skill_for
    stage = current(state)
    result = {"task": workflow.task, "goal": state["goal"], "repository": str(workflow.root),
              "head": None if brief else vcs.head(workflow.root), "fingerprint": code,
              "initial_dirty": state["initial_dirty"], "assistance": state["workflow"]["assistance"],
              "execution": resolve(state["config"]["host"], state["workflow"]["assistance"]),
              "status": summary["status"], "stage": stage, "inputs": [],
              "test_progress": summary["test_progress"],
              "quality": "Only current code-bound check receipts and accepted artifacts satisfy completion"}
    result["history_command"] = command(workflow, "context", "--all")
    if state.get("review_context"):
        result["review_context"] = state["review_context"]
    if "decision_template" in summary:
        result["decision_template"] = summary["decision_template"]
    if state["aborted"]:
        result["action"] = {"kind": "finished"}
        return result
    unresolved = [r for r in state["runs"] if r["status"] in {"running", "unresolved"}]
    if unresolved:
        result["action"] = {"kind": "inspect_execution", "runs": unresolved}
        return result
    if summary["stale"]:
        result["action"] = {"kind": "repair_evidence", "problems": summary["stale"]}
        if (not brief and stage in {"review", "integration"}
                and all(p["stage"] in {"review", "integration"} for p in summary["stale"])
                and not workflow.stale(state, recover_checks=True, code=code)):
            result["action"]["command"] = command(workflow, "verify", "--fresh")
        return result
    if state.get("mr") and state["stages"]["push"]["status"] == "done":
        result["remote_ci"] = {"status": "readback_required", "refresh": command(workflow, "mr-status")}
    if not stage:
        result["action"] = {"kind": "finished"}
        return result
    if state["stages"][stage]["status"] in {"waiting_human", "failed"}:
        result["action"] = {"kind": "approval" if state["stages"][stage]["status"] == "waiting_human" else "diagnose",
                            "stage": stage, "details": state["stages"][stage]}
        return result
    base = Path(__file__).resolve().parent.parent
    result["skill"] = str(base / "skills" / skill_for(stage) / "SKILL.md")
    result["checks"] = state["config"]["stage_checks"].get(stage, [])
    if stage == "intake" and state["workflow"]["profile"] == "codex" and with_context:
        result["result_template"] = intake_template(state)
    if not brief and stage in {"intake", "review"}:
        from .engineering import AREAS
        config = state["config"]
        names = config["stage_checks"].get("review", [])
        checks = {name: config["checks"][name] for name in names}
        result["engineering"] = {"areas": list(AREAS),
                                 "eligible_regressions": [name for name, check in checks.items()
                                                          if check.get("proof") not in {"static", "build"}],
                                 "measured_areas": {name: sorted({bound["area"] for bound in check.get(
                                     "budget", {}).get("metrics", {}).values()}) for name, check in checks.items()
                                     if check.get("budget")},
                                 "instruction": "Supply details.engineering with reason and final-review checks per area. minimal_change.checks requires a regression. Other empty checks need an inapplicability reason. Applicable resource areas need measured budgets. Review can reuse an unchanged intake assessment."}
        if state.get("observation"):
            result["engineering"]["instruction"] += (
                " Observation only: map details.observation_fields to source and missing behavior at intake"
                " or standalone review. Compare results with the base including sink failure and timeout."
                " Measure business_io_delta (io min=max=0). See references/review-scope.md.")
    if stage == "review" and with_context:
        from . import review_scope
        scope = review_scope.inventory(workflow.root, state)
        result["review_scope"] = {"id": scope["id"], "base_sha": scope["base_sha"],
                                  "changed": scope["changed"], "unscanned_count": scope["unscanned_count"],
                                  "required": list(scope["items"])[:20], "command": command(workflow, "review-scope")}
        if state.get("mr"):
            result["mr"] = state["mr"]
    if stage in {"review", "integration"}:
        result["verification_command"] = command(workflow, "verify")
    if not brief and stage == "review" and state["workflow"]["target"] != "local":
        result["review_preparation"] = {
            "commit_before_verification": True, "dirty": not vcs.clean(workflow.root),
            "instruction": "Inspect and fix the diff, then commit only the intended changes before final verification and the review report. A later commit invalidates that evidence."}
    for slot, mapped in CAPABILITY_STAGES.items():
        if mapped == stage and with_context:
            from .capabilities import selection
            result["professional_method"] = {"slot": slot, **selection(workflow, state, slot)}
            if slot == "recon":
                bound = state["workflow"]["capabilities"][slot] not in {"auto", "builtin"}
                prepared = slot in state["stages"][stage].get("capabilities", {})
                result["professional_method"]["required"] = bound or prepared
    completion = (command(workflow, "plan", "--tasks", "<tasks.json>") if stage == "plan" else
                  command(workflow, "submit", "--result", "<result.json>", "--next"))
    if stage == "implement":
        wave = state["waves"][state["wave_index"]] if state["wave_index"] < len(state["waves"]) else []
        active = [mid for mid in wave if state["modules"][mid]["status"] in {"running", "awaiting_host"}]
        pending = [mid for mid in wave if state["modules"][mid]["status"] == "pending"]
        if len(active) > 1 and failed:
            # Keep the next task, its design inputs and the suggested check on the same module.
            needs_repair = {run.get("module") for run in failed}
            active.sort(key=lambda mid: mid not in needs_repair)
        candidates = active + pending
        result["ready_modules"] = candidates if result["execution"]["delegation"] == "native" else candidates[:1]
        if not candidates:
            if not wave:
                result["action"] = {"kind": "submit_stage", "completion": completion}
                return result
            from .worktrees import check_merge_ready
            try:
                check_merge_ready(workflow, state, wave)
                result["action"] = {"kind": "merge_wave", "command": command(workflow, "merge-wave")}
            except HarnessError as error:
                result["action"] = {"kind": "diagnose", "stage": stage, "wave": wave, "reason": str(error),
                                    "instruction": "Inspect git status and module evidence. Preserve existing work. "
                                                   "Resolve the problem before requesting next again."}
            return result
        mid = candidates[0]
        module = state["modules"][mid]
        tasks = workflow.report_for(state, "plan")["details"]["tasks"][mid]
        done = {c["task"] for c in module.get("checkpoints", [])}
        remaining = [t for t in tasks if t["id"] not in done]
        result["module"] = mid
        result["worktree"] = module.get("worktree")
        result["acceptance"] = module["acceptance"]
        result["tasks"] = remaining[:1] if result["assistance"] == "guided" else remaining
        if result["assistance"] == "guided":
            result["check_commands"] = [command(workflow, "run-check", name, "--module", mid)
                                        for name in state["config"]["stage_checks"].get("review", [])]
        result["verification_command"] = command(workflow, "verify", "--module", mid)
        if module["status"] == "pending":
            action = {"kind": "prepare_module", "command": command(workflow, "prepare-module", mid)}
        elif module["status"] == "awaiting_host":
            action = {"kind": "host_worktree", "request": module["request"]}
        else:
            action = {"kind": "implement_task" if remaining else "submit_module",
                      "instruction": ("Implement the next task, run a focused check, and record its checkpoint with actual artifacts"
                                      if remaining and result["assistance"] == "guided" else
                                      "Complete the related tasks together, verify the final module once, and submit actual task coverage and artifacts")}
        if state["execution_mode"] == "worktree" and module["status"] in {"pending", "awaiting_host"}:
            from .branches import approved
            if not approved(state, module=mid):
                action = {"kind": "approval", "scope": "branch", "module": mid,
                          "instruction": "Default to the current checkout. A separate development worktree needs explicit user consent.",
                          "command": command(workflow, "authorize-branch", "--module", mid,
                                             "--actor", "user", "--note", "<actual user approval>")}
        if action["kind"] == "implement_task" and local_module(state):
            action["verify_and_finish"] = command(workflow, "submit-module", mid, "--result",
                                                   "<module.json>", "--verify-and-finish")
        result["action"] = action
    else:
        result["action"] = {"kind": "execute_skill", "completion": completion}
    return result


def local_module(state):
    policy = state["workflow"]
    return (policy["profile"] == "codex" and policy["assistance"] == "autonomous" and
            policy["target"] == "local" and state.get("execution_mode") == "checkout" and
            len(state["modules"]) == 1)


def advance(workflow, *, prepare=False) -> dict:
    with file_lock(workflow.lock_path):
        state = workflow.load(active=False, config_check=False)
        stage = current(state)
        if not stage or state["aborted"] or state["stages"][stage]["status"] != "pending":
            return packet(workflow, state)
        # Check freshness before a transition, but build only the packet the caller will use.
        code = vcs.fingerprint(workflow.root)
        summary = workflow.summary(state, code=code)
        if summary["stale"] or any(run["status"] in {"running", "unresolved"} for run in state["runs"]):
            return packet(workflow, state, summary, code=code)
    # Codex authors one decision packet. The core materializes its accepted plan;
    # it does not invent tasks, skip an approval, or re-author design documents.
    if state["workflow"]["profile"] == "codex":
        if stage == "plan":
            intake = workflow.report_for(state, "intake")
            target = workflow.directory / "artifacts" / f"tasks-{uuid.uuid4().hex[:12]}.json"
            atomic_json(target, intake["details"]["tasks"])
            workflow.plan(str(target))
            return advance(workflow, prepare=prepare)
        if stage == "design_approval" and not state["workflow"]["enabled"]["design"]:
            intake = workflow.report_for(state, "intake")
            target = workflow.directory / "artifacts" / f"decision-{uuid.uuid4().hex[:12]}.json"
            details = intake["details"]
            atomic_json(target, {"status": "pass", "summary": "Review the concrete Codex feasibility, design, test and task packet",
                                 "artifacts": intake["artifacts"], "findings": [],
                                 "details": {"design_changes": details["design_changes"]} if "design_changes" in details else {}})
            submit(workflow, str(target))
            return advance(workflow)
    workflow.enter(stage)
    if prepare and stage == "implement" and local_module(state):
        from .worktrees import prepare as prepare_module
        prepare_module(workflow, next(iter(state["modules"])), checkout_only=True)
    with file_lock(workflow.lock_path):
        return packet(workflow, workflow.load())


def submit(workflow, source: str) -> dict:
    """Build the machine envelope and select real receipts; semantic findings remain explicit."""
    raw = read_json(inside(workflow.root, source))
    require("schema_version" not in raw and "stage" not in raw,
            "Submit a result body, without a schema_version or stage envelope")
    with file_lock(workflow.lock_path):
        state = workflow.load()
        stage = current(state)
        require(stage is not None, "Task is already complete")
        running = state["stages"][stage]["status"] == "running"
        if running:
            # The caller already entered this stage. Keep enter's freshness check,
            # without constructing and discarding another full status summary.
            workflow.consistent(state)
    if not running:
        workflow.enter(stage)
    with file_lock(workflow.lock_path):
        state = workflow.load()
        require(current(state) == stage, "Task advanced during submission")
        report = {"schema_version": REPORT_SCHEMA, "stage": stage, **raw}
        code = vcs.fingerprint(workflow.root)
        eligible = [r for r in state["runs"] if r["stage"] == stage and
                    r["epoch"] == state["stages"][stage]["epoch"] and r["status"] == "passed" and
                    r["fingerprint"] == code and r["config_hash"] == state["execution_hash"] and r.get("module") is None]
        if stage in {"review", "integration"} and "checks" not in report:
            # Older passing receipts can have expired reuse inputs. Keep only the
            # newest candidate for each command; core validation still rejects failures.
            latest_checks = {r["name"]: r["id"] for r in eligible if r["kind"] == "check"}
            report["checks"] = list(latest_checks.values())
        if stage == "review":
            from .review_findings import merge_report
            ids = strings(report["checks"], "report.checks", empty=True)
            report["findings"], analysis = merge_report(workflow, state, report, [r for r in eligible if r["kind"] == "check" and r["id"] in ids])
            details = report.setdefault("details", {})
            require(isinstance(details, dict), "report.details must be an object")
            details["review_analysis"] = analysis
        adapters = [r for r in eligible if r["kind"] == "adapter"]
        if adapters and "adapter_run" not in report:
            report["adapter_run"] = adapters[-1]["id"]
        target = workflow.directory / "artifacts" / f"{stage}-{state['stages'][stage]['epoch']}-{uuid.uuid4().hex[:12]}-report.json"
        atomic_json(target, report)
        approval = human_gate(state, stage, report)
    return workflow.complete(stage, str(target), request_approval=approval)


def submit_batch(workflow, source: str) -> dict:
    require(workflow.load()["workflow"]["assistance"] == "autonomous", "Batch submission requires autonomous assistance")
    from .model import strings
    sources = strings(read_json(inside(workflow.root, source)).get("results"), "batch.results")
    require(len(sources) <= 16, "Batch is bounded to 16 results")
    results = []
    for source in sources:
        results.append(submit(workflow, source))
        if results[-1]["status"] == "waiting_human":
            break
    return {"status": results[-1]["status"], "submitted": len(results), "remaining": sources[len(results):], "results": results}


def handoff(workflow, output: str) -> dict:
    with file_lock(workflow.lock_path):
        data = packet(workflow, workflow.load(active=False, config_check=False))
        target = inside(workflow.root, output)
        require(not target.exists(), "Choose a new handoff output path")
        atomic_json(target, data)
    return {"output": str(target), "instruction": "This exports Harness project evidence, not the Codex chat. Resume or move the chat with Codex's native tools; run next in the owning checkout to revalidate."}


def brief_preview(data):
    fields = ("task", "goal", "stage", "status", "skill", "module", "worktree", "acceptance", "review_context")
    result = {**{key: data[key] for key in fields if key in data}, "read_only": True,
              "action": data["action"]["kind"], "blockers": data["diagnostics"]["blockers"]}
    if "tasks" in data:
        tasks = data["tasks"]
        result["tasks"] = []
        for task in tasks[:5]:
            item = {k: task[k] for k in ("id", "summary", "verification", "acceptance") if k in task}
            if len(json.dumps(item, ensure_ascii=False).encode()) > 1024:
                break
            result["tasks"].append(item)
        if len(tasks) > len(result["tasks"]):
            result["tasks_omitted"] = len(tasks) - len(result["tasks"])
            result["more"] = "status --packet"
    return result


def inspect(workflow, *, full_packet=False, brief=False, require_active=False) -> dict:
    def render(state):
        if require_active:
            require(not state["aborted"] and current(state), "Selected task is no longer active")
        if full_packet:
            return {**packet(workflow, state), "read_only": True}
        if brief:
            return packet(workflow, state, brief=True)
        code = vcs.fingerprint(workflow.root)
        summary = workflow.summary(state, code=code)
        data = packet(workflow, state, summary, with_context=False, code=code)
        return {**summary, "diagnostics": data["diagnostics"], "action": data["action"]}

    return workflow.read_status(render)
