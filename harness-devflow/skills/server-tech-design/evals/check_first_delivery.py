"""Narrow artifact checks for the synthetic first-delivery-contract-deltas case."""

import argparse
from pathlib import Path
import re


FIELD_ROW = re.compile(r"^\s*\|\s*`?(?:SendEvent\.)?kind`?\s*\|", re.I)
NEW_VALUE = re.compile(
    r"(?<!不)(?<!未)(?<!无)(?<!没有)(?<!无需)(?<!不再)(?:新增|新支持|新接受|新识别)[^|。]{0,16}(?:值|类型)"
    r"|(?<!no )(?<!not )\bnew (?:event |allowed )?(?:value|kind)",
    re.I,
)
SEQUENCE = re.compile(r"^\s*sequenceDiagram\s*$", re.M)
PARTICIPANT = re.compile(r"^\s*(?:actor|participant)\s+([\w-]+)\s+as\s+(.+)")
MESSAGE = re.compile(r"^\s*([\w-]+)\s*(?:--?>>?|--?\))\s*([\w-]+)\s*:\s*(.+)$")
RETURN = re.compile(r"返回|回包|records\[\]|return", re.I)
PERSISTED = re.compile(
    r"(?:仅|只|若|如果|限于|取决于).*?(?:写入|保存|落库|入库|持久化)"
    r"|已(?:写入|保存|落库|入库|持久化)|(?:写入|保存|入库)成功|\b(?:persisted|saved)\b",
    re.I,
)
UNSAVED = re.compile(
    r"(?:无论|不论|不管).{0,12}(?:保存|写入|落库|入库|持久化)"
    r"|(?:未|没有|未能)(?:写入|保存|落库|入库|持久化)"
    r"|(?:写入|保存|落库|入库|持久化)(?:未成功|失败)"
    r"|\b(?:not (?:saved|persisted)|(?:save|write) failed|regardless of (?:save|persistence))\b", re.I,
)
ABSENT = re.compile(r"不(?:含|包含|返回)|未返回|不存在|空结果|not returned|absent", re.I)


def findings(source):
    issues = []
    lines = source.splitlines()
    input_rows = [(number, line) for number, line in enumerate(lines, 1) if FIELD_ROW.match(line)]
    if not input_rows:
        issues.append("not checked: no separate SendEvent.kind input row; inspect the boundary classification")
    for number, line in input_rows:
        if NEW_VALUE.search(line):
            issues.append(f"line {number}: SendEvent.kind already accepts this value; only ReadHistory gains support")

    saw_sequence = False
    saw_read_result = False
    in_sequence = False
    actors = {}
    for number, line in enumerate(lines, 1):
        if SEQUENCE.match(line):
            in_sequence = True
            saw_sequence = True
            actors.clear()
            continue
        if not in_sequence:
            continue
        if line.strip().startswith("```"):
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
        recipient_is_reader = re.search(r"ReadHistory.*(?:调用方|caller)", actors.get(recipient, ""), re.I)
        if re.search(r"调用方|caller", actors.get(sender, ""), re.I) and re.search(
            r"存储|数据库|store", actors.get(recipient, ""), re.I
        ):
            issues.append(f"line {number}: ReadHistory caller must use the service API, not query storage directly")
        if not (RETURN.search(label) or recipient_is_reader) or not re.search(
            r"profile\.updated|records?\b|记录|查询结果", label, re.I
        ):
            continue
        saw_read_result = True
        if "profile.updated" in label and not ABSENT.search(label) and (
                UNSAVED.search(label) or not PERSISTED.search(label)):
            issues.append(f"line {number}: named read result is unconditional; exclude the filtered or unsaved record")
    if not saw_sequence or not saw_read_result:
        issues.append("not checked: no recognizable history reply in Mermaid; trace both outcomes in the artifact")
    return issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path)
    args = parser.parse_args()
    issues = findings(args.draft.read_text(encoding="utf-8"))
    for issue in issues:
        print(issue)
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
