#!/usr/bin/env python3
"""Optional Git remote push adapter. Only publish fast-forward updates."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--remote", required=True)
    args = parser.parse_args()
    request = json.loads(Path(os.environ["HARNESS_REQUEST"]).read_text())
    if request["stage"] != "push" or args.remote.startswith("-"):
        raise ValueError("Expected push stage and an explicit remote name")

    def git(*argv, timeout=15):
        return subprocess.run(["git", *argv], cwd=request["repository"], check=True,
                              stdout=subprocess.PIPE, stderr=sys.stderr, text=True,
                              stdin=subprocess.DEVNULL, timeout=timeout).stdout.strip()

    ref = f"refs/heads/{request['branch']}"
    if git("symbolic-ref", "HEAD") != ref or git("rev-parse", "--verify", "HEAD") != request["head"]:
        raise ValueError("Current branch or HEAD changed after review")
    destinations = git("remote", "get-url", "--push", "--all", args.remote).splitlines()
    if not destinations:
        raise ValueError("Remote has no push destination")
    previous = request.get("expected_remote_head")
    if previous:
        for destination in destinations:
            if git("ls-remote", "--exit-code", "--", destination, ref).split() != [previous, ref]:
                raise ValueError("Remote source changed after MR review; refresh the review before pushing")
        # The lease checks the exact old ref during the write. The ancestry check
        # ensures it cannot authorize a history rewrite.
        try:
            git("--no-replace-objects", "merge-base", "--is-ancestor", previous, request["head"])
        except subprocess.CalledProcessError as error:
            raise ValueError("Reviewed commit must fast-forward the MR's remote source") from error
    # Force revision parsing even if a branch or tag is named after the SHA.
    try:
        push_and_verify(git, args.remote, request["head"], ref, destinations, previous=previous)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(json.dumps({"schema_version": 1, "status": "unknown", "summary": str(error)}))
        sys.exit(1)
    # A literal commit refspec cannot use -u. Match its settings even if the
    # remote has a custom fetch mapping or does not fetch this branch.
    summary = "Reviewed branch pushed"
    try:
        git("config", "--local", "--replace-all", f"branch.{request['branch']}.remote", args.remote)
        git("config", "--local", "--replace-all", f"branch.{request['branch']}.merge", ref)
    except (OSError, subprocess.SubprocessError) as error:
        summary += f". Remote verified, but local upstream setup failed: {error}"
    print(json.dumps({"schema_version": 1, "status": "pass", "summary": summary,
                      "remote": args.remote, "head": request["head"], "remote_head": request["head"], "ref": ref}))


def push_and_verify(git, remote, head, ref, destinations, *, previous=None):
    lease = [f"--force-with-lease={ref}:{previous}"] if previous else []
    git("push", "--no-follow-tags", *lease, remote, f"{head}^{{commit}}:{ref}", timeout=180)
    # A named remote's fetch URL may differ from its push URLs. Verify every
    # destination that Git actually pushes to, including pushInsteadOf rewrites.
    for destination in destinations:
        observed = git("ls-remote", "--exit-code", "--", destination, ref, timeout=60)
        if observed.split() != [head, ref]:
            raise ValueError("Push returned but a push destination's branch does not match the reviewed commit; reconcile before retrying")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(json.dumps({"schema_version": 1, "status": "fail", "summary": str(error)}))
        sys.exit(1)
