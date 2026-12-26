"""Resolve one local branch owner without trusting the worktree as instructions."""
import json
import os
from pathlib import Path
import stat

from .model import IDENTIFIER, STATE_SCHEMA, STAGES, TERMINAL

# Prompt submission is synchronous. Never guess from a partial listing or a truncated record.
MAX_ENTRIES = 48
MAX_BYTES = 2 * 1024 * 1024
MAX_RECORD = 512 * 1024
LIVE = {"pending", "running", "waiting_human", "failed"}


def _read(path, limit):
    if not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_size > limit:
        raise ValueError("Unsafe or oversized local state")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Record grew during read")
    return data


def _directory(path):
    return stat.S_ISDIR(path.lstat().st_mode) and not getattr(path, "is_junction", lambda: False)()


def _active(state, repo, name, branch):
    if (not isinstance(state, dict) or state["schema_version"] != STATE_SCHEMA
            or state["task"] != name or state["repository"] != str(repo)
            or state["git_common_dir"] != str(repo / ".git") or type(state["aborted"]) is not bool):
        raise ValueError("Unverified owner")
    order = state["workflow"]["order"]
    alternate = list(STAGES)
    pos = alternate.index("integration")
    alternate[pos:pos + 2] = ["push", "integration"]
    if (not isinstance(state["goal"], str) or not state["goal"].strip()
            or order not in (list(STAGES), alternate)):
        raise ValueError("Missing goal or invalid workflow")
    if state["aborted"] or state["branch"] != branch:
        return False
    stages = state["stages"]
    if not isinstance(stages, dict) or set(stages) != set(STAGES):
        raise ValueError("Incomplete stage record")
    statuses = {item["status"] for item in stages.values()}
    if not statuses <= LIVE | TERMINAL:
        raise ValueError("Unknown stage status")
    return bool(statuses & LIVE)


def find_task(cwd, name=None):
    """A hint only. The CLI must revalidate the selected ID in the owning checkout."""
    if not isinstance(cwd, (str, Path)) or (name is not None and not IDENTIFIER.fullmatch(name)):
        return None
    repo = Path(cwd)
    try:
        runs = repo / ".harness/runs"
        git = repo / ".git"
        if (not repo.is_absolute() or repo.resolve() != repo or not _directory(repo / ".harness")
                or not _directory(runs) or not _directory(git)):
            return None
        # A linked worktree or detached revision needs explicit CLI ownership validation.
        ref = _read(git / "HEAD", 1024).decode("utf-8").rstrip("\r\n")
        if not ref.startswith("ref: refs/heads/"):
            return None
        branch = ref.removeprefix("ref: refs/heads/")
        candidates = []
        if name is not None:
            candidates.append(name)
        else:
            with os.scandir(runs) as entries:
                for count, entry in enumerate(entries, 1):
                    if count > MAX_ENTRIES or entry.is_symlink():
                        return None
                    if entry.is_dir(follow_symlinks=False):
                        if not IDENTIFIER.fullmatch(entry.name):
                            return None
                        candidates.append(entry.name)
        owner = None
        budget = MAX_BYTES
        for candidate in candidates:
            folder = runs / candidate
            if not _directory(folder):
                return None
            raw = _read(folder / "state.json", min(MAX_RECORD, budget))
            budget -= len(raw)
            if _active(json.loads(raw), repo, candidate, branch):
                if owner is not None:
                    return None
                owner = candidate
        return owner
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return None
