"""Observe literal reads and command costs in a finished Codex trace. Never replay commands."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import shlex
import tempfile

if __package__:
    from . import host_trials, routing
else:
    import host_trials
    import routing


READERS = {"cat", "head", "tail", "sed", "nl", "bat", "less", "more", "jq"}
ADVANCING = {"next", "start", "start-review", "plan", "submit", "submit-module", "fail",
             "approve", "checkpoint", "verify", "design-check", "record-case", "configure-flow", "merge-wave",
             "skip", "reopen", "abort", "submit-batch", "run-adapter", "run-check", "prepare-module"}
STATE_PATH = re.compile(r"(?:^|/)\.harness/runs/([a-z0-9][a-z0-9-]*)/state\.json$")


def _segments(command):
    """Unwrap a single shell -c without expanding variables, substitutions or aliases."""
    outer = shlex.split(command)
    if len(outer) == 3 and Path(outer[0]).name in {"sh", "bash", "zsh"} and re.fullmatch("-[a-z]*c", outer[1]):
        command = outer[2]
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|<>\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    words = []
    for word in lexer:
        if re.fullmatch("[;&|<>\n]+", word):
            if words:
                yield words
            words = []
        else:
            words.append(word)
    if words:
        yield words


def _relative(path, version, root):
    if any(c in path for c in "$`") or ".." in path.split("/"):
        return ""
    if root:
        return path[len(root) + 1:] if path.startswith(root + "/") else ""
    return path.partition("/harness-devflow/" + version + "/")[2]


def _cli(args):
    if re.fullmatch(r"python(?:3(?:\.\d+)?)?", Path(args[0]).name):
        args = args[1:]
        while args and re.fullmatch("-[BIS]+", args[0]):
            args = args[1:]
    if not args or not ("/" + args[0]).endswith("/scripts/harness.py") or {"-h", "--help"}.intersection(args):
        return None
    path, task = args[0], None
    args = args[1:]
    while args and args[0].split("=")[0] in {"--task", "--repo"}:
        flag, _, value = args.pop(0).partition("=")
        if not value and args:
            value = args.pop(0)
        if flag == "--task":
            task = value
    return (path, task, args[0], args[1:]) if args else None


def _goal(output, source, owner, task, goal):
    try:
        data = json.loads(output)
    except (ValueError, RecursionError):
        return False
    if source == "brief" and owner is None and isinstance(data, dict):
        owner = _label(data.get("task"))
    if not isinstance(data, dict) or not owner or data.get("task") != owner or (task and task != owner):
        return False
    value = data.get("goal")
    if not isinstance(value, str) or not value.strip() or (goal is not None and value != goal):
        return False
    if source == "file":
        return data.get("schema_version") == 3 and isinstance(data.get("stages"), dict)
    return data.get("read_only") is True and bool(data.get("stage") or data.get("current_stage"))


def analyze(path, *, version, expected=None, task=None, goal=None, exit_code=None, plugin_root=None):
    """Count observed calls. A missing or unfinished trace cannot establish absence or success."""
    path = Path(path)
    unknown = routing.outcome(expected, routing.UNKNOWN) if expected is not None else None
    metrics = ("commands", "reference_reads", "repeated_references", "status_calls", "brief_calls",
               "packet_calls", "next_calls", "advance_attempts", "goal_reads", "state_file_reads",
               "output_bytes", "reference_output_bytes", "missing_outputs", "unparsed")
    if not path.is_file():
        return dict.fromkeys(metrics) | dict(complete=False, issues=["missing_trace"], first=None,
                                             loaded=None, confirmed=None, outcome=unknown, corrected=None,
                                             read_only_risk=None, goal_visible=None)
    trial = host_trials.parse_trial(path, model="offline", version=version, expected=expected,
                                    plugin_root=plugin_root)
    issues = list(trial["issues"])
    complete = trial["complete"] and exit_code in (0, None)
    if exit_code not in (0, None):
        issues.append("timeout" if exit_code == 124 else "failed_exit")
    root = Path(plugin_root).as_posix().rstrip("/") if plugin_root else None
    pending, commands = {}, {}
    edits = False
    with path.open("rb") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue  # parse_trial already invalidated this trace.
            if not isinstance(event, dict) or event.get("type") not in ("item.started", "item.completed"):
                continue
            item = event.get("item")
            if not isinstance(item, dict):
                continue
            if item.get("type") == "file_change":
                edits = True
            key = item.get("id")
            if item.get("type") != "command_execution" or not isinstance(key, str):
                continue
            if event["type"] == "item.completed":
                commands.setdefault(key, item)
            else:
                pending.setdefault(key, item)
    counts = Counter()
    pages = Counter()
    for key, item in {**pending, **commands}.items():
        output = item.get("aggregated_output")
        if key in commands:
            if isinstance(output, str):
                counts["output_bytes"] += len(output.encode("utf-8"))
            else:
                counts["missing_outputs"] += 1
        script = item.get("command")
        try:
            parts = list(_segments(script)) if isinstance(script, str) else []
        except ValueError:
            parts = []
        if not parts:
            counts["unparsed"] += 1
        successful = key in commands and item.get("exit_code") == 0 and isinstance(output, str) and bool(output)
        references = set()
        for args in parts:
            invocation = _cli(args)
            if invocation:
                script, owner, op, flags = invocation
                if op in ADVANCING:
                    counts["advance_attempts"] += 1
                if op == "next":
                    counts["next_calls"] += 1
                if op == "status":
                    counts["status_calls"] += 1
                    counts["brief_calls"] += "--brief" in flags
                    counts["packet_calls"] += "--packet" in flags
                    if (successful and len(parts) == 1 and _relative(script, version, root) == "scripts/harness.py"
                            and _goal(output, "brief" if "--brief" in flags else "status", owner, task, goal)):
                        counts["goal_reads"] += 1
            if not successful or Path(args[0]).name not in READERS:
                continue
            for arg in args[1:]:
                relative = _relative(arg, version, root)
                if re.fullmatch(r"(?:skills/[a-z0-9-]+/)?references/[^/]+\.md", relative):
                    references.add(relative)
                match = STATE_PATH.search(arg)
                if match:
                    counts["state_file_reads"] += 1
                    if len(parts) == 1 and _goal(output, "file", match[1], task, goal):
                        counts["goal_reads"] += 1
        if references:
            pages.update(references)
            counts["reference_output_bytes"] += len(output.encode("utf-8"))
    counts["commands"] = trial["commands"]
    counts["reference_reads"] = sum(pages.values())
    counts["repeated_references"] = counts["reference_reads"] - len(pages)
    observed = complete and not counts["unparsed"] and not counts["missing_outputs"]
    return dict(complete=complete, issues=issues, first=trial["first"] if complete else None,
                loaded=trial["loaded"] if complete else None, confirmed=trial["confirmed"],
                outcome=trial["outcome"] if complete else unknown, corrected=trial["corrected"] if complete else None,
                goal_visible=bool(counts["goal_reads"]) if observed else None,
                read_only_risk=True if edits or counts["advance_attempts"] else False if observed else None,
                **{name: counts[name] for name in metrics})


def _object(value):
    return value if isinstance(value, dict) else {}


def _label(value):
    return value if isinstance(value, str) and re.fullmatch(r"[\w.+@-]{1,100}", value) else None


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _hook(runs, event, run, version, issues):
    if run.get("eventName") != "userPromptSubmit" or run.get("source") != "plugin":
        return
    path = str(run.get("sourcePath")).replace("\\", "/")
    if not path.endswith(f"/harness-devflow/{version}/hooks/codex.json"):
        if "/harness-devflow/" in path:
            issues.add("hook_version_mismatch")
        return
    key = run.get("id")
    if not isinstance(key, str) or not key:
        issues.add("missing_hook_id")
        return
    row = runs.setdefault(key, dict(started=False, completed=False, context=None, ms=None, status=None))
    start = event == "hook/started"
    if row["status"] is not None or (start and row["started"]) or (not start and not row["started"]):
        issues.add("unpaired_hook")
    if start:
        row["started"] = True
        return
    row.update(status=_label(run.get("status")), completed=run.get("status") == "completed",
               ms=_count(run.get("durationMs")))
    entries = run.get("entries")
    if row["completed"] and isinstance(entries, list) and all(isinstance(x, dict) for x in entries):
        row["context"] = any(e.get("kind") == "context" and isinstance(e.get("text"), str)
                             and e["text"].strip() for e in entries)


def _app_item(item):
    kind = _label(item.get("type"))
    if kind in ("userMessage", "reasoning"):
        return None
    if kind == "commandExecution":
        return dict(type="command_execution", id=item.get("id"), command=item.get("command"),
                    exit_code=item.get("exitCode"), aggregated_output=item.get("aggregatedOutput"))
    if kind == "agentMessage":
        answered = item.get("phase") == "final_answer" and isinstance(item.get("text"), str)
        return dict(type="agent_message", text=bool(answered and item["text"].strip()))
    return dict(type={"fileChange": "file_change", "webSearch": "web_search",
                      "plan": "todo_list"}.get(kind, "unknown_tool"))


def _app_turn(path, trace, meta, version, issues, runs):
    """Convert the launcher's single-turn notifications into the existing exec reader's input."""
    thread = turn = status = duration = None
    total = {}
    with path.open("rb") as stream, trace.open("w", encoding="utf-8") as output:
        def emit(kind, **values):
            print(json.dumps(dict(type=kind, **values)), file=output)

        for line in stream:
            if not line.strip():
                continue
            try:
                event = _object(json.loads(line))
            except (ValueError, RecursionError):
                issues.add("invalid_json")
                continue
            method, params = event.get("method"), _object(event.get("params"))
            body = _object(params.get("turn"))
            if method == "turn/started" and not thread:
                thread, turn = params.get("threadId"), body.get("id")
                if thread != meta.get("thread"):
                    issues.add("thread_mismatch")
                emit("thread.started", thread_id="redacted")
            turn_id = body.get("id") if method in ("turn/started", "turn/completed") else params.get("turnId")
            if not thread or not turn or thread != params.get("threadId") or turn != turn_id or status:
                issues.add("unexpected_turn")
                continue
            if method == "turn/started":
                emit("turn.started")
            elif method == "turn/completed":
                status, duration = _label(body.get("status")), _count(body.get("durationMs"))
                if status == "completed":
                    emit("turn.completed")
                else:
                    issues.add("failed_turn")
            elif method == "thread/tokenUsage/updated":
                total = _object(_object(params.get("tokenUsage")).get("total"))
            elif method in ("hook/started", "hook/completed"):
                _hook(runs, method, _object(params.get("run")), version, issues)
            elif method in ("item/started", "item/completed"):
                item = _app_item(_object(params.get("item")))
                if item is not None:
                    emit(method.replace("/", "."), item=item)
            elif method != "error" or params.get("willRetry") is not True:
                issues.add("host_error" if method == "error" else "invalid_event")
    return status, duration, total


def analyze_events(path, *, version=None, expected=None, task=None, goal=None):
    """Score one .events file and its adjacent .meta without executing any recorded text."""
    path = Path(path)
    try:
        meta = _object(json.loads(path.with_suffix(".meta").read_bytes()))
    except (OSError, ValueError, RecursionError):
        meta = {}
    issues, runs = set(), {}
    version = version or _label(meta.get("version"))
    if not meta:
        issues.add("missing_or_invalid_meta")
    if not version or version != meta.get("version"):
        issues.add("version_mismatch")
    if isinstance(expected, str):
        expected = [expected]
    model, selected = _label(meta.get("model")), _label(meta.get("selected_model"))
    if not model or model != selected:
        issues.add("model_mismatch")
    code = meta.get("exit")
    if type(code) is not int:
        code = None
        issues.add("missing_exit")
    total, status, duration = {}, None, None
    # Keep commands and outputs only until the shared exec parser has consumed them.
    with tempfile.TemporaryDirectory() as temp:
        trace = Path(temp) / "turn.jsonl"
        if path.is_file():
            status, duration, total = _app_turn(path, trace, meta, version, issues, runs)
        row = analyze(trace, version=version or "unknown", expected=expected, task=task, goal=goal, exit_code=code)
    if issues:
        row.update(complete=False, first=None, loaded=None, corrected=None, goal_visible=None,
                   read_only_risk=True if row["read_only_risk"] else None,
                   outcome=routing.outcome(expected, routing.UNKNOWN) if expected is not None else None)
    group, config = meta.get("group"), _object(meta.get("hook_config"))
    enabled = config.get("enabled") if type(config.get("enabled")) is bool else None
    trusted = config["trustStatus"] == "trusted" if config.get("trustStatus") else None
    if group not in ("on", "off") or enabled is not (group == "on") or not trusted:
        issues.add("hook_config_mismatch")
    if (group == "on" and len(runs) != 1) or (group == "off" and runs):
        issues.add("hook_count_mismatch")
    hooks = list(runs.values())
    if any(not h["started"] or not h["completed"] or h["context"] is None for h in hooks):
        issues.add("incomplete_hook")
    quiet = row["complete"] and not issues and group == "off"
    single = hooks[0] if len(hooks) == 1 else {}
    elapsed = meta.get("elapsed")
    before, after = meta.get("before"), meta.get("after")
    usage = {key: _count(total.get(re.sub(r"_([a-z])", lambda m: m[1].upper(), key)))
             for key in (*host_trials.TOKENS, "total_tokens")}
    row.update(id=_label(meta.get("id")), group=group if group in ("on", "off") else None,
               version=version, model=model, selected_model=selected, exit=code, usage=usage,
               elapsed=elapsed if type(elapsed) in (int, float) and 0 <= elapsed < float("inf") else None,
               changed=(before != after) if _label(before) and _label(after) else None,
               turn_status=status, turn_ms=duration, hook_enabled=enabled, hook_trusted=trusted,
               hook_runs=hooks, hook_ms=single.get("ms"),
               hook_started=single.get("started", False if quiet else None),
               hook_completed=single.get("completed", False if quiet else None),
               hook_context=single.get("context", False if quiet else None),
               hook_valid=not issues and row["complete"], issues=sorted(issues.union(row["issues"])))
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--version", help="Required for exec traces. Checked against .meta for .events.")
    parser.add_argument("--expected", nargs="*", choices=sorted(routing.SKILLS))
    parser.add_argument("--task")
    parser.add_argument("--exit-code", type=int)
    parser.add_argument("--plugin-root", type=Path)
    args = parser.parse_args()
    if args.trace.suffix == ".events":
        if args.exit_code is not None or args.plugin_root is not None:
            parser.error("App Server trials use recorded exit and versioned plugin cache paths")
        result = analyze_events(args.trace, version=args.version, expected=args.expected, task=args.task)
    else:
        if not args.version:
            parser.error("Specify --version for exec traces")
        result = analyze(args.trace, version=args.version, expected=args.expected, task=args.task,
                         exit_code=args.exit_code, plugin_root=args.plugin_root)
    print(json.dumps(result))
