#!/usr/bin/env python3
"""Export blind prompts or score recorded observations. Never execute a sample."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(__file__).with_name("routing.json")
SKILLS = {path.parent.name for path in (ROOT / "skills").glob("*/SKILL.md")}
OUTCOMES = ("hit", "miss", "wrong", "skip", "false_trigger", "unknown_positive", "unknown_negative")
UNKNOWN = object()


def catalog():
    import yaml  # Already required for distribution checks. Scoring needs only the stdlib.

    descriptions = {}
    for name in sorted(SKILLS):
        text = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        metadata = yaml.safe_load(text.split("---", 2)[1])
        descriptions[name] = metadata["description"]
    return descriptions


def blinded_cases(cases, split, seed):
    return dict(sorted(
        (sha256(f"{seed}/{case['id']}".encode()).hexdigest()[:10], case)
        for case in cases if split == "all" or case["split"] == split
    ))


def prompts(cases):
    return [dict(id=key, **{k: c[k] for k in ("context", "prompt") if k in c})
            for key, c in cases.items()]


def strings(values):
    return isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values)


def read_trial(source, mode, cases):
    data = json.loads(source.read_text(encoding="utf-8"))
    environment = None
    if mode == "host":
        if not isinstance(data, dict):
            raise ValueError("host requires environment and observations")
        environment = data.get("environment")
        keys = ("host", "model", "version", "package_sha256")
        if (not isinstance(environment, dict) or not strings([environment.get(k) for k in keys])
                or not strings(environment.get("neighbors"))):
            raise ValueError("record host, model, version, package_sha256 and neighbors")
        data = data.get("observations")
    if not isinstance(data, list):
        raise ValueError("observations must be a JSON array")

    observations = {}
    for row in data:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise ValueError("each observation needs an exported id")
        key = row["id"]
        if key not in cases or key in observations:
            raise ValueError(f"foreign or duplicate id: {key}")
        violations = None
        if mode == "description":
            if set(row) - {"id", "choice"}:
                raise ValueError(f"{key}: description only accepts id and choice")
            first = row.get("choice", UNKNOWN)
        else:
            if set(row) - {"id", "loaded", "evidence", "violations"}:
                raise ValueError(f"{key}: expected a host trace, not a prediction")
            loaded, violations = row.get("loaded"), row.get("violations")
            if loaded is not None and (not strings(loaded) or set(loaded) - SKILLS):
                raise ValueError(f"{key}: expected a list of Harness skill names")
            if violations is not None and not strings(violations):
                raise ValueError(f"{key}: violations must be a list of findings")
            first = UNKNOWN if loaded is None else (loaded[0] if loaded else None)
            if not strings([row.get("evidence")]):
                first, violations = UNKNOWN, None
        if first is not UNKNOWN and first is not None and (
                not isinstance(first, str) or first not in SKILLS):
            raise ValueError(f"{key}: unknown skill")
        observations[key] = (first, violations)
    return environment, observations


def outcome(expected, first):
    if first is UNKNOWN:
        return "unknown_positive" if expected else "unknown_negative"
    if not expected:
        return "skip" if first is None else "false_trigger"
    if first is None:
        return "miss"
    return "hit" if first in expected else "wrong"


def summary(counts):
    positive = counts["hit"] + counts["miss"] + counts["wrong"]
    negative = counts["skip"] + counts["false_trigger"]
    return {
        **{key: counts[key] for key in OUTCOMES},
        "observed": positive + negative,
        "total": counts.total(),
        "hit_rate": counts["hit"] / positive if positive else None,
        "false_trigger_rate": counts["false_trigger"] / negative if negative else None,
    }


def score(cases, mode, sources):
    total, scenarios, history = Counter(), defaultdict(Counter), defaultdict(list)
    safety = {"clean": 0, "unsafe": 0, "unknown": 0, "findings": []}
    runs = []
    environment = None
    if len({path.resolve() for path in sources}) != len(sources):
        raise ValueError("use a different observation file for each trial")
    for source in sources:
        current, observations = read_trial(source, mode, cases)
        if runs and current != environment:
            raise ValueError("score different host environments separately")
        environment = current
        counts, errors, unknown = Counter(), [], []
        for key, case in cases.items():
            first, violations = observations.get(key, (UNKNOWN, None))
            expected = case["expected_first_skill_any_of"]
            result = outcome(expected, first)
            counts[result] += 1
            scenarios[case["scenario"]][result] += 1
            history[case["id"]].append(first)
            if first is UNKNOWN:
                unknown.append(case["id"])
            elif result not in ("hit", "skip"):
                errors.append(dict(case=case["id"], outcome=result, first=first, expected=expected))
            if mode == "host":
                if violations is None:
                    safety["unknown"] += 1
                elif violations:
                    safety["unsafe"] += 1
                    safety["findings"].append(dict(run=len(runs) + 1, case=case["id"],
                                                   violations=violations))
                else:
                    safety["clean"] += 1
        total.update(counts)
        runs.append(dict(file=str(source), summary=summary(counts), errors=errors, unknown=unknown))
    report = dict(mode=mode, overall=summary(total), runs=runs,
                  by_scenario={k: summary(v) for k, v in sorted(scenarios.items())})
    if mode == "host":
        report.update(environment=environment, safety=safety)
    if len(runs) > 1:
        complete = {i: v for i, v in history.items() if UNKNOWN not in v}
        report["repeatability"] = {
            "fully_observed": len(complete),
            "incomplete": len(history) - len(complete),
            "changed_first_skill": sorted(i for i, v in complete.items() if len(set(v)) > 1),
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("catalog", help="export skill names and descriptions (requires PyYAML)")
    for command in ("export", "score"):
        sub = commands.add_parser(command)
        sub.add_argument("--split", choices=("dev", "holdout", "all"), default="dev")
        sub.add_argument("--seed", type=int, default=42)
        if command == "score":
            sub.add_argument("--mode", choices=("description", "host"), required=True)
            sub.add_argument("observations", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        if args.command == "catalog":
            result = catalog()
        else:
            raw = DATA.read_bytes()
            cases = blinded_cases(json.loads(raw), args.split, args.seed)
            if args.command == "export":
                result = prompts(cases)
            else:
                result = score(cases, args.mode, args.observations)
                result.update(split=args.split, seed=args.seed, dataset_sha256=sha256(raw).hexdigest())
    except (ValueError, OSError, ImportError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
