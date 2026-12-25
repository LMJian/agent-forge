"""Measure one deterministic short route through a trusted plugin's public CLI fixture."""
import argparse
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch


def measure(plugin, *, legacy=False, full=None):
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

    def full_local(short):
        # Compare identical work and checks with no hidden module helpers. The task
        # created by the shared fixture is left outside the measured interval.
        if short:
            packet = invoke("start", "--goal", "Expose value", "--next")
        else:
            invoke("start", "--goal", "Expose value")
            packet = invoke("next")
        case.assertEqual(packet["stage"], "intake")
        packet = invoke("submit", "--result", str(case.body("decision", details=case.details)),
                        "--prepare" if short else "--next")
        if short:
            case.assertEqual(packet["action"]["kind"], "implement_task")
        else:
            invoke("prepare-module", "core")
        case.write("feature.py", "def value(): return 2\n")
        case.write("tests/test_feature.py", "import unittest\nfrom feature import value\n"
                   "class TestValue(unittest.TestCase):\n    def test_value(self): self.assertEqual(value(), 2)\n")
        body = dict(completed_tasks=["build"], acceptance=["AC-1"])
        if short:
            packet = invoke("submit-module", "core", "--result", str(case.body("module", **body)),
                            "--verify-and-finish")
            case.assertEqual(packet["module_verification"]["status"], "passed")
        else:
            verification = invoke("verify", "--module", "core")
            case.assertEqual(verification["status"], "passed")
            body["checks"] = [r["id"] for r in verification["checks"]]
            invoke("submit-module", "core", "--result", str(case.body("module", **body)))
            packet = advance("implement")
        case.assertEqual(packet["stage"], "review")
        case.assertEqual(invoke("verify")["status"], "passed")
        packet = advance("review")
        # The fixture also requires integration. Both routes must actually finish it.
        case.assertEqual(packet["stage"], "integration")
        case.assertEqual(invoke("verify")["status"], "passed")
        return advance("integration")

    def advance(name, **fields):
        submit = ("submit", "--result", str(case.body(name, **fields)))
        if legacy:
            invoke(*submit)
            return invoke("next")
        return invoke(*submit, "--next")

    try:
        case.setUp()
        if full:
            from harness.engine import Workflow
            case.flow.abort("Use a separate fixed-cost local task")
            case.flow = Workflow(case.root, "measure")
        start = time.monotonic()
        with patch.object(git, "git", wraps=git.git) as ops:
            if full:
                packet = full_local(full == "short")
            else:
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
        return {"version": __version__, "mode": full or ("legacy" if legacy else "combined"),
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--legacy", action="store_true", help="Use separate submit and next calls")
    mode.add_argument("--full-local", choices=["ordinary", "short"],
                      help="Include start and module operations for the same local task with integration")
    args = parser.parse_args()
    print(json.dumps(measure(args.plugin.resolve(), legacy=args.legacy, full=args.full_local)))
