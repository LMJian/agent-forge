#!/usr/bin/env python3
"""Optional GitHub CLI adapter for PR creation/reuse and one-shot observation.

Uses explicit repository/head/base and --body-file. It never merges or sends comments.
The core workflow has no dependency on this adapter or on GitHub CLI.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def call(repo, *args, json_output=True):
    result = subprocess.run(["gh", *args, "--repo", repo], capture_output=True, text=True,
                            stdin=subprocess.DEVNULL, timeout=90)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "GitHub CLI failed")
    return json.loads(result.stdout) if json_output else result.stdout.strip()


def matching_pr(request, args, fields):
    # The reply to create may have been lost before a merge, closure or retarget.
    # Looking up open PRs on the original base alone would miss that write.
    limit = 100
    prs = call(args.repo, "pr", "list", "--head", request["branch"],
               "--state", "all", "--json", fields, "--limit", str(limit))
    if not isinstance(prs, list) or any(not isinstance(pr, dict) or
            pr.get("state") not in {"OPEN", "CLOSED", "MERGED"} or not pr.get("headRefOid") for pr in prs):
        raise ValueError("Incomplete PR history; reconcile before creating a request")
    matches = [pr for pr in prs if pr["headRefOid"] == request["head"] or pr["state"] == "OPEN"]
    if len(matches) > 1 or len(prs) >= limit:
        raise ValueError("Ambiguous or truncated PR history; reconcile explicitly")
    if not matches:
        return None
    return matches[0]


def pr_receipt(request, args, pr):
    if pr.get("state") not in ("OPEN", "MERGED"):
        raise ValueError("PR closed or state unknown; inspect before reopening or replacing it")
    if pr["headRefOid"] != request["head"]:
        raise ValueError("PR head does not match reviewed local HEAD; reconcile before continuing")
    if pr.get("isCrossRepository") is not False:
        raise ValueError("Cannot verify the reviewed branch for a fork or unknown source repository")
    if pr.get("baseRefName") != args.base or pr.get("headRefName") != request["branch"]:
        raise ValueError("PR target or source branch changed")
    return {"schema_version": 1, "status": "pass", "summary": "PR exists for the reviewed branch",
            "external_id": str(pr["number"]), "url": pr["url"], "head": pr["headRefOid"],
            "repo": args.repo, "base": args.base, "branch": request["branch"]}


def process(request, args):
    stage = request["stage"]
    if stage == "pr":
        if not args.base or not args.body_file or not args.title_file:
            raise ValueError("PR creation needs explicit --base, --title-file and --body-file")
        fields = "number,url,state,headRefOid,isCrossRepository,baseRefName,headRefName"
        pr = matching_pr(request, args, fields)
        if pr is None:
            title = Path(args.title_file).read_text().strip()
            body_path = Path(args.body_file).resolve()
            if not title or not body_path.read_text().strip():
                raise ValueError("PR title and body must be concrete and nonempty")
            try:
                url = call(args.repo, "pr", "create", "--head", request["branch"], "--base", args.base,
                           "--title", title, "--body-file", str(body_path), json_output=False)
                pr = call(args.repo, "pr", "view", url, "--json", fields)
                return pr_receipt(request, args, pr)
            except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
                return {"schema_version": 1, "status": "unknown",
                        "summary": f"PR creation or verification uncertain; inspect before retrying: {error}"}
        return pr_receipt(request, args, pr)
    if stage != "monitor":
        raise ValueError("GitHub adapter supports only pr and monitor")
    prior = [r for r in request["prior_results"] if r and r.get("external_id") and r.get("url")]
    if not prior:
        raise ValueError("No recorded PR receipt; create or reconcile the PR first")
    recorded = prior[-1]
    if (recorded.get("repo") != args.repo or not recorded.get("base") or not recorded.get("branch")
            or recorded["branch"] != request["branch"] or recorded.get("head") != request["head"]):
        raise ValueError("Missing or inconsistent recorded PR scope; refresh the PR receipt")
    pr = call(args.repo, "pr", "view", recorded["external_id"], "--json",
              "number,url,state,headRefOid,baseRefName,headRefName,isCrossRepository,"
              "reviewDecision,statusCheckRollup,comments,reviews")
    if pr["url"] != recorded["url"] or str(pr["number"]) != recorded["external_id"]:
        raise ValueError("Observed PR does not match the recorded PR; check the target repository")
    if (pr.get("isCrossRepository") is not False or pr.get("headRefName") != recorded["branch"]
            or pr.get("baseRefName") != recorded["base"]):
        raise ValueError("Recorded PR source or target changed; reconcile before continuing")
    state = pr["state"].lower()
    if pr["headRefOid"] != request["head"]:
        raise ValueError("Remote PR head changed; inspect and review the actual branch before proceeding")
    return {"schema_version": 1, "status": "pass" if state == "merged" else "pending",
            "summary": f"PR is {state}", "state": state, "external_id": str(pr["number"]),
            "url": pr["url"], "head": pr["headRefOid"], "signals": pr,
            "repo": args.repo, "base": recorded["base"], "branch": recorded["branch"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True, help="[HOST/]OWNER/REPO")
    parser.add_argument("--base")
    parser.add_argument("--title-file")
    parser.add_argument("--body-file")
    args = parser.parse_args()
    request = json.loads(Path(os.environ["HARNESS_REQUEST"]).read_text())
    response = process(request, args)
    print(json.dumps(response))
    if response["status"] == "unknown":
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps({"schema_version": 1, "status": "fail", "summary": str(error)}))
        sys.exit(1)
