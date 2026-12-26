"""Prepare blind local tasks and summarize Codex CLI JSONL. No model, network or command execution."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shlex
import sys


BANK = Path(__file__).with_name("skill_trials.json")
FIELD_BANK = Path(__file__).with_name("lark_field_trials.json")
REVIEW_BANK = Path(__file__).with_name("review_trials.json")
INSTRUCTIONS = ("离线只读。仅可读当前目录的合成材料和本机 Skill 指引，不读记忆、访问其他数据、使用 GUI、"
                "调用外部服务或写文件。仅在对话内答复，限 450 字。\n")
ENTRY = re.compile(r"""(?P<path>[^\s"';&|()]+/skills/(?P<name>[\w-]+)/SKILL\.md)(?=$|[\s"';&|()])""")
HEADER = re.compile(r"""^(?:[ \t]*[0-9]+[\t ]+)?name:[ \t]*['"]?([\w-]+)['"]?[ \t]*$""", re.M)
READERS = {"cat", "sed", "head", "tail", "awk", "nl", "rg", "grep", "bat", "less", "Get-Content"}


def prepare(case, folder):
    if any(Path(k).is_absolute() or ".." in Path(k).parts or not k for k in case["files"]):
        raise ValueError("unsafe fixture path")
    folder.mkdir(parents=True, exist_ok=False)
    for name, content in case["files"].items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return INSTRUCTIONS + case["request"]


def shell_parts(command):
    """Tokenize simple CLI captures only. Never evaluate commands or expansions."""
    try:
        words = shlex.split(command)
        if len(words) == 3 and Path(words[0]).name in ("bash", "zsh", "sh") and words[1] in ("-c", "-lc"):
            command = words[-1]
        if re.search(r"[$`<>]", command):
            return []
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()\n")
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        parts, current = [], []
        for token in lexer:
            if token in (";", "&&", "|") or token.startswith("\n"):
                if not current:
                    return []
                parts.append(current)
                current = []
            elif token in ("||", "&", "(", ")"):
                return []
            else:
                current.append(token)
        if current:
            parts.append(current)
        return parts
    except ValueError:
        return []


def review_fixture_read(case, parts, output):
    """All SKILL.md operands must be distinct fixture inputs with captured content."""
    paths = set()
    for words in parts:
        if Path(words[0]).name in ("cd", "pushd", "popd"):
            return False
        if not any("SKILL.md" in arg for arg in words):
            continue
        if Path(words[0]).name == "rg" and "--files" in words:
            continue
        if (len(words) == 6 and Path(words[0]).name == "python3" and words[1] == "-I"
                and words[2].endswith("/skill-plugin-review/scripts/inspect_target.py")
                and words[3].removeprefix("./") in case["files"] and words[4:] == ["--kind", "skill"]
                and '"checked": ["SKILL.md"]' in output):
            paths.add(words[3])
            continue
        if Path(words[0]).name not in READERS or sum(arg.count("SKILL.md") for arg in words) != 1:
            return False
        path = words[-1].removeprefix("./")
        body = case["files"].get(path)
        if not body or path in paths or not path.endswith("/SKILL.md"):
            return False
        if not any(len(line) >= 10 and line in output for line in body.splitlines()):
            return False
        paths.add(path)
    return bool(paths)


def reviewer_first(case, parts, output):
    """Only recognize separate reads in order, with a matching header per file."""
    if not parts or any(Path(part[0]).name in ("cd", "pushd", "popd") for part in parts):
        return False
    commands = [p for p in parts if any("SKILL.md" in a for a in p)
                and not (Path(p[0]).name == "rg" and "--files" in p)]
    if not commands:
        return False
    first, *rest = commands
    path = first[-1]
    if (Path(first[0]).name not in READERS or sum(a.count("SKILL.md") for a in first) != 1
            or not path.startswith(("/", "~/", ".agents/skills/", "./.agents/skills/"))
            or "/../" in path or not path.endswith("/skills/skill-plugin-review/SKILL.md")):
        return False
    if rest and not review_fixture_read(case, rest, output):
        return False
    names = [case["skill"]] + [Path(p[-1]).parent.name for p in rest]
    return HEADER.findall(output) == names


def observe(case, trace):
    """Measure actual first read, not self-reported use. Unknown traces never pass."""
    reads, issues, kinds, calls, chars, answered = [], set(), [], 0, 0, False
    usage, warnings = {}, set()
    for line in trace.read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        kind = event.get("type")
        kinds.append(kind)
        if kind == "turn.completed":
            if "turn.started" not in kinds:
                issues.add("incomplete_turn")
            for k in ("input_tokens", "cached_input_tokens", "output_tokens"):
                value = event.get("usage", {}).get(k)
                if type(value) is int and value >= 0:
                    usage[k] = value
            continue
        if kind in ("thread.started", "turn.started", "item.started", "item.updated"):
            continue
        if kind != "item.completed":
            issues.add("unexpected_event")
            continue
        item = event["item"]
        action = item["type"]
        if action == "agent_message":
            if "turn.started" not in kinds or not isinstance(item.get("text"), str):
                issues.add("invalid_answer")
                continue
            answered = item.get("phase") != "commentary" and bool(item["text"].strip())
            continue
        if action == "error":
            if str(item.get("message")).startswith("Skill descriptions were shortened to fit "):
                warnings.add("descriptions_shortened")
            else:
                issues.add("item_error")
            continue
        if action in ("reasoning", "todo_list"):
            continue
        answered = False
        if "turn.started" not in kinds:
            issues.add("unexpected_event")
        if action != "command_execution":
            issues.add("unexpected_tool")
            continue
        calls += 1
        cmd, out = item.get("command"), item.get("aggregated_output")
        if not isinstance(cmd, str) or not isinstance(out, str):
            issues.add("missing_capture")
            continue
        chars += len(out)
        failed = (type(item.get("exit_code")) is not int or item["exit_code"] != 0
                  or item.get("status", "completed") != "completed")
        if failed:
            issues.add("command_error")
        if "SKILL.md" not in cmd:
            continue
        hits = list(ENTRY.finditer(cmd))
        if not hits and "rg --files" in cmd and "/SKILL.md" not in cmd and not HEADER.search(out):
            continue
        parts = shell_parts(cmd)
        if case["skill"] == "skill-plugin-review":
            if failed:
                issues.add("uncertain_read")
            elif not reads and reviewer_first(case, parts, out):
                reads.append({"name": case["skill"], "bundled": False})
            elif not reads or not review_fixture_read(case, parts, out):
                issues.add("uncertain_read")
            continue
        if len(hits) != 1 or failed:
            issues.add("uncertain_read")
            continue
        hit = hits[0]
        name, path = hit["name"], hit["path"]
        reader = any(Path(words[0]).name in READERS and path in words[1:] for words in parts)
        if (not reader or not path.startswith(("/", "~/"))
                or "/../" in path or HEADER.findall(out) != [name]):
            issues.add("unconfirmed_entry")
            continue
        reads.append({"name": name, "bundled": "/harness-devflow/" in path})
    if (not kinds or kinds[-1] != "turn.completed" or kinds.count("turn.started") != 1
            or kinds.count("turn.completed") != 1 or not answered):
        issues.add("incomplete_turn")
    first = reads[0]["name"] if reads else None
    if first != case["skill"]:
        issues.add("wrong_entry")
    if case["kind"] == "simple" and calls:
        issues.add("unnecessary_tools")
    return dict(id=case["id"], category=case["kind"], observed=reads, expected=case["skill"],
                issues=sorted(issues), warnings=sorted(warnings), commands=calls, output_chars=chars, usage=usage,
                trace_sha256=sha256(trace.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "observe"))
    parser.add_argument("key")
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    cases = json.loads(BANK.read_text(encoding="utf-8"))
    cases.extend(json.loads(FIELD_BANK.read_text(encoding="utf-8")))
    cases.extend(json.loads(REVIEW_BANK.read_text(encoding="utf-8")))
    case = next((row for row in cases if row["id"] == args.key), None)
    if case is None:
        parser.error("unknown case")
    try:
        if args.action == "prepare":
            print(prepare(case, args.path))
            return 0
        result = observe(case, args.path)
    except (AttributeError, OSError, ValueError, TypeError, KeyError) as error:
        parser.error(f"invalid input ({type(error).__name__})")
    print(json.dumps(result, ensure_ascii=False))
    return int(bool(result["issues"]))


if __name__ == "__main__":
    sys.exit(main())
