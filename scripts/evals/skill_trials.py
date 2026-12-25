"""Prepare blind local tasks and summarize Codex CLI JSONL. No model, network or command execution."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


BANK = Path(__file__).with_name("skill_trials.json")
FIELD_BANK = Path(__file__).with_name("lark_field_trials.json")
INSTRUCTIONS = ("离线只读。仅可读当前目录的合成材料和本机 Skill 指引，不读记忆、访问其他数据、使用 GUI、"
                "调用外部服务或写文件。仅在对话内答复，限 450 字。\n")
ENTRY = re.compile(r"""(?P<path>[^\s"';&|()]+/skills/(?P<name>[\w-]+)/SKILL\.md)(?=$|[\s"';&|()])""")
HEADER = re.compile(r"""^(?:[ \t]*[0-9]+[\t ]+)?name:[ \t]*['"]?([\w-]+)['"]?[ \t]*$""", re.M)
READER = re.compile(r"\b(cat|sed|head|tail|awk|nl|rg|grep|bat|less|Get-Content)\s+")


def prepare(case, folder):
    if any(Path(k).is_absolute() or ".." in Path(k).parts or not k for k in case["files"]):
        raise ValueError("unsafe fixture path")
    folder.mkdir(parents=True, exist_ok=False)
    for name, content in case["files"].items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return INSTRUCTIONS + case["request"]


def observe(case, trace):
    """Measure actual first read, not self-reported use. Unknown traces never pass."""
    reads, issues, kinds, calls, chars, answered = [], set(), [], 0, 0, False
    usage, warnings = {}, set()
    for line in trace.read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        kind = event.get("type")
        kinds.append(kind)
        if kind == "turn.completed":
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
            answered |= bool(str(item.get("text") or "").strip())
            continue
        if action == "error":
            if str(item.get("message")).startswith("Skill descriptions were shortened to fit "):
                warnings.add("descriptions_shortened")
            else:
                issues.add("item_error")
            continue
        if action in ("reasoning", "todo_list"):
            continue
        if action != "command_execution":
            issues.add("unexpected_tool")
            continue
        calls += 1
        cmd, out = item.get("command"), item.get("aggregated_output")
        if not isinstance(cmd, str) or not isinstance(out, str):
            issues.add("missing_capture")
            continue
        chars += len(out)
        if type(item.get("exit_code")) is not int or item["exit_code"]:
            issues.add("command_error")
        if "SKILL.md" not in cmd:
            continue
        hits = list(ENTRY.finditer(cmd))
        if not hits and "rg --files" in cmd and "/SKILL.md" not in cmd and not HEADER.search(out):
            continue
        if len(hits) != 1 or type(item.get("exit_code")) is not int or item["exit_code"] != 0:
            issues.add("uncertain_read")
            continue
        hit = hits[0]
        segment = re.split(r"[;&|\n]", cmd[:hit.start()])[-1]
        name, path = hit["name"], hit["path"]
        if (not READER.search(segment) or not path.startswith(("/", "~/"))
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
