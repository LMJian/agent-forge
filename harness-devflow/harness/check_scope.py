"""Opt-in change selection for local, component-level prechecks."""
from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path
import subprocess

from . import git as vcs
from .model import HarnessError, identifier, require, strings


MAX_PATHS = 500
SHARED_INPUTS = (".gitmodules", "go.mod", "go.sum", "go.work*", "pyproject.toml",
                 "requirements*.txt", "setup.py", "setup.cfg", "*.lock", "*.lockb", "package.json",
                 "package-lock.json", "pnpm-lock.yaml", "Makefile", "Dockerfile*")


def validate(options: dict, label: str) -> None:
    require(isinstance(options, dict) and {"targets"} <= set(options) <= {"targets", "full_on"},
            f"{label}.scope needs targets and optional full_on")
    targets = options["targets"]
    require(isinstance(targets, dict) and 0 < len(targets) <= 64, f"{label}.scope needs 1–64 named targets")
    for name, patterns in targets.items():
        identifier(name)
        strings(patterns, f"{label}.scope.targets.{name}")
    full_on = strings(options.get("full_on", []), f"{label}.scope.full_on", empty=True)
    for patterns in [*targets.values(), full_on]:
        require(len(patterns) <= 64, f"Too many path patterns in {label}.scope")
        for pattern in patterns:
            require(len(pattern) <= 256 and not Path(pattern).is_absolute() and ".." not in Path(pattern).parts,
                    f"{label}.scope patterns must be bounded repository-relative paths")


def changed_paths(root: Path, base: str) -> dict:
    require(vcs.is_ancestor(root, base), "The task baseline is no longer an ancestor of HEAD")
    options = ("--raw", "--no-renames", "--ignore-submodules=none", "-z")
    pathspec = ("--", ".", *vcs.EXCLUDES)
    paths = set()
    opaque = set()
    for compare in ((f"{base}..HEAD",), ("--cached",), ()):
        fields = vcs.git(root, "diff", *options, *compare, *pathspec, strip=False).split("\0")[:-1]
        require(len(fields) % 2 == 0, "Git returned an unexpected scoped diff")
        for header, path in zip(fields[::2], fields[1::2]):
            before, after, *_ = header.removeprefix(":").split()
            paths.add(path)
            if {before, after} & {"120000", "160000"}:
                opaque.add(path)
        require(len(paths) <= MAX_PATHS, "Too many changed paths for a scoped check")
    untracked = vcs.git(root, "ls-files", "--others", "--exclude-standard", "-z", *pathspec, strip=False)
    paths.update(untracked.split("\0")[:-1])
    require(len(paths) <= MAX_PATHS, "Too many changed paths for a scoped check")
    for path in paths:
        require(len(path.encode("utf-8")) <= 1024 and not any(ord(c) < 32 for c in path),
                "A changed path cannot be represented safely in the scoped request")
    return {"paths": sorted(paths), "opaque": opaque}


def collect(root: Path, base: str) -> dict:
    try:
        return changed_paths(root, base)
    except (HarnessError, ValueError, OSError, subprocess.SubprocessError) as error:
        reason = str(error)[:240].encode("utf-8", errors="backslashreplace").decode("utf-8")
        return {"mode": "full", "reason": reason, "paths": [], "targets": []}


def select(root: Path, base: str, options: dict, *, snapshot: dict | None = None) -> dict:
    snapshot = collect(root, base) if snapshot is None else snapshot
    if "reason" in snapshot:
        return snapshot
    paths = snapshot["paths"]
    result = {"mode": "full", "paths": paths, "targets": []}
    if not paths:
        return {**result, "reason": "No changed paths were selected"}
    targets = set()
    for path in paths:
        if (path in snapshot["opaque"] or (root / path).is_symlink() or (root / path).is_dir()
                or any(fnmatchcase(Path(path).name, pattern) for pattern in SHARED_INPUTS)
                or any(fnmatchcase(path, pattern) for pattern in options.get("full_on", []))):
            return {**result, "reason": f"Shared or opaque input changed: {path}"}
        matches = {name for name, patterns in options["targets"].items()
                   if any(fnmatchcase(path, pattern) for pattern in patterns)}
        if not matches:
            return {**result, "reason": f"No target covers changed path: {path}"}
        targets.update(matches)
    return {"mode": "changed", "paths": paths, "targets": sorted(targets)}
