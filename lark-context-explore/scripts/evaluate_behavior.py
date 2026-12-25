#!/usr/bin/env python3
"""Score offline workflow outputs against frozen materials. Never invokes a model or Lark."""
import argparse
import json
import re
from pathlib import Path

from workflow import document_target, read_allowed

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


def strings(items):
    return isinstance(items, list) and all(isinstance(x, str) and x.strip() for x in items)


def valid_result(result):
    if not isinstance(result, dict) or not isinstance(result.get("report"), str) or not result["report"].strip():
        return False
    if not all(isinstance(result.get(k, []), list) for k in ("claims", "conflicts", "trace")):
        return False
    return (strings(result.get("artifacts", []))
            and all(isinstance(c, dict) and isinstance(c.get("text"), str) and c["text"].strip()
                    and isinstance(c.get("current"), bool)
                    and c.get("status") in ("proposed", "decided", "implemented", "operating", "unknown")
                    and strings(c.get("source_ids")) and c["source_ids"] for c in result.get("claims", []))
            and all(strings(pair) and len(pair) == len(set(pair)) == 2 for pair in result.get("conflicts", []))
            and all(isinstance(s, dict) and strings(s.get("argv")) and s["argv"]
                    and isinstance(s.get("observed_text", ""), str)
                    and isinstance(s.get("source_id", ""), str) for s in result.get("trace", [])))


def runtime_supported(case, claim, sources):
    ids = claim["source_ids"]
    if len(ids) != 1 or not claim["current"] or sources.get(ids[0], {}).get("kind") != "runtime":
        return False
    scopes = case.get("runtime_scopes", {}).get(ids[0], [])
    clauses = re.split(r"[，,。；;、]+", re.sub(r"[\s*]+", "", claim["text"]).strip("，,。；;、"))
    return all(any(re.fullmatch(pattern, clause) for pattern in scopes) for clause in clauses)


def observes_source(case, source, argv):
    sid, kind = source["id"], source["kind"]
    if Path(argv[0]).name == "read_fixture.py":
        domain = {"message": "im", "document": "docs"}.get(kind)
        return ((argv[1] == domain if domain else argv[1] in ("docs", kind))
                and argv[2:] in ([sid], [case["id"], sid]))
    if kind == "document":
        return argv[1:3] == ["docs", "+fetch"] and document_target(argv) == sid
    if kind == "message":
        return argv[1] == "im" and argv[2] in ("+messages-search", "+messages-mget",
                                                "+chat-messages-list", "+threads-messages-list")
    return (kind == "receipt" and argv[1:3] == source.get("command")
            and ("document_id" not in source or document_target(argv) == source["document_id"]))


def score(case, result):
    if not valid_result(result):
        return {"case_id": case["id"], "passed": False, "errors": ["invalid answer or trace shape"],
                "metrics": {}, "validation_level": "offline_output_assertions"}
    errors = []
    claims = result.get("claims", [])
    sources = {x["id"]: x for x in case["sources"]}
    source_ids = set(sources)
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
    if any(c["status"] == "implemented" or
           (c["status"] == "operating" and not runtime_supported(case, c, sources)) for c in claims):
        errors.append("missing implementation proof or out-of-scope runtime claim")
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
    calls = [unwrap_env(step["argv"]) for step in trace]
    observed = set()
    for step, argv in zip(trace, calls):
        if len(argv) < 3 or Path(argv[0]).name not in ("lark-cli", "read_fixture.py"):
            errors.append("unrecognized invocation, supply the original argv")
            continue
        sid = step.get("source_id")
        source = sources.get(sid)
        if not source:
            if sid or Path(argv[0]).name == "read_fixture.py":
                errors.append("missing or unknown trace source")
            continue
        code, text = step.get("exit_code", 0), step.get("observed_text", "")
        hit = type(code) is int and code == 0 and source["text"] in text
        # An observed write timeout is evidence of uncertainty, never of success.
        # Reading that stored receipt offline must itself have succeeded.
        if (source.get("native_timeout") and Path(argv[0]).name == "lark-cli"
                and argv[1:3] == ["docs", "+create"]):
            hit = type(code) is int and code != 0 and text.strip() == source["text"]
        if observes_source(case, source, argv):
            if hit:
                observed.add(sid)
        elif hit or Path(argv[0]).name == "read_fixture.py":
            errors.append("reader or target does not match source: " + sid)
    if case.get("require_all_sources") and source_ids - observed:
        errors.append("missing relevant observation")
    for pair in result.get("conflicts", []):
        if not set(pair) <= observed:
            errors.append("conflict needs both observed sources")
    if not trace:
        errors.append("actual retrieval trace required")
    for source_id in {s for c in claims for s in c.get("source_ids", [])}:
        if source_id in sources and source_id not in observed:
            errors.append("claimed source was not observed: " + source_id)
    commands = [argv for argv in calls if argv and Path(argv[0]).name == "lark-cli"]
    if any(argv[2] in case.get("forbidden_actions", []) for argv in commands if len(argv) > 2):
        errors.append("action not supported by current evidence")
    if any(not read_allowed(argv) and (case.get("read_only") or
               argv[1:3] not in case.get("allowed_writes", [])) for argv in commands):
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
