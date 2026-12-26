"""Preview literal identifier or quantity changes at explicit locations. Never writes a file."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys


TOKEN = re.compile(r"[A-Za-z0-9_]+(?:[.-][A-Za-z0-9_]+)*")
QUANTITY = re.compile(r"(?:0|[1-9][0-9]*)(\.[0-9]+)?([A-Za-z]*)")
SITE = re.compile(r"([1-9][0-9]*)(?::([1-9][0-9]*))?")


def positions(lines, only=None):
    """Use the patcher's exact token boundaries and per-token ordinals."""
    result = {}
    for number, line in enumerate(lines, 1):
        counts = Counter(m[0] for m in TOKEN.finditer(line) if only is None or m[0] == only)
        for word, count in counts.items():
            sites = result.setdefault(word, [])
            # A 25th site marks an incomplete list. Never imply a prefix is exhaustive.
            for occurrence in range(1, min(count, 25 - len(sites)) + 1):
                sites.append(str(number) if count == 1 else f"{number}:{occurrence}")
    return result


def site_list(sites):
    return ",".join(sites[:24]) + (" …（仅前 24 处）" if len(sites) > 24 else "")


EDIT_FORMAT = "--role 行组 旧词 新词 | --value 行组 旧值 新值 | --keep 行组 原词"


def show_index(lines):
    repeated = [(w, sites) for w, sites in positions(lines).items()
                if len(sites) > 1 and len(w) <= 48]
    print(f"[{EDIT_FORMAT}。同一原词的每个位置都要分组。冒号只标本行同词次序，"
          "行组与旧值用空格分隔。以下最多 12 组]")
    for word, sites in repeated[:12]:
        print(word, site_list(sites))


def patch(source, edits, *, values=(), roles=(), keeps=()):
    """Select on original lines, then substitute right to left. All indices start at 1."""
    lines = source.splitlines(keepends=True)
    changes = {}
    tracked = {old for _, old, _ in values}
    targets = {}
    for _, old, new in roles:
        if (not old[:1].isalpha() or not new[:1].isalpha() or
                targets.setdefault(old, new) != new):
            raise ValueError("--role needs a single target per original component")
    tracked.update(targets)
    if any(old in tracked for _, old, _ in edits):
        raise ValueError("use --role, --value or --keep for all tracked occurrences")
    if any(old not in tracked for _, old in keeps):
        raise ValueError("--keep must refer to an original --value or --role token")
    kept = [(sites, old, None) for sites, old in keeps]
    for sites, old, new in [*edits, *roles, *values, *kept]:
        if new is None:
            new = old
        elif not TOKEN.fullmatch(old) or not TOKEN.fullmatch(new) or old == new:
            raise ValueError("use distinct identifiers or quantities without spaces")
        for site in sites.split(","):
            match = SITE.fullmatch(site)
            if not match or int(match[1]) > len(lines):
                raise ValueError("expected an existing line or line:occurrence")
            index = int(match[1]) - 1
            spans = [m.span() for m in TOKEN.finditer(lines[index]) if m[0] == old]
            position = int(match[2] or 1) - 1
            if position >= len(spans) or (not match[2] and len(spans) > 1):
                sites = positions(lines, old).get(old, [])
                raise ValueError(f"位置 {site} 无效或有歧义。{old} 的位置 {site_list(sites) or '无匹配'}。"
                                 "冒号后只数本行同一词。按原文分组修改或保留")
            start, end = spans[position]
            columns = changes.setdefault(index, {})
            if start in columns:
                raise ValueError(f"line {index + 1}: same token selected twice")
            columns[start] = end, new
    if tracked:
        # Diagnose positions only. Do not echo unrelated lines from the document.
        missing = []
        for index, line in enumerate(lines):
            occurrences = {}
            for match in TOKEN.finditer(line):
                token = match[0]
                if token not in tracked:
                    continue
                occurrences[token] = occurrences.get(token, 0) + 1
                if match.start() not in changes.get(index, {}) and len(missing) < 12:
                    missing.append(f"{token}@{index + 1}:{occurrences[token]}")
        if missing:
            raise ValueError("未覆盖的词@行号:出现次序（至多 12 处）" + ", ".join(missing)
                             + "。核对表格、图和验收。角色用 --role，数值用 --value，其他用 --keep 行号 原词")
    for index, columns in changes.items():
        for start in sorted(columns, reverse=True):
            end, new = columns[start]
            lines[index] = lines[index][:start] + new + lines[index][end:]
    return "".join(lines)


def value_sites(edits):
    count = 0
    for sites, old, new in edits:
        before, after = QUANTITY.fullmatch(old), QUANTITY.fullmatch(new)
        if not before or not after:
            raise ValueError("--value accepts only unsigned quantities, leaving surrounding wording intact")
        if before[2] != after[2] or len(before[1] or "") != len(after[1] or ""):
            raise ValueError("--value requires identical units and decimal places")
        count += len(sites.split(","))
    return count


def read_text(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular file")
    return path.read_bytes().decode("utf-8")


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, usage=f"%(prog)s source (--lines [--index] | ({EDIT_FORMAT} | --at 行组 旧词 新词)... [--check PATH])")
    parser.add_argument("source", type=Path)
    parser.add_argument("--lines", action="store_true", help="show the original with 1-based line numbers")
    parser.add_argument("--index", action="store_true", help="append repeated token sites to --lines")
    for flag, name in [("--at", "token"), ("--role", "component"), ("--value", "same-unit quantity")]:
        parser.add_argument(flag, nargs=3, action="append", default=[], metavar=("LINES", "OLD", "NEW"),
                            help=f"{name} at 1-based selections, e.g. 4,7:2")
    parser.add_argument("--keep", nargs=2, action="append", default=[], metavar=("LINES", "OLD"),
                        help="preserve occurrences of an original --value or --role token")
    parser.add_argument("--check", type=Path, help="compare an existing draft instead of printing")
    args = parser.parse_args()
    try:
        if args.index and not args.lines:
            parser.error("--index requires --lines")
        if args.lines and (args.at or args.role or args.value or args.keep or args.check):
            parser.error("--lines accepts only --index")
        if not (args.lines or args.at or args.role or args.value):
            parser.error("specify --lines, --role, --at or --value")
        original = read_text(args.source)
        if args.lines:
            lines = original.splitlines()
            for number, row in enumerate(lines, 1):
                print(f"{number}\t{row}")
            if args.index:
                show_index(lines)
            return
        count = value_sites(args.value)
        expected = patch(original, args.at, values=args.value, roles=args.role, keeps=args.keep)
        if args.check:
            if expected != read_text(args.check):
                sys.exit("draft differs from permitted substitutions")
        else:
            if count:
                print(f"[校验提醒，勿转述] --value 仅更新了 {count} 处数值。直接复制下方正文到最后一个标点，"
                      "保留原句和边界措辞。", file=sys.stderr, flush=True)
            sys.stdout.buffer.write(expected.encode("utf-8"))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
