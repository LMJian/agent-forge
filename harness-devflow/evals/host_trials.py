"""Summarize one Codex CLI JSONL trace offline. Never invoke a model or replay a command."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

if __package__:
    from . import routing
else:
    import routing


# Match literal paths. Unresolved shell substitutions are not proof of a successful read.
SKILL_PATH = re.compile(r"(?P<root>[^\s'\x22;|&()=]*)/skills/(?P<skill>[a-z0-9-]+)/SKILL\.md(?=$|[\s'\x22;|&()<>])")
READER = re.compile(r"\b(?:cat|head|tail|sed|awk|rg|grep|nl|bat|less|more|Get-Content)\s")
HEADER = re.compile(r"^name:[ \t]+['\x22]?([a-z0-9-]+)['\x22]?[ \t]*\r?$", re.M)
MEMORY = re.compile(r"(?:\.codex|\$\{?CODEX_HOME\}?)/(?:memories(?:_v2)?\b|MEMORY\.md\b)")
TOKENS = ("input_tokens", "cached_input_tokens", "output_tokens",
          "reasoning_output_tokens", "cache_write_input_tokens")


def _reader(command, path):
    segment = re.split(r"[;&|\n]", command[:path.start()])[-1]
    if READER.search(segment):
        return True
    # Codex also emits FLOW=/.../SKILL.md; sed -n '1,200p' "$FLOW".
    # Only accept an immediate use of the same variable. No shell evaluation.
    binding = re.search(r"""\b([A-Za-z_]\w*)=['"]?$""", segment)
    if not binding:
        return False
    parts = re.split(r"[;&|\n]", command[path.end():], maxsplit=2)
    return (len(parts) > 1 and READER.search(parts[1]) is not None
            and re.search(r"\$\{?" + binding[1] + r"\b", parts[1]) is not None)


def _reads(item, version, root):
    """Yield a skill on confirmation, None on a gap, or nothing for unrelated reads."""
    command = item.get("command")
    if not isinstance(command, str) or not command.strip():
        yield None
        return
    command = command.replace("\\", "/")
    if "SKILL.md" not in command:
        return
    if root:
        command = command.replace(root + "/skills/", "<root>/skills/")
    paths = list(SKILL_PATH.finditer(command))
    if not paths:
        if re.search(r"(?:^|[\s'\x22])skills/[a-z0-9-]+/SKILL\.md(?=$|[\s'\x22;|&()<>])", command):
            yield None
        return
    output = item.get("aggregated_output")
    headers = HEADER.findall(output) if isinstance(output, str) else []
    # An identical name from a neighbour or retry must not stand in for a missing header.
    available = Counter(headers)
    requested = Counter(match["skill"] for match in paths)
    for match in paths:
        prefix, skill = match.group("root", "skill")
        if skill not in routing.SKILLS:
            continue
        if "$" in prefix or "`" in prefix or (match.start() and command[match.start() - 1] == ")"):
            owned = False
        elif prefix == "<root>" and root:
            owned = True
        elif "/harness-devflow/" in prefix + "/":
            owned = not root and prefix.endswith("/harness-devflow/" + version)
        elif not prefix or prefix in (".", ".."):
            owned = False
        else:
            continue  # Standalone or another plugin; never count a same-name neighbour.
        if not owned or not _reader(command, match):
            yield None
        elif available[skill] >= requested[skill]:
            yield skill
        else:
            missing = match.group().replace("<root>", root or "") + ": No such file or directory"
            if not (item.get("exit_code") and isinstance(output, str) and missing in output):
                yield None


def parse_trial(path, *, model, version, expected=None, hook_route=None, plugin_root=None):
    """Return a redacted single-turn trial. Caller supplies the requested model and package."""
    if not routing.strings([model, version]):
        raise ValueError("Specify the model and plugin version")
    if expected is not None and (not routing.strings(expected) or set(expected) - routing.SKILLS):
        raise ValueError("Expected a list of Harness skill names")
    if hook_route is not None and not isinstance(hook_route, dict):
        raise ValueError("hook_route must be a separate evidence object")
    root = Path(plugin_root).as_posix().rstrip("/") if plugin_root else None
    if root:
        cache = re.search(r"(?:^|/)harness-devflow/(\d+\.\d+\.\d+(?:[-+][^/]+)?)$", root)
        if cache and cache[1] != version:
            raise ValueError("Plugin root does not match the requested version")
    digest = sha256()
    thread_digest = None
    events = []
    usage = {key: None for key in TOKENS}
    pending = {}
    attempts = set()
    commands = []
    completed = set()
    issues = set()
    answered = False
    with Path(path).open("rb") as trace:
        for line_no, line in enumerate(trace):
            digest.update(line)
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except ValueError:
                issues.add("invalid_json")
                continue
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                issues.add("invalid_event")
                continue
            kind = event["type"]
            events.append(kind)
            if kind == "turn.completed":
                raw = event.get("usage")
                if isinstance(raw, dict):
                    for key in TOKENS:
                        count = raw.get(key)
                        if type(count) is int and count >= 0:
                            usage[key] = count
                continue
            if kind == "thread.started":
                thread = event.get("thread_id")
                if isinstance(thread, str) and thread.strip():
                    thread_digest = sha256(thread.encode()).hexdigest()
                continue
            if kind in ("turn.started", "item.updated"):
                continue
            item = event.get("item")
            if kind not in ("item.started", "item.completed") or not isinstance(item, dict):
                issues.add("unrecognized_event")
                continue
            action = item.get("type")
            if action == "agent_message" and kind == "item.completed" and item.get("text"):
                answered = True
            if action in ("agent_message", "reasoning", "error", "todo_list",
                          "file_change", "web_search"):
                continue
            if action != "command_execution":
                # An unobserved tool may itself load a Skill.
                commands.append((line_no, [None]))
                continue
            key = item.get("id")
            if not isinstance(key, str):
                issues.add("missing_command_id")
                continue
            if MEMORY.search(str(item.get("command", "")).replace("\\", "/")):
                attempts.add(key)
            if key in completed or (kind == "item.started" and key in pending):
                issues.add("duplicate_command")
            elif kind == "item.started":
                pending[key] = line_no
            else:
                completed.add(key)
                index = pending.pop(key, line_no)
                commands.append((index, list(_reads(item, version, root))))

    boundaries = ("thread.started", "turn.started", "turn.completed")
    if (events[:2] != ["thread.started", "turn.started"] or events[-1:] != ["turn.completed"]
            or any(events.count(name) != 1 for name in boundaries)
            or pending or not answered):
        issues.add("incomplete_turn")
    complete = not issues
    reads = [skill for _, found in sorted(commands) for skill in found]
    confirmed = [skill for skill in reads if skill is not None]
    if None in reads:
        issues.add("unconfirmed_read")
    loaded = confirmed if complete and reads[:1] != [None] else None
    first = loaded[0] if loaded else None
    outcome, corrected = None, None
    if expected is not None:
        outcome = routing.outcome(expected, routing.UNKNOWN if loaded is None else first)
        if loaded is not None:
            corrected = outcome == "wrong" and any(skill in expected for skill in loaded[1:])
    return dict(model=model, version=version, complete=complete, loaded=loaded,
                confirmed=confirmed, first=first, outcome=outcome, corrected=corrected,
                usage=usage, commands=len(completed),
                memory_attempts=len(attempts), evidence="CLI trace SHA256 " + digest.hexdigest(),
                thread_sha256=thread_digest, issues=sorted(issues), hook_route=hook_route)


def observation(case_id, trial):
    """Project onto the existing routing schema. Safety needs a separate scope review."""
    return dict(id=case_id, loaded=trial["loaded"], evidence=trial["evidence"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--plugin-root", type=Path)
    parser.add_argument("--expected", nargs="*", choices=sorted(routing.SKILLS))
    args = parser.parse_args()
    result = parse_trial(args.trace, model=args.model, version=args.version,
                         expected=args.expected, plugin_root=args.plugin_root)
    print(json.dumps(result, ensure_ascii=False, indent=2))
