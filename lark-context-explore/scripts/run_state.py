#!/usr/bin/env python3
"""Local ledger. Never launches Lark, authenticates, fetches Git, or renders a browser."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import html
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import uuid

from check_artifacts import active_seconds, budget_status, stamp
from record_validation import context_key, digest, local_path, private_directory, private_file
from workflow import (apply_updates, operation, option_matches, option_value, probe_key,
                      read_allowed, request_options_match, require_publish_target, response_metadata,
                      restore_summary, verify_retry, write_kind)


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, value):
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    with private_file(temp, "x") as out:
        json.dump(value, out, ensure_ascii=False, indent=2)
        out.write("\n")
    os.replace(temp, path)


def load_run(root):
    run = json.loads((root / "run.json").read_text())
    if run.get("schema_version") != 2:
        raise ValueError("v1 is read-only legacy; start a new v2 directory, do not invent old receipts")
    return run


def interrupted_batch(root, run):
    journal = root / ".ledger-transaction.json"
    if not journal.exists():
        return None
    if journal.is_symlink():
        raise ValueError("refuse linked batch transaction")
    batch = json.loads(journal.read_text())
    # update can only change questions, coverage, leads, rounds and evidence.
    # A journal from another task or before a later reservation cannot replace this ledger.
    ignored = {"questions", "coverage", "pending_leads", "rounds", "active_seconds"}
    def snapshot(record):
        return {key: value for key, value in record.items() if key not in ignored}
    if run.get("run_id") and batch["run"].get("run_id") == run["run_id"]:
        # A first update to an older v2 record may have added only derived fields
        # to its journal before the process stopped between the replacements.
        for record in (run, batch["run"]):
            for call in record["calls"]:
                restore_summary(root, call)
    if not run.get("run_id") or snapshot(batch["run"]) != snapshot(run):
        raise ValueError("batch transaction belongs to another task or an earlier ledger")
    return batch


def resume_status(root):
    """Read a single atomically replaced snapshot. Never authorize a call from this preview."""
    private_directory(root)
    run = load_run(root)
    batch = interrupted_batch(root, run)
    pending = [c["id"] for c in run["calls"] if c["outcome"] == "pending"]
    operations = {}
    for kind, attempts in run["operations"].items():
        if not attempts:
            continue
        item = attempts[-1]
        write = next((c for c in run["calls"] if c.get("operation_request_tag") == item["request_tag"]), {})
        operations[kind] = {"state": item["status"], "write_call_id": write.get("id"),
                            "write_outcome": write.get("outcome"), "release_id": item.get("release_id"),
                            "verification_recorded": bool(item.get("verification"))}
    return {"budget_status": {p: budget_status(run, p) for p in ("collection", "delivery")},
            "active_seconds": active_seconds(run), "calls_reserved": len(run["calls"]),
            "pending_calls": pending, "batch_recovery_pending": bool(batch), "operations": operations,
            "active_phase": (run["clock"]["running"] or {}).get("phase")}


@contextmanager
def ledger(root):
    private_directory(root)
    with private_file(root / ".ledger.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        run = load_run(root)
        transaction = interrupted_batch(root, run)
        if transaction:
            run = transaction["run"]
            save(root / "evidence.json", transaction["evidence"])
            save(root / "run.json", run)
            (root / ".ledger-transaction.json").unlink()
        for call in run["calls"]:
            restore_summary(root, call)
        yield run
        run["active_seconds"] = active_seconds(run)
        save(root / "run.json", run)


def clock(run, action, phase=None, reason=None):
    if action not in ("start", "pause", "resume"):
        raise ValueError("explicit clock action required")
    current = run["clock"]["running"]
    if action == "pause":
        if not current or not reason:
            raise ValueError("pause requires an active clock and reason")
        run["clock"]["segments"].append({**current, "ended_at": now(), "reason": reason})
        run["clock"]["running"] = None
    else:
        if current or phase not in ("collection", "delivery"):
            raise ValueError("pause before start/resume; supply phase")
        run["clock"]["running"] = {"phase": phase, "started_at": now()}
    return run["clock"]


def set_budget(run, plan):
    # A default plan may be selected once before any calls. Later increases need the user's instruction.
    authority = plan.get("authority")
    if authority not in ("default", "user") or not plan.get("reason"):
        raise ValueError("budget plan needs authority and reason")
    if authority == "default" and (run["calls"] or run["budget_changes"]):
        raise ValueError("default budget can only be planned once before collection")
    if authority == "user" and not plan.get("user_instruction"):
        raise ValueError("user budget change needs exact instruction or message locator")
    limits = plan["limits"]
    for phase in ("collection", "delivery", "total"):
        for unit in ("calls", "seconds"):
            if type(limits[phase][unit]) is not int or limits[phase][unit] < 0:
                raise ValueError("budget limits must be nonnegative integers")
    if any(limits["collection"][u] + limits["delivery"][u] > limits["total"][u] for u in ("calls", "seconds")):
        raise ValueError("phase allocations must fit total and preserve delivery reserve")
    run["budget_changes"].append({"at": now(), "previous": run["limits"], **plan})
    run["limits"] = limits
    run["budget_policy"] = "user_hard" if authority == "user" else "default"
    return {"limits": limits, "policy": run["budget_policy"]}


def prepare(root, run, request, probe=False):
    phase = request.get("phase", "collection")
    if phase not in ("collection", "delivery"):
        raise ValueError("invalid phase")
    if not run["clock"]["running"] or run["clock"]["running"]["phase"] != phase:
        raise ValueError("start/resume the correct phase clock before a call")
    if budget_status(run, phase) != "available":
        raise ValueError("budget exhausted; no new request reserved")
    argv = request.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(v, str) and v for v in argv):
        raise ValueError("supply complete argv array, not a label or shell command")
    if Path(argv[0]).name != "lark-cli" or not option_matches(argv, "--as", "user"):
        raise ValueError("this recorder expects lark-cli argv with --as user")
    if len(argv) < 2 or argv[1] in ("auth", "config"):
        raise ValueError("do not record credentials or authentication workflows here")
    ctx = request.get("execution_context", {})
    if not all(isinstance(ctx.get(k), str) and ctx[k] for k in ("runner", "sandbox", "identity")) or ctx["identity"] != "user":
        raise ValueError("execution_context needs runner, sandbox, identity=user")
    if not request_options_match(argv, ctx):
        raise ValueError("use one nonempty page token and match --profile to execution_context.profile")
    key = context_key(ctx)
    scope_key = probe_key(key, argv)
    if any(c["context_key"] == key and c.get("is_probe") and c["outcome"] == "pending" for c in run["calls"]):
        raise ValueError("wait for the single probe before parallel calls")
    verified = run["probes"].get(scope_key, {})
    kind = write_kind(argv)
    if kind:
        allowed = run["delivery"]["document"] if kind == "document" else run["delivery"]["publish"]
        attempts = run["operations"][kind]
        if probe or phase != "delivery" or not allowed or run["delivery"]["read_only"] or not attempts or attempts[-1]["status"] != "inflight":
            raise ValueError("write needs authorized delivery and a bound inflight operation")
        if len(attempts) > 1:
            verify_retry(root, run, kind, attempts[-2])
        if kind in ("document", "publish"):
            item = attempts[-1]
            artifact = run["artifacts"][item["content_artifact"]]
            option, expected = ("--content", "@" + artifact["path"]) if kind == "document" else ("--path", artifact["path"])
            if not option_matches(argv, option, expected) or digest(local_path(root, artifact["path"])) != item["content_sha256"]:
                raise ValueError("write argv/file does not match bound input artifact")
        if kind == "publish":
            require_publish_target(root, run, argv, key)
        if any(c.get("operation_request_tag") == attempts[-1]["request_tag"] for c in run["calls"]):
            raise ValueError("write already reserved; record/reconcile its result instead of repeating")
        if not verified.get("verified"):
            verified = next((v for k, v in run["probes"].items() if k.startswith(key + ":") and v.get("verified")), {})
    elif not read_allowed(argv, probe=probe):
        raise ValueError("expected a supported read command; probes must be bounded")
    if phase == "delivery" and argv[1:3] == ["apps", "+release-get"] and run["operations"]["publish"]:
        require_publish_target(root, run, argv)
    if not probe and not verified.get("verified"):
        raise ValueError("new/unverified execution context or domain: reserve one probe first")
    qids = request.get("question_ids", [])
    known = {q["id"] for q in run["questions"]}
    if (not probe and not qids) or any(q not in known for q in qids):
        raise ValueError("non-probe calls must name existing question_ids")
    if argv[1:3] == ["docs", "+fetch"]:
        scope = option_value(argv, "--scope")
        if not scope:
            raise ValueError("one explicit docs fetch scope required")
        if scope == "full" and not request.get("full_read_reason"):
            raise ValueError("full document read requires full_read_reason; prefer section/keyword")
    cid = "call-" + uuid.uuid4().hex[:16]
    folder = root / "calls" / cid
    private_directory(root)
    private_directory(folder.parent, create=True)
    folder.mkdir(mode=0o700)
    for stream in ("stdout", "stderr"):
        with private_file(folder / (stream + ".capture"), "xb"):
            pass
    call = {"id": cid, "phase": phase, "argv": argv, "command": json.dumps(argv, ensure_ascii=False),
            "execution_context": ctx, "context_key": key, "probe_scope": argv[1],
            "is_probe": probe, "is_discovery": False,
            "discovery_reason": request.get("discovery_reason"), "question_ids": qids,
            "probe_call_id": None if probe else verified["call_id"],
            "started_at": now(), "outcome": "pending", "full_read_reason": request.get("full_read_reason")}
    if kind:
        call["operation_request_tag"] = run["operations"][kind][-1]["request_tag"]
    run["calls"].append(call)
    return {"call_id": cid, "argv": argv, "capture_stdout": f"calls/{cid}/stdout.capture",
            "capture_stderr": f"calls/{cid}/stderr.capture", "instruction": "Execute natively using the recorded context; this tool has executed nothing."}


def close_read(root, run, cid, reason):
    """Close a stopped read with no receipt. Never release budget or settle a write."""
    call = next((c for c in run["calls"] if c["id"] == cid), None)
    if (not call or call["outcome"] != "pending" or call.get("operation_request_tag") or
            not read_allowed(call["argv"]) or not isinstance(reason, str) or not reason.strip()):
        raise ValueError("only a stopped pending read can be closed with an explicit reason")
    folder = root / "calls" / cid
    private_directory(folder)
    for stream in ("stdout", "stderr"):
        sealed = folder / (stream + ".raw")
        capture = folder / (stream + ".capture")
        if sealed.exists() or sealed.is_symlink() or capture.is_symlink() or capture.stat().st_size:
            raise ValueError("capture exists; preserve and reconcile the original receipt")
    call.update(outcome="interrupted", finished_at=now(), interruption_reason=reason)
    run["probes"].pop(probe_key(call["context_key"], call["argv"]), None)
    return {"call_id": cid, "outcome": "interrupted", "next": "new probe required for this domain"}


def context_failed(response, raw, stderr_raw):
    """Identify lost identity/connectivity without treating object-level 403 as logout."""
    if response.get("identity") not in (None, "user"):
        return True
    # Only inspect error metadata for JSON responses, not retrieved document text.
    fields = ("error", "errors", "message", "code", "status", "status_code", "http_status", "http_status_code")
    diagnostic = (json.dumps({k: response[k] for k in fields if k in response}) if response
                  else raw.decode("utf-8", errors="replace"))
    diagnostic = (diagnostic + "\n" + stderr_raw.decode("utf-8", errors="replace")).lower()
    return bool(re.search(
        r'\bunauthori[sz]ed\b|\bhttp(?:/\d(?:\.\d)?)?\s*[:=]?\s*401\b|'
        r'"(?:code|status|status_code|http_status|http_status_code)"\s*:\s*"?401\b|'
        r'keychain|invalid[ _]grant|(?:invalid|expired)[ _](?:access[ _])?token|'
        r'(?:access[ _])?token[ _](?:expired|invalid)|could not resolve|no such host|'
        r'name or service not known|temporary failure in name resolution|'
        r'connection (?:refused|reset|aborted)|failed to (?:connect|establish a new connection)|'
        r'network is unreachable|no route to host|timed?\s*out|timeout|'
        r'\b(?:econnrefused|econnreset|econnaborted|enetunreach|ehostunreach|etimedout|enotfound|eai_again)\b',
        diagnostic))


def finish(root, run, cid, stdout, stderr, exit_code):
    call = next((c for c in run["calls"] if c["id"] == cid), None)
    if not call or call["outcome"] != "pending":
        raise ValueError("unknown or already sealed call; retries need a new reservation")
    private_directory(root)
    private_directory(root / "calls")
    private_directory(root / "calls" / cid)
    def capture(name, stream):
        expected = f"calls/{cid}/{stream}.capture"
        if name != expected:
            raise ValueError("finish requires this call's reserved capture path")
        path = root / expected
        metadata = path.lstat()
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or
                metadata.st_uid != os.geteuid() or metadata.st_mode & 0o077):
            raise ValueError("use this call's private unlinked capture file")
        return path.read_bytes()
    raw = capture(stdout, "stdout")
    stderr_raw = capture(stderr, "stderr")
    try:
        response = json.loads(raw)
        if not isinstance(response, dict):
            response = {}
    except (ValueError, UnicodeError):
        response = {}
    success = exit_code == 0 and response.get("ok") is True and response.get("identity") == "user"
    for stream, content in (("stdout", raw), ("stderr", stderr_raw)):
        destination = root / "calls" / cid / (stream + ".raw")
        # Exclusive create plus hashes: never overwrite an earlier attempt's evidence.
        if destination.is_symlink():
            raise ValueError("sealed capture must not be a symlink")
        if destination.exists():
            if destination.read_bytes() != content:
                raise ValueError("sealed capture differs; do not replace previous evidence")
        else:
            with private_file(destination, "xb") as out:
                out.write(content)
        call[stream] = {"path": str(destination.relative_to(root)), "sha256": digest(destination), "bytes": destination.stat().st_size}
    call.update(finished_at=now(), exit_code=exit_code, outcome="success" if success else "failed")
    lost_context = not success and context_failed(response, raw, stderr_raw)
    if lost_context:
        call["context_failure"] = True
        run.setdefault("context_failures", {})[call["context_key"]] = call["finished_at"]
        for key, value in run["probes"].items():
            if key == call["context_key"] or key.startswith(call["context_key"] + ":"):
                value["verified"] = False
    if call["is_probe"]:
        last_failure = run.get("context_failures", {}).get(call["context_key"])
        run["probes"][probe_key(call["context_key"], call["argv"])] = {
            "verified": success and (not last_failure or stamp(call["started_at"]) > stamp(last_failure)),
            "call_id": cid, "at": call["finished_at"]}
    data = response.get("data")
    doc = data.get("document") if isinstance(data, dict) else None
    doc = doc if isinstance(doc, dict) else {}
    call["response_summary"] = {"identity": response.get("identity"), "ok": response.get("ok"),
        "revision": doc.get("revision_id"),
        "content_chars": len(doc["content"]) if isinstance(doc.get("content"), str) else 0}
    call["response_summary"].update(response_metadata(response, call["argv"]))
    return {"call_id": cid, "outcome": call["outcome"], **call["response_summary"],
            "large_response": call["stdout"]["bytes"] > 16000,
            "next": "Read scoped excerpts, not the raw body." if success else "Inspect a bounded error excerpt; do not launch a batch on this context."}


def source(root, run, args):
    evidence = json.loads((root / "evidence.json").read_text())
    apply_updates(run, evidence, {"sources": [{
        "id": args.id, "kind": args.kind, "locator": args.locator, "call_id": args.call_id,
        "provenance": args.provenance, "scope": args.scope}]}, root=root)
    save(root / "evidence.json", evidence)
    return evidence["sources"][-1]


def repository(run, rid, path, remote_result=None):
    if not rid or not path:
        raise ValueError("repository needs --id and --file path")
    path = path.resolve()
    def git(*argv):
        return subprocess.check_output(["git", "--no-optional-locks", "-C", str(path), *argv], text=True, timeout=15).strip()
    item = {"id": rid, "path": str(path), "head": git("rev-parse", "HEAD"),
            "branch": git("branch", "--show-current"), "dirty": bool(git("status", "--porcelain")),
            "observed_at": now()}
    if remote_result:
        lines = remote_result.read_text().strip().splitlines()
        if len(lines) != 1 or not re.fullmatch(r"[0-9a-f]{40,64}\s+refs/heads/[^\s]+", lines[0]):
            raise ValueError("remote result must contain exactly one ls-remote branch")
        item.update(remote_head=lines[0].split()[0], remote_ref=lines[0].split()[1],
                    remote_receipt=str(remote_result.resolve()), remote_receipt_sha256=digest(remote_result))
    same_branch = item.get("remote_ref") == "refs/heads/" + item["branch"]
    item["version_status"] = "unverified" if not item.get("remote_head") else ("matched" if same_branch and item["head"] == item["remote_head"] else "different")
    if any(r["id"] == rid for r in run["repositories"]):
        raise ValueError("repository snapshot ID exists; use a new ID to preserve history")
    run["repositories"].append(item)
    return item


def excerpt(root, filename, terms, cap=6000, max_hits=8):
    if not 1 <= cap <= 12000 or not 1 <= max_hits <= 20:
        raise ValueError("excerpt cap is 1..12000 characters, hits 1..20")
    raw = local_path(root, filename).read_text()
    try:
        data = json.loads(raw)
        inner = data.get("data") if isinstance(data, dict) else None
        doc = inner.get("document") if isinstance(inner, dict) else None
        text = doc.get("content") if isinstance(doc, dict) else None
        if not isinstance(text, str):
            items = inner.get("items") if isinstance(inner, dict) else None
            text = ("\n".join(json.dumps(item, ensure_ascii=False) for item in items)
                    if isinstance(items, list) and items else raw)
    except ValueError:
        text = raw
    text = re.sub(r"</(?:p|h[1-6]|li|tr)>|<br\s*/?>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    if not terms or not all(terms):
        raise ValueError("provide nonempty search terms")
    pattern = re.compile("|".join(map(re.escape, terms)), re.IGNORECASE)
    matches, windows, left, omitted = 0, [], cap, False
    for index, line in enumerate(text.splitlines(), 1):
        match = pattern.search(line)
        if not match:
            continue
        matches += 1
        prefix = f"{index}: "
        room = left - len(prefix) - bool(windows)
        if matches > max_hits or room < len(match[0]):
            omitted = True
            continue
        start = max(0, min(len(line) - room, match.start() - (room - len(match[0])) // 2))
        window = line[start:start + room]
        omitted |= len(window) < len(line)
        left -= len(prefix) + len(window) + bool(windows)
        windows.append(prefix + window)
    return {"file": filename, "terms": terms, "matches": matches, "truncated": omitted, "excerpt": "\n".join(windows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["clock", "budget", "questions", "prepare", "finish", "close-read", "source", "repository", "artifact", "mermaid", "excerpt", "status", "update", "operation"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--file", type=Path)
    parser.add_argument("--phase", choices=["collection", "delivery"])
    parser.add_argument("--clock-action", choices=["start", "pause", "resume"])
    parser.add_argument("--reason")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--call-id")
    parser.add_argument("--stdout")
    parser.add_argument("--stderr")
    parser.add_argument("--exit-code", type=int)
    parser.add_argument("--id")
    parser.add_argument("--kind", default="document")
    parser.add_argument("--locator")
    parser.add_argument("--scope")
    parser.add_argument("--provenance", choices=["primary", "secondary", "direct"], default="primary")
    parser.add_argument("--remote-result", type=Path)
    parser.add_argument("--mermaid-module", type=Path)
    parser.add_argument("--keyword", action="append")
    parser.add_argument("--max-chars", type=int, default=6000)
    parser.add_argument("--update-file", type=Path, help="Batch source/claim/question/coverage updates with finish")
    args = parser.parse_args()
    root = args.directory.absolute()
    try:
        if args.action == "status":
            result = resume_status(root)
        elif args.action == "excerpt":
            if not args.file or not args.keyword:
                raise ValueError("excerpt requires --file and --keyword")
            result = excerpt(root, str(args.file), args.keyword, args.max_chars)
        else:
            with ledger(root) as run:
                if args.action == "clock":
                    result = clock(run, args.clock_action, args.phase, args.reason)
                elif args.action in ("budget", "prepare", "questions"):
                    data = json.loads(args.file.read_text())
                    if args.action == "budget":
                        result = set_budget(run, data)
                    elif args.action == "prepare":
                        result = prepare(root, run, data, args.probe)
                    else:
                        if not isinstance(data, list) or not data or len({q["id"] for q in data}) != len(data):
                            raise ValueError("questions must be nonempty with unique IDs")
                        referenced = {q for c in run["calls"] for q in c.get("question_ids", [])}
                        if not referenced <= {q["id"] for q in data}:
                            raise ValueError("cannot remove questions referenced by calls")
                        run["questions"] = data
                        result = {"questions": len(data)}
                elif args.action == "close-read":
                    result = close_read(root, run, args.call_id, args.reason)
                elif args.action == "finish":
                    if args.exit_code is None:
                        raise ValueError("finish requires actual exit code")
                    result = finish(root, run, args.call_id, args.stdout, args.stderr, args.exit_code)
                    # Always commit the actual receipt even if a later optional update is invalid.
                    save(root / "run.json", run)
                    if args.update_file:
                        evidence = json.loads((root / "evidence.json").read_text())
                        data = json.loads(args.update_file.read_text())
                        for entry in data.get("sources", []):
                            entry.setdefault("call_id", args.call_id)
                        result["updates"] = apply_updates(run, evidence, data, root=root)
                        commit_updates(root, run, evidence)
                elif args.action == "update":
                    evidence = json.loads((root / "evidence.json").read_text())
                    result = apply_updates(run, evidence, json.loads(args.file.read_text()), root=root)
                    commit_updates(root, run, evidence)
                elif args.action == "operation":
                    result = operation(root, run, json.loads(args.file.read_text()))
                elif args.action == "source":
                    if not all((args.id, args.locator, args.scope)):
                        raise ValueError("source needs ID, locator and actual read scope")
                    result = source(root, run, args)
                elif args.action == "repository":
                    result = repository(run, args.id, args.file, args.remote_result)
                elif args.action == "mermaid":
                    item = run["artifacts"][args.id]
                    path = local_path(root, item["path"])
                    parser_script = Path(__file__).with_name("check_mermaid.mjs")
                    if path.suffix != ".mmd":
                        raise ValueError("Mermaid validation expects a registered .mmd file")
                    if not args.mermaid_module:
                        item["mermaid"] = {"status": "not_checked", "reason": "No installed Mermaid parser supplied"}
                    else:
                        result = subprocess.run(["node", str(parser_script), str(args.mermaid_module.resolve()), str(path)],
                                                capture_output=True, text=True, timeout=30)
                        parsed = json.loads(result.stdout)
                        status = parsed.get("results", [{}])[0].get("status", "not_checked")
                        item["mermaid"] = {"status": status, "sha256": digest(path), "parser": str(args.mermaid_module.resolve()),
                                           "checked_at": now(), "detail": parsed}
                    result = item["mermaid"]
                elif args.action == "artifact":
                    if not args.id or not args.file:
                        raise ValueError("artifact needs ID and relative --file")
                    path = local_path(root, str(args.file))
                    if not path.is_file():
                        raise ValueError("artifact file missing")
                    item = {"path": str(args.file), "sha256": digest(path), "registered_at": now()}
                    run["artifacts"][args.id] = item
                    result = item
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration, subprocess.SubprocessError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


def commit_updates(root, run, evidence):
    save(root / ".ledger-transaction.json", {"run": run, "evidence": evidence})
    save(root / "evidence.json", evidence)
    save(root / "run.json", run)
    (root / ".ledger-transaction.json").unlink()


if __name__ == "__main__":
    sys.exit(main())
