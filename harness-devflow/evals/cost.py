"""Measure one deterministic short route through a trusted plugin's public CLI fixture."""
import argparse
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch


def measure(plugin, *, legacy=False):
    # Launch each version in its own interpreter to avoid reusing the first imported runtime.
    sys.path[:0] = [str(plugin), str(plugin / "tests")]
    from harness import __version__, git
    from test_codex_flow import CodexFlowTests

    case = CodexFlowTests()
    calls = []

    def invoke(*args):
        result = case.cli(*args)
        calls.append((args[0], len(json.dumps(result, ensure_ascii=False).encode())))
        return result

    def advance(name, **fields):
        submit = ("submit", "--result", str(case.body(name, **fields)))
        if legacy:
            invoke(*submit)
            return invoke("next")
        return invoke(*submit, "--next")

    try:
        case.setUp()
        start = time.monotonic()
        with patch.object(git, "git", wraps=git.git) as ops:
            invoke("next")
            packet = advance("intake", details=case.details)
            case.assertEqual(packet["action"]["kind"], "prepare_module")
            _, receipt = case.implement_module()
            case.verify_module("core", receipt)
            packet = advance("implement")
            for stage in ("review", "integration"):
                case.assertEqual(packet["stage"], stage)
                case.assertEqual(invoke("verify")["status"], "passed")
                packet = advance(stage)
            case.assertEqual(packet["action"]["kind"], "finished")
            case.assertEqual(packet["status"], "complete")
            executions = sum(not run.get("reused_from") for run in case.flow.load()["runs"])
            case.assertEqual(executions, 1)
        return {"version": __version__, "mode": "legacy" if legacy else "combined",
                "transitions_and_verification": [name for name, _ in calls],
                "response_bytes": sum(size for _, size in calls), "git_calls": ops.call_count,
                "check_executions": executions, "seconds": round(time.monotonic() - start, 3),
                "skill_bytes": sum((plugin / "skills" / name / "SKILL.md").stat().st_size
                                   for name in ("flow", "intake", "implement", "review"))}
    finally:
        case.doCleanups()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plugin", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--legacy", action="store_true", help="Use separate submit and next calls")
    args = parser.parse_args()
    print(json.dumps(measure(args.plugin.resolve(), legacy=args.legacy)))
