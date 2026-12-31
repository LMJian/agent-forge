"""Deterministic contract drift detection; approvals stay in existing stage evidence.

This is a delivery gate, not an OS sandbox or an authenticated approval service.
Go syntax is parsed without importing or executing consumer code. Opaque declared
contract files require explicit review rather than a claim of semantic coverage.
"""
from __future__ import annotations

import atexit
from functools import lru_cache
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid

from . import git as vcs
from .model import HarnessError, digest, nonempty, require, strings
from .storage import atomic_json, inside, read_json, verify_snapshots


MAX_FILE = 1024 * 1024
MAX_TOTAL = 16 * MAX_FILE
MAX_FILES = 500
MAX_PROPOSAL_PATHS = 2000
MAX_REPORTED_PATHS = 1000
KINDS = ("interface", "storage", "flow")
HELPER = Path(__file__).with_name("go_contracts.go")
SQL_DOLLAR_QUOTE = re.compile(r"\$(?:[^\W\d]\w*)?\$")


def validate_paths(value):
    require(isinstance(value, dict) and set(value) <= set(KINDS), "contract_paths supports interface, storage and flow")
    for kind, patterns in value.items():
        strings(patterns, f"contract_paths.{kind}", empty=True)
        for pattern in patterns:
            require(not Path(pattern).is_absolute() and ".." not in Path(pattern).parts,
                    "Contract patterns must stay inside the repository")


def _hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _scanner_digest():
    return digest([_hash(Path(__file__).read_text()), _hash(HELPER.read_text())])


def test_path(path):
    p = Path(path)
    return (p.name.startswith("test_") or p.name.endswith(("_test.go", "_test.py", ".test.ts", ".test.js", "Test.java"))
            or bool(set(p.parts) & {"test", "tests", "testdata", "fixtures"}))


def _excluded(name):
    return name.startswith((".harness/", ".artifacts/", ".git/")) or name.endswith("_test.go")


def _names(root, base, proposal):
    names = vcs.git(root, "diff", "--name-only", "--no-renames", "-z", base, "--", ".", *vcs.EXCLUDES, strip=False)
    names += vcs.git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", ".", *vcs.EXCLUDES, strip=False)
    return sorted(n for n in set(names.split("\0")) | set(proposal) if n and not _excluded(n))


def _source_text(text):
    # Match Path.read_text's universal newlines without altering Git paths.
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _source(root, base, name):
    # A literal Git object path never invokes filters or checks out another branch.
    tree = vcs.git(root, "ls-tree", "-l", base, "--", f":(literal){name}").strip()
    old = None
    if tree:
        info = tree.split("\t", 1)[0].split()
        require(info[0] not in {"160000", "120000"} and info[1] == "blob",
                f"Baseline submodule/symlink needs a separate contract scan: {name}")
        require(int(info[3]) <= MAX_FILE, f"Baseline contract input exceeds limit: {name}")
        old = _source_text(vcs.git(root, "show", f"{base}:{name}", strip=False))
    path = root / name
    require(not path.is_symlink() and not any(p.is_symlink() for p in path.parents if p.is_relative_to(root)),
            f"Contract scan cannot follow symlinks: {name}")
    if path.exists():
        require(path.is_file() and path.stat().st_size <= MAX_FILE, f"Contract input is not a bounded file: {name}")
        new = path.read_text(encoding="utf-8")
    else:
        new = None
    return old, new


@lru_cache(maxsize=1)
def _go_binary():
    go = shutil.which("go")
    require(go, "Go contract scan requires a local Go toolchain; coverage is unknown, not passed")
    directory = tempfile.mkdtemp(prefix="harness-contract-parser-")
    atexit.register(shutil.rmtree, directory, ignore_errors=True)
    target = Path(directory) / ("parser.exe" if os.name == "nt" else "parser")
    env = {**os.environ, "GOTOOLCHAIN": "local", "GO111MODULE": "off", "GOWORK": "off", "GOPROXY": "off"}
    build = subprocess.run([go, "build", "-o", str(target), str(HELPER)], cwd=directory,
                           env=env, capture_output=True, timeout=60)
    require(build.returncode == 0, "Go contract parser could not build with the local toolchain")
    return target


def _parse_go(files):
    if not files:
        return {}
    run = subprocess.run([str(_go_binary())], input=json.dumps({"files": files}), text=True,
                         capture_output=True, timeout=30)
    require(run.returncode == 0 and len(run.stdout.encode()) <= 32 * MAX_FILE,
            "Go contract parser failed or exceeded its output budget")
    return json.loads(run.stdout)


def _tokens(text, *, sql=False):
    tokens, index = [], 0
    while index < len(text):
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if text.startswith(("//", "--"), index):
            end = text.find(chr(10), index)
            index = len(text) if end < 0 else end
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            require(end >= 0, "Unterminated contract comment; coverage is unknown")
            if sql and text.startswith(("/*!", "/*M!"), index):
                # MySQL and MariaDB can execute the SQL inside these blocks.
                tokens.append(text[index:end + 2])
            index = end + 2
            continue
        start = index
        if sql and char == "$":
            delimiter = SQL_DOLLAR_QUOTE.match(text, index)
            if delimiter:
                marker = delimiter.group()
                end = text.find(marker, delimiter.end())
                require(end >= 0, "Unterminated SQL dollar-quoted string; coverage is unknown")
                index = end + len(marker)
                tokens.append(text[start:index])
                continue
        if char in (chr(34), chr(39), chr(96)):
            index += 1
            while index < len(text):
                if text[index] == chr(92) and char != chr(96):
                    index += 2
                    continue
                if text[index] == char:
                    if char == chr(39) and index + 1 < len(text) and text[index + 1] == char:
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            else:
                raise HarnessError("Unterminated contract string; coverage is unknown")
        elif char.isalnum() or char == "_":
            index += 1
            while index < len(text) and (text[index].isalnum() or text[index] == "_" or sql and text[index] == "$"):
                index += 1
        else:
            index += 1
        tokens.append(text[start:index])
    return " ".join(tokens)


def scan(workflow, state, proposal_path=None):
    root, base = workflow.root, state["base_sha"]
    require(vcs.git(root, "rev-parse", "--verify", f"{base}^{{commit}}") == base, "Design baseline is not a pinned commit")
    paths = state["config"].get("contract_paths", {})
    validate_paths(paths)
    proposal, proposal_ref = {}, None
    if proposal_path:
        file = inside(root, proposal_path)
        require(file.stat().st_size <= MAX_TOTAL, "Proposal exceeds the 16MiB budget")
        files = read_json(file).get("files")
        require(isinstance(files, dict) and len(files) <= MAX_PROPOSAL_PATHS,
                f"Proposal needs a files map with at most {MAX_PROPOSAL_PATHS} paths")
        for raw, value in files.items():
            path = Path(raw)
            require(path.parts and not path.anchor and ".." not in path.parts and "\0" not in raw,
                    "Proposal file names must be repository-relative")
            # Match Git's spelling before exclusions, policy matching and supersession.
            name = path.as_posix()
            require(name not in proposal, f"Duplicate proposal path after normalization: {name}")
            require(value is None or isinstance(value, str) and len(value.encode()) <= MAX_FILE, "Invalid proposed file")
            require(not _excluded(name), "Proposal cannot alter Harness evidence or excluded test files")
            proposal[name] = _source_text(value) if value is not None else None
        proposal_ref = {"path": file.relative_to(root).as_posix(), "sha256": _hash(file.read_text())}
    fingerprint = vcs.fingerprint(root)
    supported = []
    ignored, ignored_count = [], 0
    for name in _names(root, base, proposal):
        suffix = Path(name).suffix
        declared = [kind for kind, patterns in paths.items() if any(fnmatch.fnmatchcase(name, pat) for pat in patterns)]
        if suffix not in {".go", ".proto", ".thrift", ".sql"} and not declared:
            ignored_count += 1
            if len(ignored) < MAX_REPORTED_PATHS:
                ignored.append(name)
            continue
        supported.append((name, suffix, declared))
        require(len(supported) <= MAX_FILES,
                f"Design scan exceeds {MAX_FILES} changed contract files; split the change or extend the bounded scanner")
    inputs, go, opaque, total = {}, {}, {}, 0
    errors = []
    for name, suffix, declared in supported:
        try:
            old, new = _source(root, base, name)
            new = proposal.get(name, new)
            total += sum(len(s.encode()) for s in (old, new) if s is not None)
            require(total <= MAX_TOTAL, "Design scan exceeds the 16MiB input budget")
            inputs[name] = {"before": _hash(old) if old is not None else None,
                            "after": _hash(new) if new is not None else None}
            if old == new:
                continue
            if suffix == ".go":
                for side, value in (("before", old), ("after", new)):
                    if value is not None:
                        go[side+":"+name] = value
            if suffix != ".go" or declared:
                kinds = declared or ["storage" if suffix == ".sql" else "interface"]
                opaque[name] = (kinds, old, new)
        except (HarnessError, UnicodeError, OSError) as error:
            errors.append({"path": name, "reason": str(error)[:240]})
    extracted = {}
    try:
        extracted = _parse_go(go)
    except (HarnessError, OSError, ValueError, subprocess.SubprocessError) as error:
        errors.append({"path": "*.go", "reason": str(error)[:240]})
    changes, review_requirements = [], {}
    def compare(name, before, after):
        for key in sorted(set(before) | set(after)):
            a, b = before.get(key), after.get(key)
            if a == b:
                continue
            kind, symbol = key
            record = {"path": name, "kind": kind, "symbol": symbol,
                      "before": _hash(a) if a is not None else None,
                      "after": _hash(b) if b is not None else None}
            record["id"] = digest(record)
            changes.append(record)
    for name in inputs:
        if not name.endswith(".go"):
            continue
        sides = []
        for side in ("before", "after"):
            data = extracted.get(side+":"+name, {})
            if data.get("error"):
                errors.append({"path": name, "side": side, "reason": data["error"]})
            entries = {}
            for item in data.get("entries") or []:
                key = item["kind"], item["symbol"]
                require(key not in entries, f"Duplicate contract symbol requires investigation: {name}:{key}")
                entries[key] = item["value"]
            sides.append(entries)
        compare(name, *sides)
        if test_path(name):
            continue  # Keep contract checks, but never demand production evidence from a fixture.
        before = {f["symbol"]: f for f in extracted.get("before:"+name, {}).get("review", [])}
        after = {f["symbol"]: f for f in extracted.get("after:"+name, {}).get("review", [])}
        for symbol in sorted(before.keys() | after.keys()):
            a, b = before.get(symbol, {}), after.get(symbol, {})
            if a.get("value") == b.get("value"):
                continue
            for risk in sorted(set(a.get("risks", [])) | set(b.get("risks", []))):
                review_requirements.setdefault(risk, []).append({"path": name, "symbol": symbol})
    for name, (kinds, old, new) in opaque.items():
        try:
            # Only normalize languages with a known lexer. Whitespace and // can
            # be significant in declared policy files (YAML nesting and URLs).
            before, after = old, new
            if name.endswith((".sql", ".proto", ".thrift")):
                sql = name.endswith(".sql")
                before = _tokens(old, sql=sql) if old is not None else None
                after = _tokens(new, sql=sql) if new is not None else None
            compare(name, {(kind, "file_contract"): before for kind in kinds} if before is not None else {},
                          {(kind, "file_contract"): after for kind in kinds} if after is not None else {})
        except HarnessError as error:
            errors.append({"path": name, "reason": str(error)[:240]})
    require(vcs.fingerprint(root) == fingerprint, "Code changed during design scan; rerun against stable inputs")
    result = {"schema_version": 1, "base_sha": base, "fingerprint": fingerprint,
              "scanner_digest": _scanner_digest(),
              "policy_digest": digest(paths), "proposal": proposal_ref, "inputs": inputs,
              "changes": changes, "errors": errors,
              "review_requirements": review_requirements,
              "coverage": {"supported": ["Go syntax", "Proto/Thrift contract files", "SQL", "declared contract paths"],
                           "not_analyzed": ignored, "limits": "Semantic behavior, indirect keys/TTL and unsupported languages need review"}}
    if ignored_count > len(ignored):
        result["coverage"]["not_analyzed_omitted"] = ignored_count - len(ignored)
    result["contract_digest"] = digest({key: result[key] for key in
                                        ("base_sha", "scanner_digest", "policy_digest", "changes", "errors")})
    return result


def _approved_by_path(workflow, state):
    allowed, covered = {}, set()
    plan = state.get("review_context", {}).get("plan")
    decisions = {d["id"]: digest(d) for d in (plan or {}).get("decisions", []) if d["status"] == "accepted"}
    plan_digest = digest(plan) if plan else None
    from .quality import passed_cases
    policy, scanner = digest(state["config"].get("contract_paths", {})), _scanner_digest()
    stage_sets = [state["stages"], *(h["stages"] for h in reversed(state["history"]) if "stages" in h)]
    for stages in stage_sets:
        for name in ("review", "design_approval"):
            item = stages.get(name, {})
            grant = item.get("contract_approval")
            if item.get("status") != "done" or not grant:
                continue
            # A proposal contains complete files. A later decision replaces all
            # earlier deltas on those files, even if it returns one to baseline.
            # Record this before checking evidence: damaged evidence must never
            # resurrect a superseded decision.
            by_path = grant.get("by_path", {})
            scoped = name == "review" and grant.get("review_scoped")
            current = by_path.keys() if scoped else by_path.keys() - covered
            if not scoped:
                covered.update(current)
            if not current or grant.get("base_sha") != state["base_sha"] or (
                    grant.get("scanner_digest") != scanner or grant.get("policy_digest") != policy):
                continue
            try:
                verify_snapshots(workflow.root, item["evidence"])
            except (HarnessError, KeyError, OSError):
                continue
            internal = grant.get("internal_changes", {})
            verified = (passed_cases(workflow, state, set(internal.values()))
                        if isinstance(internal, dict) and internal and grant.get("plan_digest") == plan_digest else set())
            for path in current:
                ids = set(by_path[path])
                if name == "review" and plan:
                    bindings = grant.get("decision_bindings", {})
                    ids = {cid for cid in ids if (cid in bindings and
                           decisions.get(bindings[cid]["decision"]) == bindings[cid]["digest"]) or
                           (verified and internal.get(cid) in verified)}
                allowed.setdefault(path, set()).update(ids)
    return allowed


def approved_ids(workflow, state):
    return {key for ids in _approved_by_path(workflow, state).values() for key in ids}


def _require_bound_artifacts(workflow, state, artifacts):
    """A clean checkout can still have proposed changes attached for approval."""
    approved = _approved_by_path(workflow, state)
    for entry in artifacts:
        path = inside(workflow.root, entry)
        if not path.is_file() or path.stat().st_size > MAX_TOTAL:
            continue
        try:
            data = read_json(path)
        except (HarnessError, RecursionError):
            continue  # Ordinary supporting evidence need not be JSON.
        files = data.get("files")
        if isinstance(files, dict) and files and all(v is None or isinstance(v, str) for v in files.values()):
            data = scan(workflow, state, path)
        elif not {"contract_digest", "scanner_digest", "inputs", "changes", "errors"} <= data.keys():
            continue
        # A return to baseline can revoke an approval even with no change IDs.
        require(not data["errors"] and not data["changes"] and
                not (data.get("proposal") and any(approved.get(name) for name in data["inputs"])),
                "Attached contract changes require details.design_changes with the scan and proposal")


def review_approvals(workflow, state, details, changes):
    from .review_scope import assert_decision
    chosen, bindings = set(), {}
    plan = state["review_context"].get("plan")
    known = {change["id"]: change["kind"] for change in changes}

    def add(ids):
        require(ids <= known.keys() and not ids.intersection(chosen),
                "Design approval includes an unknown or duplicate change ID")
        chosen.update(ids)

    if not plan:
        approval = details.get("approval", {})
        require(isinstance(approval, dict) and approval.get("actor") == "user",
                "Review-only contract changes need the actual user's decision")
        assert_decision(approval.get("note"))
        add(set(strings(approval.get("change_ids"), "approval.change_ids")))
        return chosen, {}

    decisions = {d["id"]: d for d in plan["decisions"] if d["status"] == "accepted"}
    groups = details.get("decision_changes", {})
    require(isinstance(groups, dict) and groups.keys() <= decisions.keys(),
            "Design changes must reference accepted review decisions")
    for key, ids in groups.items():
        assert_decision(decisions[key]["statement"])
        ids = set(strings(ids, f"decision_changes.{key}"))
        add(ids)
        bindings.update((cid, {"decision": key, "digest": digest(decisions[key])}) for cid in ids)
    internal = details.get("internal_changes", {})
    require(isinstance(internal, dict), "internal_changes must map change IDs to verified case evidence")
    from .quality import passed_cases
    supporting_cases = {}
    for cid, evidence in internal.items():
        require(known.get(cid) == "flow_review", "Only a flow-review hint can be classified as an internal change")
        require(isinstance(evidence, dict), "Internal change needs a passed case and comparison")
        nonempty(evidence.get("reason"), "internal change comparison")
        supporting_cases[cid] = nonempty(evidence.get("case"), "internal change case")
    if supporting_cases:
        case_ids = set(supporting_cases.values())
        require(passed_cases(workflow, state, case_ids) == case_ids,
                "Internal classification needs current, passing case evidence from this plan")
    add(set(internal))
    return chosen, {"decision_bindings": bindings, "internal_changes": supporting_cases, "plan_digest": digest(plan)}


def decision(workflow, state, report):
    details = report.get("details", {}).get("design_changes")
    if details is None:
        if report.get("stage") == "design_approval":
            # Do not ask for a decision on an already-detected change with no binding.
            enforce(workflow, state)
            _require_bound_artifacts(workflow, state, report["artifacts"])
        return None, []
    require(isinstance(details, dict), "details.design_changes must be an object")
    for field in ("reason", "interfaces", "storage", "impact", "verification"):
        nonempty(details.get(field), f"design_changes.{field}")
    path = nonempty(details.get("scan"), "design_changes.scan")
    saved = read_json(inside(workflow.root, path))
    actual = scan(workflow, state, (saved.get("proposal") or {}).get("path"))
    require(saved.get("contract_digest") == actual["contract_digest"] and saved.get("proposal") == actual["proposal"],
            "Design scan/proposal changed; generate a new scan and decision packet")
    require(state["workflow"]["entry"] != "review" or not saved.get("proposal"),
            "Review-only approval requires a scan of the actual checkout")
    require(not actual["errors"], "Unparsed contract inputs must be fixed before approval")
    evidence = [path, *([actual["proposal"]["path"]] if actual["proposal"] else [])]
    declared = {inside(workflow.root, entry) for entry in report["artifacts"]}
    require(all(inside(workflow.root, entry) in declared for entry in evidence),
            "Scan and proposal must be declared approval artifacts")
    approved = {c["id"] for c in actual["changes"]}
    bindings = {}
    if state["workflow"]["entry"] == "review":
        approved, bindings = review_approvals(workflow, state, details, actual["changes"])
        bindings["review_scoped"] = True
    by_path = {name: [] for name in actual["inputs"]}
    for change in actual["changes"]:
        if change["id"] in approved:
            by_path[change["path"]].append(change["id"])
    grant = {"ids": sorted(approved), "by_path": by_path, "base_sha": actual["base_sha"], **bindings,
             "policy_digest": actual["policy_digest"], "contract_digest": actual["contract_digest"],
             "scanner_digest": actual["scanner_digest"]}
    return grant, evidence


def enforce(workflow, state, extra_ids=()):
    result = scan(workflow, state)
    allowed = approved_ids(workflow, state) | set(extra_ids)
    pending = [c for c in result["changes"] if c["id"] not in allowed]
    require(not result["errors"], f"Design coverage is unknown: {result['errors'][:3]}; run design-check")
    require(not pending, "Unapproved design drift blocks completion/delivery: " +
            "; ".join(f"{c['kind']} {c['path']}:{c['symbol']}" for c in pending[:5]) +
            ". Run design-check and submit a concrete design_approval (review-only: record the actual user decision).")
    return result


def check(workflow, output=None, proposal=None):
    state = workflow.load()
    result = scan(workflow, state, proposal)
    allowed = approved_ids(workflow, state)
    result["unapproved"] = [c["id"] for c in result["changes"] if c["id"] not in allowed]
    result["status"] = "blocked" if result["errors"] or result["unapproved"] else "pass"
    target = inside(workflow.root, output) if output else workflow.directory / "artifacts" / f"design-scan-{uuid.uuid4().hex}.json"
    require(target.is_relative_to(workflow.directory / "artifacts") and not target.exists(),
            "Write each design scan to a new task artifact; do not overwrite accepted evidence")
    atomic_json(target, result)
    return {"status": result["status"], "report": str(target), "base_sha": result["base_sha"],
            "changes": result["changes"], "errors": result["errors"], "unapproved": result["unapproved"],
            "coverage": result["coverage"], "review_requirements": result["review_requirements"]}
