"""Normalize tool diagnostics without replacing command or review evidence."""
from __future__ import annotations

from pathlib import Path

from .model import HarnessError, require
from .storage import inside, read_json, verify_snapshots


SEVERITY = {"suggestion": 0, "warning": 1, "blocker": 2}
COVERAGE_STATUSES = ("complete", "partial", "unavailable")
MAX_FINDINGS = 256
MAX_REPORT_BYTES = 1024 * 1024


def valid_text(value, limit: int) -> bool:
    if not isinstance(value, str) or len(value) > limit:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def read_check_report(path: Path) -> dict:
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_REPORT_BYTES,
            "Findings check must write a regular findings.json file of at most 1 MiB")
    try:
        report = read_json(path)
    except RecursionError as error:
        raise HarnessError("Static findings JSON is too deeply nested") from error
    coverage, findings = report.get("coverage"), report.get("findings")
    require(isinstance(coverage, dict) and coverage.get("status") in COVERAGE_STATUSES,
            "Static findings need complete, partial or unavailable coverage")
    reason = coverage.get("reason", "")
    require(valid_text(reason, 1000) and (coverage["status"] == "complete" or reason.strip()),
            "Incomplete static coverage needs a bounded reason")
    require(isinstance(findings, list) and len(findings) <= MAX_FINDINGS,
            f"Static report needs a findings array of at most {MAX_FINDINGS} items")
    clean = []
    for item in findings:
        require(isinstance(item, dict) and isinstance(item.get("severity"), str) and item["severity"] in SEVERITY,
                "Invalid static finding severity")
        finding = {"severity": item["severity"]}
        for key, limit in (("message", 2000), ("path", 1024), ("rule", 128), ("evidence", 2000)):
            if key in item or key == "message":
                value = item.get(key)
                require(valid_text(value, limit) and value.strip(), f"Invalid static finding {key}")
                finding[key] = value
        if "path" in finding:
            file = Path(finding["path"])
            require(not file.is_absolute() and ".." not in file.parts and "\x00" not in finding["path"],
                    "Static finding path must be repository-relative")
        if "line" in item:
            require("path" in finding and type(item["line"]) is int and item["line"] > 0,
                    "Static finding line needs a path and a positive integer")
            finding["line"] = item["line"]
        clean.append(finding)
    return {"coverage": {"status": coverage["status"], "reason": reason}, "findings": clean}


def identity(item: dict) -> tuple:
    # Optional legacy metadata is deliberately ignored unless it has the expected type.
    path, line, rule = (item.get(key) for key in ("path", "line", "rule"))
    key = ("rule", rule) if isinstance(rule, str) and rule else ("message", " ".join(item["message"].casefold().split()))
    return (path if isinstance(path, str) else None, line if type(line) is int else None,
            key)


def historical_review(workflow, state):
    for entry in reversed(state["history"]):
        item = entry["stages"].get("review", {})
        if item.get("status") != "done":
            continue
        path = item.get("report")
        try:
            evidence = [e for e in item.get("evidence", []) if e["path"] == path]
            require(path and evidence, "Previous review has no pinned report")
            verify_snapshots(workflow.root, evidence)
            return path, read_json(inside(workflow.root, path))
        except (HarnessError, OSError):
            return path, None
    return None, None


def summarized(item: dict) -> dict:
    return {k: item[k] for k in ("severity", "message", "path", "line", "rule", "sources", "resolved") if k in item}


def coverage_lines(report: dict) -> list[str]:
    analysis = report.get("details", {}).get("review_analysis")
    coverage = analysis.get("coverage") if isinstance(analysis, dict) else None
    if not isinstance(coverage, list):
        return []
    lines = []
    for item in coverage[:20]:
        # Reports created before findings normalization can have free-form details.
        if (not isinstance(item, dict) or not isinstance(item.get("check"), str)
                or item.get("status") not in COVERAGE_STATUSES):
            continue
        scope = item.get("scope")
        boundary = ""
        if isinstance(scope, dict) and scope.get("mode") == "changed":
            targets = scope.get("targets")
            if isinstance(targets, list) and targets and all(isinstance(name, str) for name in targets):
                boundary = " for targets " + ", ".join(f"`{name}`" for name in targets)
            else:
                boundary = " (scope unavailable)"
        lines.append(f"- `{item['check']}`: {item['status']}{boundary}")
    return lines


def merge_report(workflow, state, report, receipts):
    findings = report.get("findings")
    require(isinstance(findings, list), "An explicit findings array is required, including when empty")
    merged = {}
    coverage = []

    def add(item, source):
        require(isinstance(item, dict) and isinstance(item.get("severity"), str) and item["severity"] in SEVERITY
                and isinstance(item.get("message"), str) and item["message"].strip(), "Invalid review finding")
        key = identity(item)
        if key not in merged:
            merged[key] = {**item, "sources": [source]}
            return
        entry = merged[key]
        sources = list(dict.fromkeys([*entry["sources"], source]))
        prior_resolved = entry.get("resolved") is True
        incoming_resolved = item.get("resolved") is True
        if prior_resolved == incoming_resolved:
            preferred = max((entry, item), key=lambda f: SEVERITY[f["severity"]])
            combined = {**item, **entry, **preferred}
        else:
            combined = item if prior_resolved else entry
        merged[key] = {**combined, "sources": sources, "resolved": prior_resolved and incoming_resolved}

    for item in findings:
        add(item, "semantic")
    for run in receipts:
        if "analysis" not in run:
            continue
        analysis = run["analysis"]
        item = {"check": run["name"], "receipt": run["id"], **analysis["coverage"]}
        if "scope" in run:
            item["scope"] = run["scope"]
        coverage.append(item)
        for item in analysis["findings"]:
            add(item, f"check:{run['name']}")

    previous_path, previous = historical_review(workflow, state)
    old = {identity(f): f for f in (previous or {}).get("findings", []) if f.get("resolved") is not True}
    baseline = "verified" if previous is not None else "unavailable" if previous_path else "none"
    changes = {"new": [], "unchanged": [], "resolved": [], "not_reported": [], "unclassified": []}
    for key, item in merged.items():
        if item.get("resolved") is True:
            if key in old:
                changes["resolved"].append(summarized(item))
        else:
            category = "unclassified" if baseline == "unavailable" else "unchanged" if key in old else "new"
            changes[category].append(summarized(item))
    changes["not_reported"] = [summarized(f) for key, f in old.items() if key not in merged]
    return list(merged.values()), {"coverage": coverage, "previous_report": previous_path, "baseline": baseline,
                                   "delta": {kind: {"count": len(items), "items": items[:20]}
                                             for kind, items in changes.items()}}
