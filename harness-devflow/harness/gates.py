"""Optional Git gate. Installation is explicit and never replaces an existing hook."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import sys
from datetime import datetime, timezone

from . import git as vcs
from .engine import Workflow
from .model import require
from .storage import inside, read_json


# Git, the hook shell and macOS xcrun rewrite these when launching pre-push.
PUSH_VARS = ("PATH", "PWD", "OLDPWD", "SHLVL", "_", "GIT_PREFIX", "GIT_EXEC_PATH", "GIT_DIR",
             "SDKROOT", "CPATH", "LIBRARY_PATH", "MANPATH")


def gate(workflow: Workflow) -> dict:
    state = workflow.load()
    workflow.consistent(state)
    from .design_guard import enforce
    drift = enforce(workflow, state)
    require(state["stages"]["review"]["status"] == "done", "A completed review is required before push")
    from .review_evidence import validate
    validate(workflow, state, workflow.report_for(state, "review"), drift)
    elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(state["stages"]["review"]["ended_at"])).total_seconds()
    require(elapsed <= state["config"]["review_max_age_seconds"], "Review expired; rerun review before pushing")
    require(vcs.clean(workflow.root), "Working tree changed after review")
    require(state["stages"]["review"]["head"] == vcs.head(workflow.root), "Review does not match HEAD")
    return {"status": "pass", "task": workflow.task, "head": vcs.head(workflow.root)}


def check_push(root: Path, lines: str) -> dict:
    branch = vcs.branch(root)
    sha = vcs.head(root)
    candidates = []
    for path in inside(root, ".harness/runs").glob("*/state.json"):
        state = read_json(inside(root, path))
        if state.get("branch") == branch and not state.get("aborted"):
            candidates.append(state)
    for line in lines.splitlines():
        fields = line.split()
        require(len(fields) == 4, "Malformed Git pre-push input")
        local_ref, local_sha, remote_ref, _ = fields
        if set(local_sha) == {"0"}:
            continue  # Deletion has no new code to verify.
        require(remote_ref.startswith("refs/heads/"), "This gate supports branch pushes only; release tags need a separate policy")
        branch_ref = f"refs/heads/{branch}"
        pinned = local_ref in (sha, sha + "^{commit}") and remote_ref == branch_ref
        require(branch and (local_ref == branch_ref or pinned) and local_sha == sha,
                "Push the reviewed current branch at HEAD; switch checkout to review another ref")
        matching = [s for s in candidates if s["stages"]["review"].get("head") == sha and
                    s["stages"]["review"]["status"] == "done"]
        require(matching, f"No review for pushed branch {branch} at {sha}")
        selected = max(matching, key=lambda s: s["updated_at"])
        if selected.get("mr"):
            require(remote_ref == "refs/heads/" + selected["mr"]["source"] and fields[3] == selected["mr"]["head"],
                    "Push must update the reviewed MR branch and previous SHA")
        workflow = Workflow(root, selected["task"])
        # Only a hook for this exact in-flight push inherits its caller's environment.
        request = os.getenv("HARNESS_REQUEST")
        if os.getenv("HARNESS_PUSH_ENV") and any(
                r["stage"] == "push" and r["status"] == "running" and r["provider"] == "builtin"
                and request == str(workflow.directory / "commands" / r["id"] / "request.json")
                for r in selected["runs"]):
            original = json.loads(os.environ["HARNESS_PUSH_ENV"])
            workflow.check_env = {k: v for k, v in os.environ.items() if k not in PUSH_VARS}
            workflow.check_env.update({k: original[k] for k in PUSH_VARS if k in original})
        gate(workflow)
    return {"status": "pass"}


def install(root: Path, plugin_root: Path) -> dict:
    require(not vcs.git(root, "config", "--get", "core.hooksPath", check=False).strip(),
            "core.hooksPath is configured; compose check-push into your existing hook manager")
    path = Path(vcs.git(root, "rev-parse", "--git-path", "hooks/pre-push"))
    if not path.is_absolute():
        path = root / path
    path.parent.mkdir(parents=True, exist_ok=True)
    command = " ".join(shlex.quote(s) for s in
                       (sys.executable, str(plugin_root / "scripts/harness.py"), "--repo", ".", "check-push"))
    content = f"#!/bin/sh\n# harness-devflow: optional local Git gate\nexec {command}\n"
    if path.exists() or path.is_symlink():
        require(not path.is_symlink() and path.read_text() == content,
                "An existing pre-push hook is present; compose check-push manually, do not overwrite it")
        return {"hook": str(path), "created": False}
    with path.open("x", encoding="utf-8") as stream:
        stream.write(content)
    path.chmod(path.stat().st_mode | 0o111)
    return {"hook": str(path), "created": True}
