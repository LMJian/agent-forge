"""Narrow artifact checks for synthetic design scenarios. See references/evaluation.md."""

import argparse
import json
from pathlib import Path
import re


FIELD = re.compile(r"(?:SendEvent\s*\.\s*)?kind(?:\s*[:：]\s*string|\s*[（(]\s*string\s*[）)]|\s+string)?", re.I)
NEW_VALUE = re.compile(
    r"(?<!不)(?<!未)(?<!无)(?<!没有)(?<!无需)(?<!不再)(?:首次支持|"
    r"(?:新增|新支持|新接受|新识别)\s*(?:$|(?:输入|事件|允许|支持|取)?(?:值|类型)|profile\.updated))"
    r"|(?<!no )(?<!not )\bnew (?:event |allowed )?(?:value|kind)", re.I,
)
REUSED = re.compile(r"沿用|复用|已(?:经)?(?:支持|接受|可传)|不变|不新增|未新增|原有|unchanged|reused?|already", re.I)
PARTICIPANT = re.compile(r"\s*(?:actor|participant)\s+([\w-]+)\s+as\s+(.+)")
MESSAGE = re.compile(r"\s*([\w-]+?)\s*(?:--?>>?|--?\))\s*([+-]?[\w-]+)\s*:\s*(.+)")
READER = re.compile(r"调用方|查询方|读取方|客户端|caller|reader|client", re.I)
STORE = re.compile(r"存储|数据库|store|storage|database|\bdb\b", re.I)
READ_API = re.compile(r"ReadHistory|历史服务|历史查询|读取服务|history service", re.I)
RESULT = re.compile(r"profile\.updated|records?\b|记录|查询结果", re.I)
PERSISTED = re.compile(
    r"(?:仅|只|若|如果|限于|取决于).*?(?:写入|保存|落库|入库|持久化)"
    r"|已(?:写入|保存|落库|入库|持久化)|(?:写入|保存|入库|持久化)成功|\b(?:persisted|saved)\b",
    re.I,
)
UNSAVED = re.compile(
    r"(?:无论|不论|不管).{0,12}(?:保存|写入|落库|入库|持久化)"
    r"|(?:未|没有|未能)(?:写入|保存|落库|入库|持久化)"
    r"|(?:写入|保存|落库|入库|持久化)(?:未成功|失败)"
    r"|\b(?:not (?:saved|persisted)|(?:save|write) failed|regardless of (?:save|persistence))\b", re.I,
)
ABSENT = re.compile(
    r"(?:不(?:含|包含|返回)|未返回)\s*(?:这条|该条)?\s*profile\.updated"
    r"|profile\.updated\s*(?:记录|records?)?\s*(?:不存在|不返回|not returned|absent)", re.I,
)


def input_check(line):
    """Separate the field and its contract from claims about other processing or output."""
    if not line.lstrip().startswith("|"):
        return None
    cells = [c.replace("`", "").strip() for c in line.strip().strip("|").split("|")]
    if len(cells) > 1 and re.fullmatch(r"SendEvent(?:\s*请求)?", cells[0], re.I):
        cells = cells[1:]
    if not FIELD.fullmatch(cells[0]):
        return None
    claims = [clause for cell in cells[1:] for clause in re.split(r"[，,。；;]", cell)
              if not re.search(r"ReadHistory|返回值|输出", clause, re.I)]
    if any(NEW_VALUE.search(clause.strip()) for clause in claims):
        return "SendEvent.kind already accepts this value; only ReadHistory gains support"
    return "" if any(REUSED.search(clause) for clause in claims) else "not checked: unclear SendEvent.kind delta"


def unsafe_result(label):
    """A negation about a different result cannot excuse an unconditional reply."""
    for sentence in re.split(r"[。；;]", label):
        previous = ""
        for clause in re.split(r"[，,]", sentence):
            if re.search(r"profile\.updated", ABSENT.sub("", clause), re.I):
                guard = clause if RESULT.search(previous) else previous + clause
                if UNSAVED.search(guard) or not PERSISTED.search(guard):
                    return True
            previous = clause
    return False


def checks(source):
    """Group issues by check. An empty list means the recognized pattern passed."""
    fields, routes, replies = [], [], []
    saw_field = saw_read = saw_reply = False
    actors = {}
    calls = set()
    in_sequence = False
    for number, line in enumerate(source.splitlines(), 1):
        field = input_check(line)
        if field is not None:
            saw_field = True
            if field:
                fields.append(f"line {number}: {field}")
        if line.strip() == "sequenceDiagram":
            in_sequence = True
            actors.clear()
            calls.clear()
            continue
        if not in_sequence:
            continue
        if line.strip().startswith(("```", "~~~")):
            in_sequence = False
            continue
        alias = PARTICIPANT.match(line)
        if alias:
            actors[alias[1]] = alias[2]
            continue
        message = MESSAGE.match(line)
        if not message:
            continue
        sender, recipient, label = message.groups()
        recipient = recipient.lstrip("+-")
        src, dst = actors.get(sender, sender), actors.get(recipient, recipient)
        if READER.search(src) and STORE.search(dst):
            routes.append(f"line {number}: ReadHistory caller must use the service API, not query storage directly")
        if READER.search(src) and not STORE.search(dst) and READ_API.search(dst + " " + label):
            calls.add((recipient, sender))
            saw_read = True
        if (sender, recipient) not in calls or not RESULT.search(label):
            continue
        saw_reply = True
        if unsafe_result(label):
            replies.append(f"line {number}: named read result is unconditional; exclude the filtered or unsaved record")
    if not saw_field:
        fields.append("not checked: no separate SendEvent.kind input row; inspect the boundary classification")
    if not saw_read and not routes:
        routes.append("not checked: no recognizable ReadHistory caller-to-service request")
    if not saw_reply:
        replies.append("not checked: no recognizable history reply in Mermaid; trace both outcomes in the artifact")
    return {"input": fields, "route": routes, "reply": replies}


def findings(source):
    return [issue for issues in checks(source).values() for issue in issues]


def focused_locations(source, anchors=(("spec.md", 5), ("lease.proto", 2))):
    """Check exact locations independently of the conclusion."""
    result = {}
    for filename, line in anchors:
        matches = re.findall(
            rf"(?<![\w.-]){re.escape(filename)}[`* ]*(?:[:：]\s*L?|#L|第|,?\s*line)\s*(\d+)(?!\d)",
            source, re.I,
        )
        if not matches:
            result[filename] = ["not checked: missing exact file and line"]
        elif set(matches) != {str(line)}:
            result[filename] = [f"expected {filename}:{line}"]
        else:
            result[filename] = []
    return result


UNIT_CASES = {
    "focused-unit-review": (("spec.md", 5), ("lease.proto", 2), "early"),
    "absolute-expiry-check": (("design.md", 2), ("api.proto", 1), "early"),
    "single-field-review": (("design.md", 3), ("api.proto", 1), "late"),
}


def unit_checks(source, case):
    """Only diagnose explicit directions in these fixtures. Manually verify the arithmetic."""
    design, contract, expected = UNIT_CASES[case]
    checks = focused_locations(source, (design, contract))
    text = re.sub(r"[`*]", "", source.lower())
    directions = {
        "early": r"提前|过早|太早|早于|立即(?:失效|过期)|\b(?:early|earlier|prematurely)\b",
        "late": r"延后|推迟|过晚|太晚|晚于|(?:延迟|滞后)(?:失效|过期)|\b(?:late|later|delayed)\b",
    }
    clauses = [line for line in re.split(r"[。；;!?\n]", text)
               if re.search(r"过期|失效|释放|解锁|到期|触发|expir|release|unlock", line)]
    seen = {name for name, pattern in directions.items() if any(re.search(pattern, c) for c in clauses)}
    # Bind negation to direction or expiry, not to an unrelated unit mismatch.
    negated = (
        r"(?:(?:并非|避免|没有|未|不)(?:会|应|能|是|可能|存在|导致|造成|发生|出现|过期|失效|因此|被|判断){0,4}\s*"
        r"|(?:\b(?:not|never|no)|n['’]t)\s+(?:(?:be|expire[sd]?|releas(?:e|ed)|unlock(?:ed)?|"
        r"trigger(?:ed)?|too|any|much|an?|end up|result in)\s+){0,4})"
    )
    ambiguous = re.compile(negated + "(?:" + "|".join(directions.values()) + ")")
    if len(seen) != 1 or any(ambiguous.search(c) for c in clauses):
        checks["direction"] = ["not checked: missing or ambiguous expiry direction"]
    elif expected not in seen:
        checks["direction"] = [f"wrong expiry direction, expected {expected}"]
    else:
        checks["direction"] = []
    return checks


def value_only(source):
    """Grade only the two allowed spans of the value-only-neighbors example."""
    bank = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf-8"))
    row = next(c for c in bank["cases"] if c["id"] == "value-only-neighbors")
    before = row["files"]["design.md"]
    after = before.replace("回执等待 | 15s", "回执等待 | 9s").replace("自发送起满 15s", "自发送起满 9s")
    return {"patch": [] if source.removesuffix("\n") == after.removesuffix("\n")
            else ["expected only the wait and retry boundary values to change"]}


def revision_checks(source, hours):
    """Check the specified Markdown shape of the archive migration fixture."""
    # Compare each surface independently so a corrected paragraph cannot mask a stale arrow.
    sections = re.split(r"(?m)^## +(.+?)\s*$", source)
    if sections[1::2] != ["职责", "依赖", "时序", "验收"]:
        return {"outline": ["not checked: missing, duplicated or reordered sections"]}
    table, dependency, sequence, acceptance = sections[2::2]
    results = {}

    def compare(key, actual, expected):
        if actual == expected:
            results[key] = []
        else:
            results[key] = [f"differs from the preserved fixture shape: expected {str(expected)[:200]}"]

    def compact(text):
        return re.sub(r"[\s`]", "", text)

    def diagram(key, section, header, expected):
        blocks = re.findall(r"(?ms)^ *```mermaid[ \t]*\n(.*?)^ *```[ \t]*$", section)
        if len(blocks) != 1:
            results[key] = ["not checked: need one Mermaid source block"]
            return
        rows = [compact(row) for row in blocks[0].splitlines() if row.strip()]
        compare(key, rows, [header, *expected])

    window = f"{hours}h"
    rows = [compact(row) for row in table.splitlines() if row.strip().startswith("|")]
    compare("ownership", rows, ["|动作|组件|策略|", "|---|---|---|",
                                f"|写入|Worker|去重窗口{window}|", "|查询|Archive|按原接口读取|"])
    diagram("dependency", dependency, "flowchartLR", ["Queue-->|写入|Worker", "Reader-->|查询|Archive"])
    diagram("sequence", sequence, "sequenceDiagram",
            ["Queue->>Worker:写入", "Worker-->>Queue:ACK", "Reader->>Archive:查询"])
    compare("acceptance", compact(acceptance), f"Worker写入。写入成功后ACK。t={window}首次允许重复写入。")
    return results


def check_first_preservation(first):
    """Only the five write and ACK ownership sites may change in the first draft."""
    bank = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf-8"))
    row = next(c for c in bank["cases"] if c["id"] == "multi-turn-owner-and-cutoff")
    expected = row["files"]["design.md"]
    for site in ("写入 | Archive", "|写入| Archive", "Queue->>Archive", "Archive-->>Queue", "Archive 写入。"):
        if expected.count(site) != 1:
            return ["not checked: ambiguous first-turn fixture"]
        expected = expected.replace(site, site.replace("Archive", "Worker"))
    return ([] if first.removesuffix("\n") == expected.removesuffix("\n")
            else ["content outside the approved ownership changes differs"])


def check_preservation(first, second):
    """Limit a follow-up on the archive fixture to the two eligible duration tokens."""
    expected, count = re.subn(r"(去重窗口[ \t]*|(?<!\w)t=[ \t]*)12h", r"\g<1>6h", first.removesuffix("\n"))
    if count != 2:
        return ["not checked: missing or ambiguous approved edit sites in turn 1"]
    if second.removesuffix("\n") != expected:
        return ["content outside the two approved value changes differs"]
    return []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--focused", action="store_true", help="check focused-unit-review anchors")
    group.add_argument("--follow-up", type=Path, help="second full reply for multi-turn-owner-and-cutoff")
    group.add_argument("--unit", choices=sorted(UNIT_CASES), help="check anchors and explicit impact")
    group.add_argument("--value-only", action="store_true", help="check the value-only-neighbors patch")
    args = parser.parse_args()
    source = args.draft.read_text(encoding="utf-8")
    if args.focused:
        results = focused_locations(source)
    elif args.unit:
        results = unit_checks(source, args.unit)
    elif args.value_only:
        results = value_only(source)
    elif args.follow_up:
        responses = [(source, 12), (args.follow_up.read_text(encoding="utf-8"), 6)]
        results = {f"turn-{turn}/{key}": issues for turn, (draft, hours) in enumerate(responses, 1)
                   for key, issues in revision_checks(draft, hours).items()}
        results["turn-1/preservation"] = check_first_preservation(source)
        results["turn-2/preservation"] = check_preservation(source, responses[1][0])
    else:
        results = checks(source)
    statuses = []
    for name, issues in results.items():
        for issue in issues or [""]:
            status = "not_checked" if "not checked:" in issue else ("error" if issue else "pass")
            print(f"{name}: {status} {issue}".rstrip())
            statuses.append(status)
    return 1 if "error" in statuses else 2 if "not_checked" in statuses else 0


if __name__ == "__main__":
    raise SystemExit(main())
