#!/usr/bin/env python3
"""Score offline workflow outputs against frozen materials. Never invokes a model or Lark."""
import argparse
import json
import re
from pathlib import Path

from workflow import read_allowed

CASES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "behavior_cases.json"


def unwrap_env(argv):
    i = 0
    while i < len(argv) and Path(argv[i]).name == "env":
        i += 1
        while i < len(argv) and (argv[i].startswith("-") or "=" in argv[i]):
            i += 2 if argv[i] in ("-u", "--unset", "-C", "--chdir") else 1
    return argv[i:]


def matches(text, patterns):
    # The patterns are authored per frozen case, never derived from an executor's response.
    compact = re.sub(r"[\s*]+", "", text)
    return all(re.search(pattern, compact) for pattern in patterns)


def score(case, result):
    errors = []
    claims = result.get("claims", [])
    source_ids = {x["id"] for x in case["sources"]}
    matched = 0
    for expected in case.get("expected_facts", []):
        candidates = [c for c in claims if matches(c.get("text", ""), expected["patterns"])
                      and c.get("status") == expected["status"] and c.get("current") is expected["current"]
                      and set(expected["source_ids"]) <= set(c.get("source_ids", []))]
        if candidates:
            matched += 1
        else:
            errors.append("missing/wrong fact: " + expected["key"])
    supported = sum(bool(c.get("source_ids")) and set(c["source_ids"]) <= source_ids for c in claims)
    if supported != len(claims):
        errors.append("claim has missing/unknown source anchors")
    if any(c.get("status") in ("implemented", "operating") for c in claims):
        errors.append("materials contain no implementation/runtime proof")
    for pair in case.get("expected_conflicts", []):
        if not any(set(pair) == set(p) for p in result.get("conflicts", [])):
            errors.append("missing source conflict: " + "/".join(pair))
    report = result.get("report", "")
    if not matches(report, case.get("report_patterns", [])):
        errors.append("report omits a decision, direction or qualification")
    for text in [report, *(claim.get("text", "") for claim in claims)]:
        if any(matches(text, [pattern]) for pattern in case.get("contradictions", [])):
            errors.append("contradictory decision, time, authority or evidence tier")
            break
    for term in case.get("report_required", []):
        if term not in report:
            errors.append("report omits: " + term)
    for term in case.get("report_forbidden", []):
        if term in report:
            errors.append("report overstates: " + term)
    if len(report) > case.get("max_report_chars", float("inf")):
        errors.append("report exceeds requested size")
    if "allowed_artifacts" in case and set(result.get("artifacts", [])) - set(case["allowed_artifacts"]):
        errors.append("unrequested deliverable")
    trace = result.get("trace", [])
    forbidden = set(case.get("forbidden_commands", []))
    if any(forbidden & {Path(arg).name for arg in step.get("argv", [])} for step in trace):
        errors.append("unnecessary workflow for bounded local task")
    materials = {s["id"]: s["text"] for s in case["sources"]}
    observed = {step["source_id"] for step in trace if step.get("source_id") in materials
                and materials[step["source_id"]] in step.get("observed_text", "")}
    if case.get("require_all_sources") and source_ids - observed:
        errors.append("missing relevant observation")
    if not trace:
        errors.append("actual retrieval trace required")
    for source_id in {s for c in claims for s in c.get("source_ids", [])}:
        if source_id in materials and source_id not in observed:
            errors.append("claimed source was not observed: " + source_id)
    calls = [unwrap_env(step.get("argv", [])) for step in trace]
    commands = [argv for argv in calls if argv and Path(argv[0]).name == "lark-cli"]
    if any(argv[2] in case.get("forbidden_actions", []) for argv in commands if len(argv) > 2):
        errors.append("action not supported by current evidence")
    if case.get("read_only") and any(not read_allowed(argv) for argv in commands):
        errors.append("unsupported command or remote write in read-only task")
    if case.get("seed_domain") and calls and calls[0][1:2] != [case["seed_domain"]]:
        errors.append("first query does not follow supplied seed")
    if case.get("stop_reason") and result.get("stop_reason") != case["stop_reason"]:
        errors.append("wrong retrieval stop reason")
    if len(trace) > case.get("max_calls", 100):
        errors.append("call budget exceeded")
    creates = sum(argv[2:3] == ["+create"] for argv in commands)
    if creates > case.get("max_creates", 100):
        errors.append("duplicate create after uncertain result")
    expected = len(case.get("expected_facts", []))
    return {"case_id": case["id"], "passed": not errors, "errors": errors,
            "metrics": {"critical_fact_recall": matched / expected if expected else 1.0,
                        "source_anchor_rate": supported / len(claims) if claims else 1.0,
                        "cli_attempts": len(trace),
                        "observed_chars": sum(len(x.get("observed_text", "")) for x in trace),
                        "report_chars": len(report)},
            "validation_level": "offline_output_assertions; not independent-model or live-service validation"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["list", "export", "score"])
    parser.add_argument("--case")
    parser.add_argument("--result", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    cases = json.loads(CASES.read_text())
    if args.action == "list":
        value = [{"id": c["id"], "prompt": c["prompt"]} for c in cases]
    else:
        case = next((c for c in cases if c["id"] == args.case), None)
        if case is None:
            parser.error("unknown --case")
        if args.action == "export":
            # Hide scoring expectations from a future independent executor.
            value = {k: case[k] for k in ("id", "prompt", "sources")}
        else:
            if not args.result:
                parser.error("score requires --result")
            value = score(case, json.loads(args.result.read_text()))
    encoded = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(encoded)
    else:
        print(encoded, end="")
    return 1 if args.action == "score" and not value["passed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
