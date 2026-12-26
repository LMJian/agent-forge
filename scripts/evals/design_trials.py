"""Grade independent first attempts on the same offline design fixture. Never replay commands."""
import argparse
import json
from pathlib import Path
import re
import runpy
import sys

EVALS = Path(__file__).resolve().parents[2] / "server-tech-design/evals"
CHECK = runpy.run_path(str(EVALS / "check_first_delivery.py"))
MULTI = "multi-turn-owner-and-cutoff"
VALUE = "value-only-neighbors"
CASES = (MULTI, VALUE, "s-bounded", "single-field-review", "focused-unit-review")


def read(path):
    return path.read_text(encoding="utf-8")


def fixture(case):
    rows = (json.loads(read(Path(__file__).with_name("skill_trials.json"))) if case == "s-bounded"
            else json.loads(read(EVALS / "cases.json"))["cases"])
    return next(row for row in rows if row["id"] == case)


def grade(case, answers):
    if case == MULTI:
        issues = [item for text, hours in zip(answers, (12, 6))
                  for item in CHECK["revision_checks"](text, hours).values()]
        issues.append(CHECK["check_first_preservation"](answers[0]))
        issues.append(CHECK["check_preservation"](*answers))
    elif case == VALUE:
        issues = list(CHECK["value_only"](answers[0]).values())
    else:
        key = "absolute-expiry-check" if case == "s-bounded" else case
        issues = list(CHECK["unit_checks"](answers[0], key).values())
    errors = [issue for items in issues for issue in items]
    if any("not checked:" not in error for error in errors):
        return "fail"
    return "not_checked" if errors else "pass"


def inspect(folder, row, entries):
    prompts = [row["request"], *row.get("turns", [])]
    answers, turns, problems = [], [], set()
    allowed = {f"turn{i}.{ext}" for i in range(1, len(prompts) + 1) for ext in ("json", "md")}
    if any(p.name not in allowed for p in folder.glob("turn*")):
        problems.add("extra_turn")
    source = folder / "data"
    if {p.relative_to(source).as_posix() for p in source.rglob("*") if p.is_file()} != set(row["files"]):
        problems.add("wrong_fixture")
    for key, text in row["files"].items():
        path = source / key
        if not path.is_file() or path.read_bytes() != text.encode("utf-8"):
            problems.add("wrong_fixture")
    for i, prompt in enumerate(prompts, 1):
        turn = {"turn": i, "commands": 0, "nonzero": 0, "chars": 0}
        turns.append(turn)
        try:
            data = json.loads(read(folder / f"turn{i}.json"))
            digest = data.get("entry_sha256")
            if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
                problems.add("unknown_entry")
            else:
                entries.add(digest)
            if (type(data.get("turn")) is not int or data["turn"] != i or data.get("request") != prompt
                    or data.get("unchanged") is not True or data.get("others") not in ([], ["userMessage"])):
                problems.add("unexpected_input_or_action")
            if data.get("status") != "completed" or data.get("errors") != []:
                problems.add("incomplete")
            commands = data["commands"]
            if not isinstance(commands, list):
                raise TypeError
            turn["commands"] = len(commands)
            for cmd in commands:
                if (cmd.get("leaked") is not False or type(cmd.get("exit")) is not int
                        or type(cmd.get("chars")) is not int or cmd["chars"] < 0):
                    problems.add("invalid_command")
                    continue
                turn["nonzero"] += int(cmd["exit"] != 0)
                turn["chars"] += cmd["chars"]
            answer = read(folder / f"turn{i}.md")
            if not answer.strip():
                problems.add("empty_answer")
            answers.append(answer)
        except (OSError, ValueError, AttributeError, TypeError, KeyError):
            problems.add("missing_or_malformed_capture")
    return {"result": "not_checked" if problems else grade(row["id"], answers),
            "issues": sorted(problems), "turns": turns}


def summarize(case, runs):
    row = fixture(case)
    ids, entries, groups, attempts = set(), set(), set(), []
    captures = set()
    for run in runs:
        meta = json.loads(read(run / "run.json"))
        model, effort, mode, run_id = (meta[k] for k in ("model", "effort", "mode", "run_id"))
        if (not all(isinstance(x, str) and x.strip() for x in (model, effort, run_id))
                or mode not in ("blind", "named") or run_id in ids):
            raise ValueError("invalid metadata or duplicate run")
        for path in (run / case).glob("turn*.json"):
            info = path.stat()
            identity = (info.st_dev, info.st_ino)
            if identity in captures:
                raise ValueError("duplicate turn capture")
            captures.add(identity)
        ids.add(run_id)
        groups.add((model, effort, mode))
        attempts.append(inspect(run / case, row, entries))
    if len(groups) != 1 or len(entries) > 1:
        raise ValueError("mixed or empty cohort")
    totals = {key: sum(t[key] for a in attempts for t in a["turns"])
              for key in ("commands", "nonzero", "chars")}
    counts = {status: sum(a["result"] == status for a in attempts) for status in ("pass", "fail", "not_checked")}
    return {"case": case, "mode": mode, "entry_sha256": next(iter(entries), None),
            "planned": len(runs), **counts, "observed": totals, "attempts": attempts}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        report = summarize(args.case, args.runs)
    except (OSError, ValueError, KeyError, TypeError):
        parser.error("check run.json, unique run IDs, fixtures and consistent model, effort, mode and entry")
    print(json.dumps(report))
    sys.exit(1 if report["fail"] else 2 if report["not_checked"] else 0)
