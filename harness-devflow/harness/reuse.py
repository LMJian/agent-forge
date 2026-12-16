"""Opt-in reuse of deterministic local checks; never reuse external actions or reviews."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import uuid

from . import git as vcs
from .engine import current
from .hosts import resolve
from .model import HarnessError, digest, require, now
from .storage import file_lock, inside, verify_snapshots


# Git, the hook shell and macOS xcrun rewrite these when launching pre-push.
# Carry only the affected variables for this subprocess, never in a receipt.
PUSH_VARS = ("PATH", "PWD", "OLDPWD", "SHLVL", "_", "GIT_PREFIX", "GIT_EXEC_PATH", "GIT_DIR",
             "SDKROOT", "CPATH", "LIBRARY_PATH", "MANPATH")


def check_environment():
    environment = {k: v for k, v in os.environ.items() if not k.startswith("HARNESS_")}
    if os.getenv("HARNESS_STAGE") == "push" and "HARNESS_PUSH_ENV" in os.environ and "GIT_EXEC_PATH" in os.environ:
        original = json.loads(os.environ["HARNESS_PUSH_ENV"])
        for key in PUSH_VARS:
            if key in original:
                environment[key] = original[key]
            else:
                environment.pop(key, None)
    return environment


def inputs(workflow, state: dict, spec: dict, cwd: Path, *, scope=None) -> dict | None:
    policy = spec.get("reuse")
    if policy is None:
        return None
    require(resolve(state["config"]["host"], state["workflow"]["assistance"])["command"] == "builtin",
            "Reusable checks require builtin local execution; native environments need fresh checks")
    executable = spec["argv"][0].replace("{repo}", str(workflow.root)).replace(
        "{plugin_root}", str(Path(__file__).resolve().parent.parent))
    environment = check_environment()
    resolved = (cwd / executable).resolve() if "/" in executable else shutil.which(executable, path=environment.get("PATH"))
    require(resolved and Path(resolved).is_file(), "Cannot fingerprint check executable")
    files = []
    for name in policy["context_files"]:
        path = inside(cwd, name)
        require(path.is_file(), f"Declared reusable check input is missing: {name}")
        files.append({"path": name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    # Hash environment values; never persist secrets themselves. Harness-generated
    # variables are excluded only under the explicitly declared deterministic policy.
    result = {"version": 1, "content": vcs.content_fingerprint(cwd), "cwd": str(cwd),
            "executable": str(Path(resolved).resolve()),
            "executable_sha256": hashlib.sha256(Path(resolved).read_bytes()).hexdigest(),
            "platform": platform.platform(), "environment": digest(environment),
            "context_files": files, "command": digest(spec), "config": state["execution_hash"]}
    if "scope" in spec:
        from .check_scope import select
        result["scope"] = scope if scope is not None else select(cwd, state["base_sha"], spec["scope"])
    return result


def validate_source(workflow, state, name, source_id, module=None, *, inputs_cache=None):
    """Read-only eligibility; execution repeats this check under the task lock."""
    stage = current(state)
    require(stage in {"implement", "review", "integration"}, "Reuse requires implementation or final verification")
    require((module is not None) == (stage == "implement"), "Implementation reuse needs its module")
    if module is not None:
        item = state["modules"].get(module, {})
        require(item.get("status") == "running" and item.get("worktree") == str(workflow.root),
                "Module reuse requires the same running owning checkout")
    names = state["config"]["stage_checks"].get("review" if module else stage, [])
    require(name in names, "Check is not assigned to this stage")
    spec = state["config"]["checks"][name]
    cross_stage = spec.get("reuse", {}).get("across_stages", False)
    require(stage != "integration" or cross_stage, "Integration reuse requires explicit across_stages policy")
    source = next((r for r in state["runs"] if r["id"] == source_id), None)
    allowed = source and ((module is not None and source["stage"] == "implement" and source.get("module") == module) or
                         (module is None and ((source["stage"] == "review" and source.get("module") is None) or
                          (cross_stage and source["stage"] in {"implement", "review", "integration"}))))
    require(allowed and source["kind"] == "check" and source["name"] == name and
            source["status"] == "passed" and source["cwd"] == str(workflow.root),
            "Reuse requires a successful review check or eligible module check from this task and checkout")
    require(not source.get("reused_from"), "Select the original executed check, not a reused receipt")
    require(source.get("reuse_inputs"), "This check was not executed with an explicit reuse policy")
    validate_receipt(workflow, state, source, inputs_cache=inputs_cache)
    verify_snapshots(workflow.root, source["evidence"])
    return source


def reuse(workflow, name: str, source_id: str, module=None) -> dict:
    with file_lock(workflow.lock_path):
        state = workflow.load()
        workflow.consistent(state)
        stage = current(state)
        require(stage in {"implement", "review", "integration"} and state["stages"][stage]["status"] == "running",
                "Reuse requires a running local implementation, review or integration stage")
        require(not any(r["status"] in {"running", "unresolved"} for r in state["runs"]),
                "Resolve in-flight commands before reusing checks")
        source = validate_source(workflow, state, name, source_id, module=module)
        receipt = {**source, "id": uuid.uuid4().hex, "stage": stage, "module": module,
                   "epoch": state["stages"][stage]["epoch"],
                   "fingerprint": vcs.fingerprint(workflow.root), "head": vcs.head(workflow.root),
                   "reused_from": source_id, "reused_at": now()}
        # Keep original started_at, finished_at, logs and duration: reuse is not execution.
        state["runs"].append(receipt)
        workflow.save(state, "check_reused", run_id=receipt["id"], source_id=source_id)
        return receipt


def validate_receipt(workflow, state, receipt, *, inputs_cache=None, finalized=False, retry_stage=None):
    """Apply the same freshness rules at checkpoints, completion and delivery."""
    spec = state["config"]["checks"][receipt["name"]]
    if "budget" in spec:
        require(receipt.get("budget", {}).get("status") == "passed", "Check lacks successful engineering budget evidence")
        verify_snapshots(Path(receipt["cwd"]), receipt["budget_inputs"])
    cross_stage = bool(receipt.get("reuse_inputs")) and spec.get("reuse", {}).get("across_stages", False)
    later = [r for r in state["runs"][state["runs"].index(receipt) + 1:]
             if r["kind"] == "check" and r["name"] == receipt["name"] and r["cwd"] == receipt["cwd"]]
    same_scope = (receipt["stage"], receipt.get("module"))
    recovery = {}
    retry_failures = set()
    for run in reversed(later):
        scope = (run["stage"], run.get("module"))
        if finalized and cross_stage and scope != same_scope and run["status"] == "passed" and not run.get("reused_from"):
            keys = ("reuse_inputs", "fingerprint", "config_hash", "budget_inputs")
            if all(run.get(key) == receipt.get(key) for key in keys):
                recovery.setdefault(scope, run)
        if run["status"] != "failed" or not (cross_stage or scope == same_scope):
            continue
        if scope in recovery:
            verify_snapshots(workflow.root, recovery[scope]["evidence"])
            continue
        if finalized and scope != same_scope and scope == (retry_stage, None):
            retry_failures.add(run["id"])
            continue
        raise HarnessError("A newer failed check supersedes this result; execute a fresh check")
    if not receipt.get("reuse_inputs"):
        if "scope" in spec:
            from .check_scope import select
            require(receipt.get("scope") == select(Path(receipt["cwd"]), state["base_sha"], spec["scope"]),
                    "Check scope changed after execution")
        return retry_failures
    require(spec.get("reuse"), "Check reuse policy changed; execute a fresh check")
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(receipt["finished_at"])).total_seconds()
    require(0 <= age <= min(spec["reuse"]["max_age_seconds"], state["config"]["review_max_age_seconds"]),
            "Reusable check evidence expired")
    key = (receipt["name"], receipt["cwd"])
    if inputs_cache is None:
        current_inputs = inputs(workflow, state, spec, Path(receipt["cwd"]))
    else:
        # A read-only candidate search may share inputs. Execution always validates
        # afresh under its lock; this cache never leaves the current search.
        if key not in inputs_cache:
            inputs_cache[key] = inputs(workflow, state, spec, Path(receipt["cwd"]))
        current_inputs = inputs_cache[key]
    require(current_inputs == receipt["reuse_inputs"], "Check inputs or environment changed after execution")
    return retry_failures
