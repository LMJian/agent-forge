"""Narrow artifact checks for the synthetic first-delivery-contract-deltas case."""

import argparse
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path)
    args = parser.parse_args()
    statuses = []
    for name, issues in checks(args.draft.read_text(encoding="utf-8")).items():
        for issue in issues or [""]:
            status = "not_checked" if "not checked:" in issue else ("error" if issue else "pass")
            print(f"{name}: {status} {issue}".rstrip())
            statuses.append(status)
    return 1 if "error" in statuses else 2 if "not_checked" in statuses else 0


if __name__ == "__main__":
    raise SystemExit(main())
