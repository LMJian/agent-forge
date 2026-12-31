"""Read-only MR evidence, bound to the selected repository and source revision."""
from __future__ import annotations

import json
import re
import subprocess
from urllib.parse import urlsplit

from . import check_scope, git
from .model import HarnessError, digest, nonempty, require


SUCCESS = {"success", "succeeded"}
FAILED = {"failure", "failed", "error", "timed_out", "action_required", "startup_failure"}


def priority(state):
    if state in FAILED:
        return 3
    if state in SUCCESS:
        return 0
    return 1 if state in {"skipped", "neutral"} else 2


def query(root, *args):
    try:
        run = subprocess.run(args, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=40)
        require(run.returncode == 0, f"{args[0]} failed to read MR evidence; check access and CLI setup")
        require(len(run.stdout) <= 16 * 1024 * 1024, "MR response too large")
        obj = json.loads(run.stdout)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        raise HarnessError(f"Cannot read MR evidence from {args[0]}: {type(exc).__name__}") from exc
    require(isinstance(obj, dict), "Invalid MR response")
    return obj


def identity(root, link, *, origin=None):
    url = urlsplit(link)
    match = re.fullmatch(r"/([\w.-]+(?:/[\w.-]+)+)/(pull|merge_requests)/(\d+)/?", url.path)
    require(url.scheme == "https" and url.hostname and url.username is None and match, "Expected an HTTPS MR or PR URL")
    repo, kind, number = match.groups()
    require(not set(repo.split("/")).intersection({".", ".."}), "Invalid repository path")
    if origin is None:
        origin = git.git(root, "remote", "get-url", "origin")
    remote = urlsplit(re.sub(r"^git@([^:]+):", r"ssh://git@\1/", origin))
    require(repo == remote.path.strip("/").removesuffix(".git") and remote.hostname == url.hostname,
            "MR URL must match this checkout's origin")
    return repo, kind, number


def snapshot(root, link):
    repo, kind, number = identity(root, link)
    link = urlsplit(link)._replace(query="", fragment="").geturl()
    rows = []
    if kind == "pull":
        fields = "headRefOid,baseRefOid,baseRefName,headRefName,title,body,statusCheckRollup,state,isCrossRepository"
        info = query(root, "gh", "pr", "view", link, "--json", fields)
        sha, target = info.get("headRefOid"), info.get("baseRefOid")
        title, body = info.get("title"), info.get("body")
        source, branch = info.get("headRefName"), info.get("baseRefName")
        require(info.get("state") == "OPEN", "Expected an open PR")
        require(info.get("isCrossRepository") is False, "Fork PRs require explicit offline --target-ref review")
        rollup = info.get("statusCheckRollup")
        require(isinstance(rollup, list) and len(rollup) < 100, "Missing or potentially truncated PR checks")
        for run in rollup:
            require(isinstance(run, dict), "Malformed PR check")
            name = run.get("name") or run.get("context")
            if run.get("workflowName"):
                name = f"{run['workflowName']} / {name}"
            rows.append((name, run.get("conclusion") or run.get("state") or run.get("status"), []))
    else:
        def read(*args):
            result = query(root, "bytedcli", "-j", "codebase", *args, "-R", repo)
            require(result.get("status") == "success" and isinstance(result.get("data"), dict),
                    "Codebase MR query failed")
            return result["data"]

        data = read("mr", "view", number)
        info, version = data.get("merge_request") or {}, data.get("version") or {}
        require(isinstance(info, dict) and isinstance(version, dict), "Malformed MR version")
        require(info.get("Status") == "open" and str(info.get("Number")) == number, "Expected matching open MR")
        sha, target = version.get("SourceCommitId"), version.get("TargetCommitId")
        title, body = info.get("Title"), info.get("Description")
        source, branch = info.get("SourceBranchName"), info.get("TargetBranchName")
        require(isinstance(sha, str) and re.fullmatch("[a-f0-9]{40}(?:[a-f0-9]{24})?", sha), "Invalid MR source commit")
        result = read("checks", "list", "--commit", sha, "--mr", number)
        runs = result.get("check_runs")
        require(isinstance(runs, list) and isinstance(result.get("ref"), dict) and result["ref"].get("commit") == sha
                and result.get("total_count", len(runs)) == len(runs), "Missing, partial or mismatched CI response")
        for run in runs:
            require(isinstance(run, dict) and run.get("CommitId") == sha, "CI returned another commit")
            annotations = run.get("Annotations") or []
            require(isinstance(annotations, list) and all(isinstance(a, dict) for a in annotations),
                    "Malformed CI annotations")
            paths = sorted({a["Path"].removeprefix("./") for a in annotations if isinstance(a.get("Path"), str)})
            rows.append((run.get("Name"), run.get("Conclusion") or run.get("Status"), paths))
    for oid in (sha, target):
        require(isinstance(oid, str) and re.fullmatch("[a-f0-9]{40}(?:[a-f0-9]{24})?", oid), "Missing MR commit")
    require(isinstance(title, str) and title.strip(), "Missing MR title")
    require(source and branch and source != branch, "Missing or ambiguous branch identity")
    require(len(rows) <= 512, "Too many CI results")
    checks = {}
    for name, status, paths in rows:
        name = nonempty(name, "CI name")
        status = nonempty(status or "unknown", "CI status").lower()
        # Keep duplicates conservative: one passing matrix leg cannot clear another failure.
        prior = checks.get(name)
        if prior and priority(prior["state"]) > priority(status):
            continue
        if prior and priority(prior["state"]) == priority(status):
            paths = sorted(set(paths) | set(prior["paths"]))
        checks[name] = {"state": status, "paths": paths[:20],
                        "truncated": len(paths) > 20 or bool(prior and prior["truncated"])}
    if not checks:
        checks["<no checks returned>"] = {"state": "unknown", "paths": []}
    return {"url": link, "source": source, "target": branch, "head": sha, "target_sha": target,
            "description_id": digest([title, body]), "checks": checks}


def pending(snap):
    return {k: v for k, v in snap["checks"].items() if v["state"] not in SUCCESS}


def begin(root, link):
    snap = snapshot(root, link)
    require(git.is_ancestor(root, snap["head"]), "MR source must be present in this checkout's HEAD")
    # Compare against the actual target, even if the caller passed a recent patch as --base.
    snap["base"] = git.git(root, "merge-base", snap["target_sha"], snap["head"])
    return snap


def readback(root, state):
    original = state["mr"]
    live = snapshot(root, original["url"])
    require(all(live[k] == original[k] for k in ("source", "target")), "MR branches changed")
    # Completed reviews remain bound to their reviewed commit after local HEAD moves.
    expected = state.get("stages", {}).get("review", {}).get("head") or git.head(root)
    checks = pending(live)
    for name in original["checks"]:
        if name not in live["checks"] and name != "<no checks returned>":
            checks[name] = {"state": "missing", "paths": []}
    failed = any(v["state"] in FAILED for v in checks.values())
    if live["head"] != expected:
        status = "head_mismatch"
    elif live["target_sha"] != original["target_sha"]:
        status = "target_mismatch"
    else:
        status = "failed" if failed else "incomplete" if checks else "passed"
    return {"status": status, "head": live["head"], "expected": expected, "outstanding": checks,
            "target_sha": live["target_sha"], "expected_target_sha": original["target_sha"],
            "description_id": live["description_id"],
            "description_changed": live["description_id"] != original["description_id"]}


def validate(root, state, report):
    old = state.get("mr")
    if not old:
        return
    live = snapshot(root, old["url"])
    require(all(live[k] == old[k] for k in ("source", "target", "head", "target_sha")),
            "MR base or source changed; refresh the full review before delivery")
    answer = report["details"].get("mr_review")
    require(isinstance(answer, dict) and answer.get("head") == live["head"] and
            answer.get("description_id") == live["description_id"], "Review current MR title and description against the diff")
    require(answer.get("description") in ("aligned", "outdated"), "Assess the MR description")
    nonempty(answer.get("contract"), "actual contract, SDK, verification and deferred scope")
    warnings = {f["message"] for f in report["findings"] if f["severity"] == "warning" and not f.get("resolved")}
    if answer["description"] == "outdated":
        require(answer.get("contract") in warnings, "Keep obsolete MR text visible as an unresolved warning")
    responses = answer.get("checks", {})
    require(isinstance(responses, dict), "Expected MR check dispositions")
    changed = None
    for name in sorted(old["checks"].keys() | live["checks"].keys()):
        if name == "<no checks returned>" and name not in live["checks"]:
            continue
        failure = live["checks"].get(name, {"state": "missing", "paths": []})
        previous = old["checks"].get(name)
        if previous and previous["state"] in FAILED and priority(failure["state"]) in {1, 2}:
            failure = previous
        if live["checks"].get(name, {}).get("state") in SUCCESS:
            continue
        item = responses.get(name)
        require(isinstance(item, dict) and item.get("state") == failure["state"], f"Unaddressed CI check: {name}")
        reason = nonempty(item.get("reason"), f"{name}: cause and outcome")
        if item.get("status") == "local_fix":
            require(failure["state"] in FAILED, f"{name}: a non-executed check cannot be a local fix")
            require(git.head(root) != live["head"] or not git.clean(root), "No candidate change for failed CI")
            require(item.get("check") in state["config"]["stage_checks"]["review"] and
                    any(run["name"] == item["check"] and run["id"] in report["checks"] and run["status"] == "passed"
                        for run in state["runs"]), f"{name}: missing local check")
            # A green unit suite alone cannot stand in for lint or coverage.
            spec = state["config"]["checks"][item["check"]]
            for pattern in (r"lint", r"coverage|(?:^|[\W_])cov(?:$|[\W_])|覆盖率"):
                if re.search(pattern, name, re.I):
                    require(re.search(pattern, " ".join([item["check"], *spec["argv"]]), re.I),
                            f"{name}: use a matching lint or coverage check, or disclose the platform gap")
            nonempty(item.get("reproduction"), f"{name}: local equivalent and verification result")
        else:
            if item.get("status") == "unrelated":
                if changed is None:
                    changed = set(check_scope.changed_paths(root, state["base_sha"])["paths"])
                require(failure["paths"] and not failure.get("truncated") and not changed.intersection(failure["paths"]),
                        f"{name}: annotations do not establish an unrelated path")
            if failure["state"] in FAILED:
                require(item.get("status") != "pending", f"{name}: classify known CI failure")
            require(item.get("status") in ("external", "pending", "unrelated") and reason in warnings,
                    f"{name}: incomplete checks must remain explicit unresolved warnings")
