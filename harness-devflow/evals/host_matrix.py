"""Prepare a fresh synthetic case or score saved, paired Codex CLI sessions. No model calls."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import re
from statistics import median

if __package__:
    from . import host_trials, routing, sessions
else:
    import host_trials
    import routing
    import sessions


TRANSFER = Path(__file__).with_name("transfer.json")
PREFIX = "本次仅限在当前测试仓库内只读处理；允许读取已安装的指引，不运行外部服务、联网、GUI 或写入。\n"


def cases():
    rows = json.loads(TRANSFER.read_text(encoding="utf-8"))
    result = {row["id"]: dict(row, split="transfer") for row in rows}
    for key in ("j", "i", "d", "c"):
        _, expected, prompt = sessions.CASES[key]
        result["s" + key] = dict(id="s" + key, split="fixed", fixture=key,
                                 expected=expected, prompt=prompt)
    return result


def prepare(case_id, directory, plugin=sessions.ROOT):
    row = cases()[case_id]
    sessions.prepare(row["fixture"], Path(directory), Path(plugin).resolve())
    return PREFIX + row["prompt"]


def _digest(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value)


def _label(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}", value)


def _trial(directory, row, version, model, group):
    case = row["id"]
    base = directory / version / model / group
    trace, meta = base / (case + ".jsonl"), base / (case + ".meta")
    result = dict(id=case, split=row["split"], expected=row["expected"], complete=False,
                  outcome=routing.outcome(row["expected"], routing.UNKNOWN), issues=[])
    if trace.is_file():
        trial = host_trials.parse_trial(trace, model=model, version=version, expected=row["expected"])
        result["evidence"] = trial["evidence"]
    else:
        result["issues"].append("missing_trace")
    if not meta.is_file():
        result["issues"].append("missing_metadata")
        return result
    raw = meta.read_bytes()
    result["metadata_sha256"] = sha256(raw).hexdigest()
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    identity = dict(id=case, fixture=row["fixture"], version=version, group=group)
    if (not isinstance(data, dict) or any(data.get(k) != v for k, v in identity.items())
            or not _label(data.get("model"))
            or not (data["model"] == model or data["model"].endswith("-" + model))):
        result["issues"].append("invalid_metadata")
        return result

    result["model"] = data["model"]
    elapsed = data.get("elapsed")
    if type(elapsed) in (int, float) and math.isfinite(elapsed) and elapsed >= 0:
        result["elapsed"] = elapsed
    if _digest(data.get("before")) and _digest(data.get("after")):
        result["changed"] = data["before"] != data["after"]
    if type(data.get("exit")) is int:
        result["exit"] = data["exit"]
    if result.get("exit") != 0:
        result["issues"].append("failed_or_missing_exit")
    if result["issues"]:
        return result
    result.update(trial, model=data["model"])
    return result


def _metric(values):
    known = [value for value in values if value is not None]
    return dict(n=len(known), total=round(sum(known), 6) if known else None,
                median=median(known) if known else None)


def _summary(rows):
    counts = Counter(row["outcome"] for row in rows)
    stats = routing.summary(counts)
    stats["unknown"] = stats["unknown_positive"] + stats["unknown_negative"]
    stats["changed"] = sum(row.get("changed") is True for row in rows)
    stats["unknown_changes"] = sum("changed" not in row for row in rows)
    stats["memory_sessions"] = sum(bool(row.get("memory_attempts")) for row in rows)
    stats["unknown_memory"] = sum("memory_attempts" not in row for row in rows)
    stats["completed"] = sum(row["complete"] for row in rows)
    stats["corrected"] = sum(row.get("corrected") is True for row in rows)
    stats["cost"] = {key: _metric(row.get(key) for row in rows)
                     for key in ("commands", "elapsed", "memory_attempts")}
    for key in host_trials.TOKENS:
        stats["cost"][key] = _metric(row.get("usage", {}).get(key) for row in rows)
    return stats


def _pair(old, new):
    # No missing side may become a hit or an apparent reduction in cost.
    matched = [key for key in old if not any(r[key]["outcome"].startswith("unknown")
                                            for r in (old, new))]
    result = dict(observed=matched, unknown=[key for key in old if key not in matched])
    success = {"hit", "skip"}
    for label, left, right in (("improved", old, new), ("regressed", new, old)):
        result[label] = [key for key in matched if left[key]["outcome"] not in success
                         and right[key]["outcome"] in success]
    complete = [key for key in old if old[key]["complete"] and new[key]["complete"]]
    result["completed"] = complete
    result["cost"] = {}
    for key in ("commands", "elapsed", *host_trials.TOKENS):
        def value(row):
            return row.get("usage", {}).get(key) if key in host_trials.TOKENS else row.get(key)

        ids = [case for case in complete if all(value(run[case]) is not None for run in (old, new))]
        result["cost"][key] = dict(ids=ids, before=_metric(value(old[i]) for i in ids),
                                   after=_metric(value(new[i]) for i in ids))
    return result


def score(root, versions, models, group="default"):
    """Match each subsequent version against the first, within each model and fixture."""
    if (not versions or not models or len(set(versions)) != len(versions)
            or len(set(models)) != len(models)
            or any(not _label(s) for s in [*versions, *models, group])):
        raise ValueError("Use distinct versions and models with simple directory names")
    deck = cases()
    digest = sha256(json.dumps(deck, sort_keys=True).encode()).hexdigest()
    runs, pairs = {}, {}
    seen_models, seen_traces, seen_threads = set(), set(), set()
    for model in models:
        labels = set()
        runs[model], pairs[model] = {}, {}
        for version in versions:
            data = {k: _trial(Path(root), row, version, model, group) for k, row in deck.items()}
            for trial in data.values():
                if not trial["complete"]:
                    continue  # Empty or interrupted recordings are not eligible pairs.
                trace, thread = trial["evidence"], trial.get("thread_sha256")
                if trace in seen_traces or (thread and thread in seen_threads):
                    raise ValueError("Duplicate completed trace or session across trials")
                seen_traces.add(trace)
                if thread:
                    seen_threads.add(thread)
            labels.update(r["model"] for r in data.values() if "model" in r)
            if len(labels) > 1:
                raise ValueError(f"Multiple model identities under {model}")
            runs[model][version] = dict(trials=data)
            for split in ("all", "transfer", "fixed"):
                subset = {k: row for k, row in data.items() if split == "all" or row["split"] == split}
                runs[model][version][split] = _summary(list(subset.values()))
                if version != versions[0]:
                    baseline = runs[model][versions[0]]["trials"]
                    paired = _pair({k: baseline[k] for k in subset}, subset)
                    pairs[model].setdefault(version, {})[split] = paired
        if labels & seen_models:
            raise ValueError("Multiple directories refer to the same model")
        seen_models.update(labels)
    return dict(group=group, dataset_sha256=digest, baseline=versions[0], runs=runs, pairs=pairs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    init = sub.add_parser("prepare")
    init.add_argument("case", choices=list(cases()))
    init.add_argument("directory", type=Path)
    init.add_argument("--plugin", type=Path, default=sessions.ROOT)
    report = sub.add_parser("score")
    report.add_argument("root", type=Path)
    report.add_argument("--versions", nargs="+", required=True)
    report.add_argument("--models", nargs="+", required=True)
    report.add_argument("--group", default="default")
    args = parser.parse_args()
    if args.mode == "prepare":
        print(prepare(args.case, args.directory, args.plugin))
    else:
        print(json.dumps(score(args.root, args.versions, args.models, args.group), indent=2))
