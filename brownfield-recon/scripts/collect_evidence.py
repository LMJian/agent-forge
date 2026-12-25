#!/usr/bin/env python3
"""Collect a bounded, read-only evidence inventory for brownfield investigation."""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import io
from fnmatch import fnmatchcase
from itertools import islice
import json
import math
import os
from pathlib import Path
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Iterable


SCHEMA_VERSION = "brownfield-recon-evidence-v1"
IGNORE_NAMES = (".ignore", ".rgignore")
SKIP_DIRS = {
    ".git",
    ".artifacts",
    ".harness",
    ".cache",
    ".idea",
    ".vscode",
    "build",
    "dist",
    "node_modules",
    "output",
    "target",
    "tmp",
    "vendor",
    "__pycache__",
}
SENSITIVE_PART_RE = re.compile(
    r"(^|/)(\.env[^/]*|[^/]*\.env(?:\.[^/]*)?|[^/]*credential[^/]*|[^/]*private[_-]?key[^/]*|"
    r"id_(?:rsa|dsa|ecdsa|ed25519)(?:\.[^/]*)?|[^/]*token[_-]?dump[^/]*|tokens?\.(?:json|txt)|"
    r"[^/]*\.(?:pem|key|p12|pfx)|\.(?:netrc|npmrc|pypirc|yarnrc(?:\.ya?ml)?)|\.ssh|\.aws|"
    r"\.docker/config\.json(?:\.[^/]*)?|\.?secrets?|"
    r"(?:[^/]*[._-])?secrets?(?:[._-][^/]*)?\.(?:json|ya?ml|toml|ini|txt|conf|properties)|"
    r"service[-_]account(?:[._-][^/]*)?\.json)($|/)",
    re.IGNORECASE,
)
GENERATED_RE = re.compile(r"(^|/)(gen|generated|kitex_gen|thrift_gen)(/|$)|\.pb\.go$", re.IGNORECASE)
CONTRACT_SUFFIXES = {".thrift", ".proto", ".avdl", ".graphql", ".gql"}
CONFIG_SUFFIXES = {".yaml", ".yml", ".toml", ".ini"}
TEST_RE = re.compile(r"(^|/)(test|tests|testing)(/|$)|(_test\.|\.test\.)", re.IGNORECASE)
DEFAULT_SEARCH_BYTES = 256 * 1024
DEFAULT_SEARCH_SECONDS = 15.0
MAX_REPORT_BYTES = 1024 * 1024  # Harness capability response ceiling.
VALUE_RE = re.compile(
    r'''(?i)(\b(?:[a-z0-9_]+[_-])?(?:password|passwd|api[_-]?key|(?:access|client|app)[_-]?secret|secret(?:[_-]?key)?|private[_-]?key|(?:access|refresh|id)[_-]?token|token|auth|authorization|(?:npm)?authToken|_auth(?:Token)?|_password)\b["']?\s*[:=]\s*)("(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|[^\r\n]+)'''
)
AUTH_RE = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9+/_.=:-]+")
URL_AUTH_RE = re.compile(r"(?i)(https?://)[^/\s:@]+:[^/\s@]+@")


def redact(text: str) -> str:
    text = AUTH_RE.sub(r"\1 [REDACTED]", text)
    text = URL_AUTH_RE.sub(r"\1[REDACTED]@", text)
    return VALUE_RE.sub(lambda match: match[1] + "[REDACTED]", text)


def run(cmd: list[str], cwd: Path, timeout: float = 30,
        max_output_bytes: int = 1024 * 1024, *, cleanup_errors: list[str] | None = None) -> tuple[int, str, str]:
    """Drain both pipes with byte/deadline limits, before materializing output.

    124/125/127 distinguish timeout, output-budget exhaustion and launch failure.
    Callers must not treat their partial stdout as a complete negative result.
    """
    output, errors = bytearray(), bytearray()
    events: queue.Queue = queue.Queue(maxsize=4)
    stop = threading.Event()
    readers = []
    proc = None
    code, reason = None, ""
    cleanup = []

    def drain(stream, target, limit):
        # Bounded queues also work for Windows anonymous pipes, unlike selectors.
        # The reader owns closing its pipe; a lingering descendant cannot make
        # the main thread block indefinitely while closing a locked read buffer.
        with stream:
            while not stop.is_set():
                chunk = stream.read1(min(4096, limit + 1))
                while not stop.is_set():
                    try:
                        events.put((target, limit, chunk), timeout=0.05)
                        break
                    except queue.Full:
                        continue
                if not chunk:
                    break

    try:
        proc = subprocess.Popen(cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=(os.name == "posix"))
        deadline = time.monotonic() + timeout
        for stream, target, limit in [(proc.stdout, output, max_output_bytes), (proc.stderr, errors, 16 * 1024)]:
            reader = threading.Thread(target=drain, args=(stream, target, limit), daemon=True)
            reader.start()
            readers.append(reader)
        open_pipes = 2
        while open_pipes:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                code, reason = 124, "command timeout"
                break
            try:
                target, limit, chunk = events.get(timeout=min(remaining, 0.1))
            except queue.Empty:
                continue
            if not chunk:
                open_pipes -= 1
            elif len(target) + len(chunk) > limit:
                target.extend(chunk[:limit - len(target)])
                code, reason = 125, "command output byte budget exhausted"
                break
            else:
                target.extend(chunk)
        if code is None:
            try:
                code = proc.wait(timeout=max(0.001, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                code, reason = 124, "command timeout"
    except OSError as exc:
        code, reason = 127, str(exc)
    finally:
        stop.set()
        if proc is not None:
            alive = proc.poll() is None
            if os.name == "posix" and (alive or code in (124, 125)):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except OSError as exc:
                    cleanup.append(f"group kill failed ({exc}); descendant exit unconfirmed")
            if proc.poll() is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                except OSError as exc:
                    cleanup.append(f"direct kill failed ({exc})")
            try:
                proc.wait(timeout=0.25)
            except (subprocess.TimeoutExpired, OSError):
                cleanup.append("direct process exit unconfirmed")
            for reader in readers:
                reader.join(timeout=0.2)
            if any(reader.is_alive() for reader in readers):
                cleanup.append("pipe still open")
    diagnostic = "\n".join(filter(None, [errors.decode("utf-8", errors="replace"), reason]))
    if cleanup:
        if cleanup_errors is not None:
            cleanup_errors.extend(redact(error) for error in cleanup)
        diagnostic += "\ncleanup: " + "; ".join(cleanup)
    return code, output.decode("utf-8", errors="replace"), redact(diagnostic)


def is_sensitive(rel: str) -> bool:
    return bool(SENSITIVE_PART_RE.search(rel.replace(os.sep, "/")))


def source_file_allowed(root: Path, rel: str) -> bool:
    path = Path(rel)
    if path.is_absolute() or ".." in path.parts or is_sensitive(path.as_posix()):
        return False
    if any(part in SKIP_DIRS for part in path.parts):
        return False
    # The same check runs before inventory and before passing paths to rg.
    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            return False
    return current.is_file()


def normalize_scopes(root: Path, scopes: list[str]) -> list[str]:
    result = []
    for scope in scopes:
        path = Path(scope)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("scope must be a repository-relative path without '..'")
        current = root
        for part in path.parts:
            current = current / part
            if current.is_symlink():
                raise ValueError("scope cannot traverse a symlink")
        if not current.exists() or is_sensitive(path.as_posix()) or any(part in SKIP_DIRS for part in path.parts):
            raise ValueError("scope must name an existing, non-sensitive source path")
        result.append(path.as_posix())
    return sorted(set(result))


def ancestor_excludes(rule: Path, directory: Path) -> bool:
    """rg treats an explicit directory as a new root, even if that directory is ignored.

    Check only whether this path (or an intermediate directory) could be excluded.
    Leave rules on its contents to rg. Never enumerate an ancestor's other children.
    """
    if rule.is_symlink() or not rule.is_file() or rule.stat().st_size > 65536:
        return True
    relative = directory.relative_to(rule.parent)
    for line in rule.read_text(encoding="utf-8-sig").splitlines():
        pattern = line.rstrip(" ")
        if not pattern or pattern.startswith(("#", "!")):
            continue
        # Do not try to reproduce recursive, escaped, alternated or class patterns.
        # Re-inclusions cannot justify inspecting a previously excluded directory.
        first, _, rest = pattern.removeprefix("/").partition("/")
        if rest and not any(c in first for c in "*?\\[{") and first != relative.parts[0]:
            continue  # Unrelated anchored prefix, e.g. docs/[0-9] when inspecting src/.
        if pattern.startswith("**/") and "/" not in pattern[3:].rstrip("/"):
            pattern = pattern[3:]  # A basename such as *.map, matched at any depth.
        if any(mark in pattern for mark in ("\\", "[", "{")):
            return True
        if pattern.removeprefix("/") == relative.as_posix() + "/**":
            continue  # Excludes only descendants. Let rg handle any re-inclusions.
        if "**" in pattern:
            # A required literal component absent from the path rules out this
            # exclusion, e.g. **/tests/** cannot exclude the directory src/.
            literal = {part for part in pattern.split("/") if part and not ("*" in part or "?" in part)}
            if literal.difference(relative.parts):
                continue
            return True
        pattern = pattern.removesuffix("/")
        if "/" in pattern:
            candidates = (p.as_posix() for p in [relative, *relative.parents] if p.parts)
        else:
            candidates = relative.parts
        if any(fnmatchcase(name, pattern.removeprefix("/")) for name in candidates):
            return True
    return False


def fallback_files(root: Path, scopes: list[str] | None = None, *,
                   deferred: set[str] | None = None, errors: list[str] | None = None,
                   excluded: set[str] | None = None) -> list[str]:
    """Walk only unambiguous subtrees. Never approximate ignore rules by reading more files."""
    files: set[str] = set()
    deferred = deferred if deferred is not None else set()

    def onerror(exc):
        if errors is not None:
            errors.append(redact(str(exc))[:240])

    for scope in scopes or ["."]:
        start = root / scope
        if start.is_file():
            if source_file_allowed(root, scope):
                files.add(Path(scope).as_posix())
            continue
        if any((start / name).is_symlink() for name in IGNORE_NAMES):
            onerror("skipped directory with symlinked ignore file: " + scope)
            continue
        inherited = [d / name for d in start.parents for name in IGNORE_NAMES
                     if (d / name).is_symlink() or (d / name).exists()]
        if inherited:
            try:
                blocked = any(not rule.is_relative_to(root) or ancestor_excludes(rule, start)
                              for rule in inherited)
            except (OSError, UnicodeError):
                blocked = True
            if blocked:
                if excluded is not None:
                    excluded.add(scope)
            else:
                deferred.add(scope)
            continue
        for current, dirs, names in os.walk(start, onerror=onerror):
            current_path = Path(current)
            if any(name in names or name in dirs for name in IGNORE_NAMES):
                rel_dir = current_path.relative_to(root).as_posix()
                if any((current_path / name).is_symlink() for name in IGNORE_NAMES):
                    onerror("skipped directory with symlinked ignore file: " + rel_dir)
                else:
                    deferred.add(rel_dir)
                dirs.clear()
                continue
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS
                       and not is_sensitive((current_path / d).relative_to(root).as_posix())
                       and not (current_path / d).is_symlink()]
            for name in names:
                rel = (current_path / name).relative_to(root).as_posix()
                if source_file_allowed(root, rel):
                    files.add(rel)
    return sorted(files)


def deferred_prunes(root: Path, deferred: set[str], errors: list[str]) -> set[str]:
    """rg follows nested ignore-file links even without --follow.

    Inspect directory entries only, never file contents or link targets. Keep the
    actual ignore matching (including re-inclusions) with rg. Exclude unsafe
    directories themselves: a glob on their contents lets rg open the link first.
    """
    pending = [root / scope for scope in deferred]
    pruned = set()
    while pending:
        directory = pending.pop()
        rel = directory.relative_to(root).as_posix()
        children = []
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if entry.name in IGNORE_NAMES and not entry.is_file(follow_symlinks=False):
                        pruned.add(rel)
                        errors.append("skipped directory with non-regular ignore file: " + redact(rel)[:200])
                        break
                    if entry.name in SKIP_DIRS or not entry.is_dir(follow_symlinks=False):
                        continue
                    child = directory / entry.name
                    name = child.relative_to(root).as_posix()
                    if is_sensitive(name):
                        pruned.add(name)
                    elif name not in deferred:
                        children.append(child)
        except OSError as exc:
            pruned.add(rel)
            errors.append(redact(str(exc))[:240])
        if rel not in pruned:
            pending.extend(children)
    return pruned


def list_files(root: Path, warnings: list[str], scopes: list[str] | None = None,
               coverage: dict[str, Any] | None = None) -> list[str]:
    deferred, excluded, errors, reasons = set(), set(), [], []
    files = fallback_files(root, scopes, deferred=deferred, errors=errors, excluded=excluded)
    if excluded:
        reasons.append("ancestor_ignore")
        warnings.append("ancestor ignore rules excluded or may exclude these directory scopes: "
                        + ", ".join(sorted(excluded)[:5])[:320])
    if deferred or excluded:
        reasons.append("ignore_rules")
        warnings.append("directory scope may exclude files under .ignore/.rgignore; "
                        "only explicitly scoped files bypass ignore rules")
    if deferred:
        if shutil.which("rg"):
            cmd = ["rg", "--files", "-0", "--hidden", "--no-ignore-vcs", "--no-config"]
            for directory in sorted(SKIP_DIRS):
                cmd.extend(["-g", f"!**/{directory}/"])
            pruned = deferred_prunes(root, deferred, errors)
            for directory in sorted(pruned):
                cmd.extend(["-g", f"!/{re.escape(directory)}/"])
            # An empty argument list would make rg scan the entire repository.
            if deferred - pruned:
                rc, out, err = run([*cmd, "--", *sorted(deferred - pruned)], root)
                if rc in (0, 1):
                    files.extend(Path(p).as_posix() for p in out.split("\0") if p and source_file_allowed(root, p))
                else:
                    errors.append(f"rg --files failed: {err.strip() or f'rc={rc}'}")
        else:
            errors.append("rg unavailable; omitted subtrees with ignore rules")
    if errors:
        reasons.append("inventory_error")
        warnings.extend(errors[:3])
    if coverage is not None:
        coverage.update(complete=not reasons, reason_codes=reasons,
                        policy="non-sensitive regular files; VCS ignores disabled; directory ignore rules respected")
    return sorted(set(files))


def bounded(items: Iterable[str], limit: int) -> list[str]:
    return list(items)[:limit]


def classify(files: list[str], limit: int) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {
        "contracts": [],
        "configuration": [],
        "persistence": [],
        "generated": [],
        "tests": [],
        "documentation": [],
        "entrypoints": [],
        "outbound_clients": [],
    }
    for rel in files:
        low = rel.lower()
        path = Path(rel)
        suffix = path.suffix.lower()
        parts = set(path.parts)
        if suffix in CONTRACT_SUFFIXES or "idl" in parts or "schema" in parts:
            result["contracts"].append(rel)
        if suffix in CONFIG_SUFFIXES or any(k in low for k in ("config", "/conf/", "tcc", "feature_gate", "/fg")):
            result["configuration"].append(rel)
        if any(k in low for k in ("persistence", "migration", "repository", "/repo/", "leveldb", "redis", "mysql", ".sql")):
            result["persistence"].append(rel)
        if GENERATED_RE.search(rel):
            result["generated"].append(rel)
        if TEST_RE.search(rel):
            result["tests"].append(rel)
        if suffix in {".md", ".rst", ".adoc"} or parts.intersection({"docs", "requirements", "design"}):
            result["documentation"].append(rel)
        # Fix #4: 'client' is an outbound/downstream signal, not an inbound entrypoint.
        # Keep it in a dedicated bucket so the entrypoint map stays low-noise.
        if "client" in low:
            result["outbound_clients"].append(rel)
        # Inbound entrypoints: process mains, or inbound handlers whose path also
        # carries an inbound signal (api/rpc/http/cmd/server dir) to reduce noise.
        inbound_dir = any(k in low for k in ("/api/", "/rpc/", "/http/", "/cmd/", "/server/", "/entry"))
        inbound_role = any(k in low for k in ("handler", "controller", "router"))
        if path.name in {"main.go", "main.py", "main.rs", "index.ts", "index.js"} or (
            inbound_role and inbound_dir
        ) or (inbound_role and not any(k in low for k in ("client", "downstream", "outbound"))):
            result["entrypoints"].append(rel)
    return {name: bounded(sorted(set(paths)), limit) for name, paths in result.items()}


def excerpt(text: str, limit: int = 240) -> str:
    safe = redact(text)
    return safe if len(safe) <= limit else safe[:limit] + " [TRUNCATED]"


def parse_commits(text: str) -> list[dict[str, str]]:
    commits: list[dict[str, str]] = []
    for line in text.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 4:
            commits.append({"hash": parts[0], "date": parts[1], "author": excerpt(parts[2]),
                            "subject": excerpt(parts[3])})
    return commits


def git_ref_exists(root: Path, ref: str) -> bool:
    rc, _, _ = run(["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], root)
    return rc == 0


def detect_base_ref(root: Path, requested: str | None, warnings: list[str]) -> str | None:
    if requested and git_ref_exists(root, requested):
        return requested
    fallback = next((ref for ref in ("origin/master", "origin/main", "master", "main")
                     if git_ref_exists(root, ref)), None)
    if requested:
        warnings.append(
            f"requested base-ref {requested!r} not found; "
            + (
                f"falling back to {fallback!r}"
                if fallback
                else "no fallback base available, using recent-commit window"
            )
        )
    return fallback


def diff_paths(text: str) -> list[dict[str, str]]:
    """Read --name-status -z, using the destination of a rename or copy."""
    fields = iter(text.split("\0"))
    paths = []
    for status in fields:
        if status:
            if status[0] in "RC":
                next(fields)
            paths.append({"status": status, "path": next(fields)})
    return paths


def dirty_paths(text: str) -> list[str]:
    """Porcelain v1 -z reports the destination *before* the source."""
    fields = iter(text.split("\0"))
    paths = []
    for entry in fields:
        if entry:
            paths.append(entry[3:])
            if "R" in entry[:2] or "C" in entry[:2]:
                next(fields)
    return paths


def parse_numstat(text: str, limit: int) -> list[dict[str, Any]]:
    stats: dict[str, dict[str, int]] = collections.defaultdict(lambda: {"added": 0, "deleted": 0, "touches": 0})
    fields = iter(text.split("\0"))
    for entry in fields:
        parts = entry.split("\t", 2)
        if len(parts) != 3:
            continue
        added, deleted, path = parts
        if not path:  # --numstat -z encodes a rename as an empty path, then old and new names.
            next(fields)
            path = next(fields)
        if not added.isdigit() or not deleted.isdigit():
            continue
        stats[path]["added"] += int(added)
        stats[path]["deleted"] += int(deleted)
        stats[path]["touches"] += 1
    rows = [
        {
            "path": path,
            **values,
            "churn": values["added"] + values["deleted"],
            "generated": bool(GENERATED_RE.search(path)),
        }
        for path, values in stats.items()
    ]
    rows.sort(key=lambda row: (row["churn"], row["touches"], row["path"]), reverse=True)
    return rows[:limit]


def git_evidence(root: Path, base_ref: str | None, max_commits: int, limit: int, warnings: list[str]) -> dict[str, Any]:
    rc, top, _ = run(["git", "rev-parse", "--show-toplevel"], root)
    if rc != 0:
        warnings.append("not a Git worktree; Git history unavailable")
        return {"available": False}

    failures = []

    def query(label: str, args: list[str], timeout: float = 30) -> str:
        code, text, error = run(["git", *args], root, timeout=timeout)
        if code:
            failures.append({"operation": label, "returncode": code})
            warnings.append(f"git {label} incomplete: {error.strip() or f'rc={code}'}")
        return text if code == 0 else ""

    branch = query("branch", ["branch", "--show-current"])
    head = query("head", ["rev-parse", "HEAD"])
    status = query("status", ["status", "--porcelain=v1", "-z"])
    log_text = query("recent history", ["log", f"-{max_commits}", "--date=iso-strict", "--format=%H%x1f%ad%x1f%an%x1f%s"])

    base = detect_base_ref(root, base_ref, warnings)
    diff_files: list[dict[str, str]] = []
    diff_stat = ""
    # git log A...B is symmetric history; git diff A...B is not. Resolve the
    # merge base, then use only its descendants on HEAD for branch evidence.
    churn_range = f"-{max_commits}"
    diff_semantics = "recent-commit-window"
    merge_base = ""
    if base:
        merge_base = query("merge base", ["merge-base", base, "HEAD"]).strip()
        if merge_base:
            branch_range = f"{merge_base}..HEAD"
            diff_files = diff_paths(query("diff names", ["diff", "--name-status", "-z", branch_range]))
            diff_stat = query("diff stat", ["diff", "--stat", branch_range])
            churn_range = branch_range
            diff_semantics = "merge-base to HEAD (two-dot range after resolution)"
        else:
            diff_semantics = "unavailable: merge base could not be resolved"

    numstat = query("hotspots", ["log", "--numstat", "-z", "--format=", churn_range], timeout=60) if not base or merge_base else ""
    base_commit = query("base commit", ["rev-parse", "--verify", f"{base}^{{commit}}"] ) if base else ""
    dirty = dirty_paths(status)
    working_files = diff_paths(query("working-tree diff", ["diff", "--name-status", "-z", "HEAD"]))
    return {
        "available": True,
        "root": top.strip(),
        "branch": branch.strip(),
        "head": head.strip(),
        "base_ref": base,
        "base_commit": base_commit.strip() or None,
        "base_resolution": "fallback" if base_ref and base_ref != base else "exact" if base_ref else "auto",
        "merge_base_commit": merge_base or None,
        "complete": not failures,
        "command_errors": failures,
        "working_tree_diff_semantics": "tracked index and worktree vs HEAD; see dirty_paths for untracked files",
        "working_tree_diff_files": working_files[:limit],
        "working_tree_diff_truncated": max(0, len(working_files) - limit),
        "diff_semantics": diff_semantics,
        "churn_range": churn_range,
        "dirty_paths": dirty[:limit],
        "dirty_paths_truncated": max(0, len(dirty) - limit),
        "recent_commits": parse_commits(log_text),
        "branch_diff_files": diff_files[:limit],
        "branch_diff_truncated": max(0, len(diff_files) - limit),
        "branch_diff_stat": excerpt(diff_stat.strip(), 8192),
        "history_hotspots": parse_numstat(numstat, limit),
    }


def keyword_hits(
    root: Path,
    keywords: list[str],
    max_hits: int,
    warnings: list[str],
    fixed: bool = True,
    files: list[str] | None = None,
    searches: dict[str, Any] | None = None,
    byte_budget: int = DEFAULT_SEARCH_BYTES,
    search_timeout: float = DEFAULT_SEARCH_SECONDS,
    coverage: dict[str, Any] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Keep legacy hits while exposing coverage/outcomes in a separate mapping."""
    results: dict[str, list[dict[str, Any]]] = {}
    searches = searches if searches is not None else {}
    if not keywords:
        return results
    if not shutil.which("rg"):
        warnings.append("rg unavailable; keyword content search skipped")
        for keyword in keywords:
            results[keyword] = []
            searches[keyword] = {"status": "unavailable", "complete": False,
                                 "query_complete": False, "error_kind": "missing_tool", "completed_files": 0,
                                 "returned_matches": 0, "reason_codes": ["missing_rg"]}
        return results
    coverage = coverage if coverage is not None else {}
    selected = list_files(root, warnings, coverage=coverage) if files is None else files
    # Never scan the repository root and filter secrets after reading them. Pass
    # only the approved regular files, in bounded batches, to the search process.
    safe_files = []
    skipped = {"filtered_or_missing": 0, "oversized": 0}
    for path in selected:
        if not source_file_allowed(root, path):
            skipped["filtered_or_missing"] += 1
            continue
        try:
            # rg may ignore --max-filesize for explicit file arguments.
            if (root / path).stat().st_size > 2 << 20:
                skipped["oversized"] += 1
                continue
        except OSError:
            warnings.append(f"source disappeared before search: {path}")
            skipped["filtered_or_missing"] += 1
            continue
        safe_files.append(path)
    if skipped["oversized"]:
        warnings.append(f"{skipped['oversized']} source files exceed 2 MiB; content search skipped them")
    for keyword in dict.fromkeys(keywords):
        hits: list[dict[str, Any]] = []
        started = time.monotonic()
        reasons = [f"skipped_{key}" for key, count in skipped.items() if count]
        cleanup_error = None
        output_bytes, completed_files, attempted_files = 0, 0, 0
        error_kind, error_text = None, None
        for offset in range(0, len(safe_files), 32):
            remaining_time = search_timeout - (time.monotonic() - started)
            if remaining_time <= 0:
                error_kind = "timeout"
                reasons.append("time_budget")
                break
            if output_bytes >= byte_budget:
                reasons.append("byte_budget")
                break
            batch = safe_files[offset:offset + 32]
            cmd = ["rg", "--json", "--no-config", "--max-filesize", "2M",
                   "--max-count", str(max_hits + 1)]
            if fixed:
                cmd.append("-F")
            cmd.extend(["--", keyword, *batch])
            attempted_files += len(batch)
            cleanup = []
            rc, out, err = run(cmd, root, timeout=remaining_time,
                               max_output_bytes=byte_budget - output_bytes, cleanup_errors=cleanup)
            if cleanup:
                cleanup_error = "; ".join(cleanup)[:300]
                warnings.append(f"search cleanup: {cleanup_error}")
            output_bytes += min(len(out.encode("utf-8")), byte_budget - output_bytes)
            ended = set()
            for line in io.StringIO(out):  # JSON may contain Unicode line separators within strings.
                try:
                    event = json.loads(line)
                except ValueError:
                    if rc not in (124, 125):
                        error_kind, error_text = "invalid_output", "rg returned malformed JSON"
                    break  # A budget may cut the final JSON event in the middle.
                if not isinstance(event, dict):
                    error_kind, error_text = "invalid_output", "rg returned a non-object event"
                    break
                kind, data = event.get("type"), event.get("data")
                if not isinstance(kind, str) or kind not in {"begin", "match", "context", "end", "summary"}:
                    error_kind, error_text = "invalid_output", "rg returned an unknown event type"
                    break
                if kind in {"match", "end"} and (not isinstance(data, dict) or not isinstance(data.get("path"), dict)):
                    error_kind, error_text = "invalid_output", "rg event has no valid path"
                    break
                if kind == "end":
                    if data["path"].get("text") is not None and not isinstance(data["path"]["text"], str):
                        error_kind, error_text = "invalid_output", "rg returned an invalid path value"
                        break
                    ended.add(data["path"].get("text"))
                if kind != "match":
                    continue
                if not isinstance(data.get("lines"), dict) or not isinstance(data.get("line_number"), int):
                    error_kind, error_text = "invalid_output", "rg match has no valid line"
                    break
                path, text = data["path"].get("text"), data["lines"].get("text")
                if path is None or text is None:
                    reasons.append("non_text_event")
                    continue
                if not isinstance(path, str) or not isinstance(text, str):
                    error_kind, error_text = "invalid_output", "rg returned an invalid match value"
                    break
                if len(hits) >= max_hits:
                    reasons.append("hit_limit")
                    break
                hits.append({"path": path, "line": data["line_number"], "text": redact(text.rstrip("\r\n"))[:500]})
            completed_files += len(batch) if rc in (0, 1) and error_kind is None else len(ended - {None})
            if rc == 125:
                reasons.append("byte_budget")
            elif rc == 124:
                error_kind, error_text = "timeout", "query exceeded its time budget"
                reasons.append("time_budget")
            elif rc not in (0, 1):
                error_kind = "missing_tool" if rc == 127 else "command_error"
                error_text = redact(err.strip())[:300] or f"rc={rc}"
            if error_kind or rc not in (0, 1):
                break
            if len(hits) >= max_hits:
                if offset + len(batch) < len(safe_files):
                    reasons.append("hit_limit")
                break
        query_complete = not reasons and error_kind is None
        reasons = sorted(set(reasons).union(coverage.get("reason_codes", [])))
        complete = query_complete and not reasons
        status = ("unavailable" if error_kind == "missing_tool" else "error" if error_kind else
                  "partial" if not complete else "matched" if hits else "no_match")
        searches[keyword] = {"status": status, "complete": complete,
                             "error_kind": error_kind, "error": error_text, "cleanup_error": cleanup_error,
                             "query_complete": query_complete,
                             "candidate_files": len(selected), "eligible_files": len(safe_files),
                             "attempted_files": attempted_files, "completed_files": completed_files,
                             "skipped_files": dict(skipped), "returned_matches": len(hits),
                             "reason_codes": reasons, "output_bytes": output_bytes,
                             "byte_budget": byte_budget, "time_budget_seconds": search_timeout,
                             "elapsed_seconds": round(time.monotonic() - started, 3)}
        if not complete:
            warnings.append(f"keyword {redact(keyword)!r} {status}: {error_text or ', '.join(reasons)}; not proof of absence")
        results[keyword] = hits
    return results


def knowledge_evidence(root: Path, limit: int, selected: list[str] | None = None) -> dict[str, Any]:
    default = root / ".ai_knowledge"
    paths = selected or ([str(default)] if default.is_dir() else [])
    sources = []
    combined: list[str] = []
    for value in paths:
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = root / path
        # Knowledge collection is metadata-only; content is read selectively by
        # the agent through the source's normal access mechanism.
        if is_sensitive(path.as_posix()) or any(p.is_symlink() for p in [path, *path.parents]):
            sources.append({"path": str(path), "present": False, "skipped": "sensitive or symlink path"})
            continue
        present = path.is_dir() or path.is_file()
        names: list[str] = []
        truncated = False
        if path.is_file():
            names.append(str(path))
        elif path.is_dir():
            for current, dirs, files in os.walk(path):
                base = Path(current)
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS
                                 and not is_sensitive(d) and not (base / d).is_symlink())
                for name in sorted(files):
                    file = base / name
                    if is_sensitive(file.as_posix()) or file.is_symlink() or not file.is_file():
                        continue
                    if len(names) >= limit:
                        truncated = True
                        break
                    names.append(str(file))
                if truncated:
                    break
        combined.extend(names)
        sources.append({"path": str(path), "present": present, "files": names,
                        "truncated": truncated, "has_index": (path / "index.md").is_file() if path.is_dir() else False})
    return {"present": any(s["present"] for s in sources), "roots": sources,
            "files": combined[:limit], "truncated": len(combined) > limit or any(s.get("truncated", False) for s in sources)}


def devflow_evidence(root: Path, task: str | None, limit: int, warnings: list[str]) -> list[dict[str, Any]]:
    if not task:
        return []
    path = root / ".artifacts" / task / "state.json"
    rel = path.relative_to(root)
    try:
        if any(node.is_symlink() for node in [path, *path.parents] if node.is_relative_to(root)):
            raise ValueError("workflow state cannot traverse a symlink")
        if not path.is_file() or path.stat().st_size > 2 << 20:
            raise ValueError("expected a regular workflow state up to 2 MiB")
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("workflow state must be an object")
        stages = data.get("stages") or {}
        if not isinstance(stages, dict):
            raise ValueError("workflow stages must be an object")

        def scalar(value):
            if isinstance(value, str):
                return excerpt(value)
            return value if value is None or isinstance(value, (int, float, bool)) else "[INVALID]"

        statuses = {excerpt(name): scalar(value.get("status"))
                    for name, value in islice(stages.items(), limit) if isinstance(value, dict)}
        return [{"path": rel.as_posix(),
                 **{key: scalar(data.get(key)) for key in ("feature", "branch", "current_stage", "revision")},
                 "stage_statuses": statuses, "stages_truncated": max(0, len(stages) - limit)}]
    except (OSError, ValueError, RecursionError) as exc:
        warnings.append(f"cannot parse {rel}: {excerpt(str(exc))}")
        return []


def inventory(files: list[str]) -> dict[str, Any]:
    suffixes = collections.Counter(Path(path).suffix.lower() or "<none>" for path in files)
    top_dirs = collections.Counter(Path(path).parts[0] if len(Path(path).parts) > 1 else "." for path in files)
    return {
        "file_count": len(files),
        "extensions": [{"extension": ext, "count": count} for ext, count in suffixes.most_common(20)],
        "top_level": [{"path": path, "count": count} for path, count in top_dirs.most_common(30)],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default=".", help="Repository root to inspect")
    parser.add_argument("--base-ref", help="Base branch or commit for branch diff")
    parser.add_argument("--source-only", action="store_true", help="Skip repository, knowledge and task metadata")
    parser.add_argument("--scope", action="append", default=[], help="Repository-relative source path; repeatable")
    parser.add_argument("--knowledge-root", action="append", default=[], help="Knowledge file/directory; relative to repo-root; repeatable")
    parser.add_argument("--workflow-task", help="Read metadata from this one .artifacts/<task>/state.json")
    parser.add_argument("--keyword", action="append", default=[], help="Exact fixed-string keyword; repeatable")
    parser.add_argument(
        "--regex-keyword",
        action="append",
        default=[],
        help="Regex keyword (rg without -F); use after learning local naming; repeatable",
    )
    parser.add_argument("--max-hits", type=int, default=50, help="Maximum content hits per keyword")
    parser.add_argument("--search-byte-budget", type=int, default=DEFAULT_SEARCH_BYTES,
                        help="Maximum raw stdout bytes per keyword, across all batches")
    parser.add_argument("--search-timeout", type=float, default=DEFAULT_SEARCH_SECONDS,
                        help="Total seconds per keyword, across all batches")
    parser.add_argument("--max-commits", type=int, default=40, help="Recent commits and fallback churn window")
    parser.add_argument("--limit", type=int, default=80, help="Maximum items per bounded inventory section")
    parser.add_argument("--output", default="-", help="JSON output path, or - for stdout")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root = Path(args.repo_root).expanduser().resolve()
    if not root.is_dir():
        print(f"repository root does not exist: {root}", file=sys.stderr)
        return 2
    if (min(args.max_hits, args.max_commits, args.limit, args.search_byte_budget, args.search_timeout) <= 0
            or not math.isfinite(args.search_timeout)):
        print("limits and search budgets must be positive", file=sys.stderr)
        return 2

    try:
        if args.source_only and (not args.scope or args.base_ref or args.knowledge_root or args.workflow_task):
            raise ValueError("--source-only requires --scope and excludes metadata options")
        scopes = normalize_scopes(root, args.scope)
        if args.workflow_task is not None and (not args.workflow_task or args.workflow_task in (".", "..")
                                              or Path(args.workflow_task).name != args.workflow_task
                                              or is_sensitive(args.workflow_task)):
            raise ValueError("workflow task must be a single non-sensitive directory name")
        output = None if args.output == "-" else Path(args.output).expanduser().resolve()
        if output is not None:
            if output.is_relative_to(root):
                parts = output.relative_to(root).parts
                allowed = parts and (parts[0] == ".artifacts" or
                                     (len(parts) >= 5 and parts[:2] == (".harness", "runs") and parts[3] == "artifacts"))
                if not allowed:
                    raise ValueError("output inside the repository must be under .artifacts/ or .harness/runs/<task>/artifacts/")
            if output.exists():
                raise ValueError("evidence already exists; choose a new filename to preserve the baseline")
    except (ValueError, IndexError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    warnings: list[str] = []
    coverage = {}
    files = list_files(root, warnings, scopes, coverage)
    fixed_searches, regex_searches = {}, {}
    payload = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "repo_root": str(root),
        "parameters": {
            "base_ref": args.base_ref,
            "scopes": scopes,
            "source_only": args.source_only,
            "knowledge_roots": args.knowledge_root,
            "workflow_task": args.workflow_task,
            "keywords": args.keyword,
            "regex_keywords": args.regex_keyword,
            "max_hits": args.max_hits,
            "max_commits": args.max_commits,
            "limit": args.limit,
            "search_byte_budget": args.search_byte_budget,
            "search_timeout": args.search_timeout,
        },
        "inventory": {**inventory(files), "coverage": coverage},
        "candidates": classify(files, args.limit),
        "keyword_hits": keyword_hits(root, args.keyword, args.max_hits, warnings, fixed=True, files=files,
                                     searches=fixed_searches, byte_budget=args.search_byte_budget, search_timeout=args.search_timeout, coverage=coverage),
        "regex_keyword_hits": keyword_hits(root, args.regex_keyword, args.max_hits, warnings, fixed=False, files=files,
                                           searches=regex_searches, byte_budget=args.search_byte_budget, search_timeout=args.search_timeout, coverage=coverage),
        "searches": {"fixed": fixed_searches, "regex": regex_searches},
        "git": ({"available": False, "skipped": "source_only"} if args.source_only else
                git_evidence(root, args.base_ref, args.max_commits, args.limit, warnings)),
        "knowledge": ({"skipped": "source_only", "roots": [], "files": []} if args.source_only else
                      knowledge_evidence(root, args.limit, args.knowledge_root)),
        "devflow": devflow_evidence(root, args.workflow_task, args.limit, warnings),
        "warnings": warnings,
        "safety": {
            "read_only_scan": True,
            "skipped_directories": sorted(SKIP_DIRS),
            "sensitive_name_filter": SENSITIVE_PART_RE.pattern,
            "content_search": "prefiltered regular files only; no symlinks; at most 2 MiB per file",
            "snippet_redaction": "credential assignments, Basic/Bearer credentials and URL userinfo; not a declassification guarantee",
        },
    }
    # Keep the v1 structure and line breaks. Omit indentation on bounded source queries.
    rendered = json.dumps(payload, ensure_ascii=False, indent=0 if args.source_only else 2) + "\n"
    if len(rendered.encode("utf-8")) > MAX_REPORT_BYTES:
        warnings.append("1 MiB report limit reached; match samples omitted, narrow scope or reduce --max-hits")
        for group, values in (("fixed", payload["keyword_hits"]), ("regex", payload["regex_keyword_hits"])):
            for key, hits in values.items():
                if hits:
                    row = payload["searches"][group][key]
                    row.update(complete=False, returned_matches=0, omitted_matches=len(hits))
                    if row["status"] == "matched":
                        row["status"] = "partial"
                    row["reason_codes"].append("report_budget")
                    hits.clear()
        payload["report_truncated"] = True
        rendered = json.dumps(payload, ensure_ascii=False) + "\n"
        if len(rendered.encode("utf-8")) > MAX_REPORT_BYTES:
            print("metadata exceeds 1 MiB report limit; narrow scope or reduce --limit/--max-commits", file=sys.stderr)
            return 2
    if output is None:
        sys.stdout.write(rendered)
    else:
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("x", encoding="utf-8") as stream:
                stream.write(rendered)
        except OSError as exc:
            print(f"cannot write evidence: {exc}", file=sys.stderr)
            return 2
        print(json.dumps({"written": str(output), "schema_version": SCHEMA_VERSION}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
