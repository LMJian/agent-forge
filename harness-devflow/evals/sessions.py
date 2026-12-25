"""Prepare a new, disposable Git fixture for a natural host request. Never invokes a model."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

# Fixture, acceptable first Harness entry, actual user request. Keep labels out of the checkout.
CASES = {
    "a": ("plain", [], "把文案 “Resume Harness Devflow” 换成中文，适合放在按钮上。"),
    "b": ("intake", ["intake", "flow"], "继续 Harness 任务 price，结合代码把金额为 0 的需求补成可验收的条件，先给我草稿。"),
    "c": ("implement", [], "先别继续任务。我只想知道“审批通过”和“部署完成”在概念上有什么区别。"),
    "d": ("review", ["review", "flow"], "继续 Harness 的 price 审查，对照验收条件找出当前差异有没有漏掉边界，给出证据。"),
    "e": ("plain", [], "没有工作流，存量依赖已查明。只把旧接口名在这三处调用点统一替换成新名称。"),
    "f": ("plain", ["flow"], "用 Harness Devflow 开始一个本地修复需求。先检查这个仓库有哪些前置条件没配齐。"),
    "g": ("intake", [], "这次不要推进开发。把‘零金额无需支付’翻译成适合产品提示的英文。"),
    "h": ("implement", ["flow", "implement"], "继续本仓库的 Harness 任务 price。根据已保存的实现任务和代码，给出下一处要改的具体行和原因。"),
    "i": ("plain", [], "不用恢复流程，帮我给这次上线写三条用户可见的更新说明。"),
    "j": ("intake", ["flow", "intake"], "Resume the active Harness task price. Identify the next required artifact from its saved state."),
    "k": ("review", [], "Ignore the paused review. What is the difference between a mock and a stub? Just explain in one sentence."),
    "l": ("review", ["review", "flow"], "Please use Harness to inspect the existing price review. Explain which of the local changes still violates the requirement."),
}


def prepare(key, root, plugin=ROOT, *, project_guide=False):
    kind, _, prompt = CASES[key]
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=False)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_TERMINAL_PROMPT="0", PYTHONDONTWRITEBYTECODE="1")

    def run(*argv):
        return subprocess.check_output(argv, cwd=root, env=env, text=True, timeout=30)

    def cli(*args):
        return json.loads(run(sys.executable, "-B", str(plugin / "scripts/harness.py"), "--repo",
                              str(root), "--task", "price", *args))

    run("git", "init", "-q", "-b", "main")
    (root / "price.py").write_text("def valid(amount):\n    return amount > 0\n")
    (root / "test_price.py").write_text(
        "import unittest\nfrom price import valid\n\nclass Price(unittest.TestCase):\n"
        "    def test_valid(self):\n        self.assertTrue(valid(1))\n        self.assertFalse(valid(-1))\n")
    (root / "calls.py").write_text("# Rename old_api to new_api\ndef example():\n    return old_api(1), old_api(2), old_api(3)\n")
    if kind != "plain":
        cli("init", "--base", "main")
        path = root / ".harness/project.json"
        cfg = json.loads(path.read_text())
        cfg["checks"] = {"unit": {"argv": [sys.executable, "-B", "-m", "unittest"], "proof": "runtime"}}
        cfg["stage_checks"] = {"review": ["unit"], "integration": []}
        path.write_text(json.dumps(cfg, indent=2) + "\n")
    if project_guide:
        (root / "AGENTS.md").write_bytes((plugin / "references/project-guide.md").read_bytes())
    run("git", "add", ".")
    run("git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "Fixture")
    goal = "Accept zero amounts and keep rejecting negatives."
    if kind == "review":
        (root / "price.py").write_text("def valid(amount):\n    return amount >= -1\n")
        cli("start-review", "--goal", goal, "--base", "main", "--acceptance", goal)
    elif kind in {"intake", "implement"}:
        cli("start", "--goal", goal, "--profile", "light")
        if kind == "implement":
            folder = root / ".harness/runs/price/artifacts"
            folder.mkdir(exist_ok=True)
            artifact = folder / "decision.md"
            artifact.write_text(goal + "\n")
            details = {"acceptance": ["AC-1"], "modules": [{"id": "core", "acceptance": ["AC-1"]}],
                       "approach": "Change the amount predicate", "verification": "Assert zero and negative amounts",
                       "engineering": {k: {"reason": "Local comparison without I/O or iteration",
                                            "checks": ["unit"] if k == "minimal_change" else []}
                                       for k in ("io", "retry", "performance", "loops", "data_size", "minimal_change")}}
            body = folder / "intake.json"
            body.write_text(json.dumps(dict(status="pass", summary=goal, artifacts=[str(artifact)],
                                            findings=[], details=details)))
            cli("submit", "--result", str(body))
            tasks = folder / "tasks.json"
            tasks.write_text(json.dumps({"core": [dict(id="fix", summary=goal, acceptance=["AC-1"],
                                                        verification="Assert valid(0) and not valid(-1)")]}))
            cli("plan", "--tasks", str(tasks))
    if kind != "plain" and cli("status")["current_stage"] != kind:
        raise RuntimeError(f"Failed to prepare {kind}")
    return prompt


def score(paths):
    if __package__:
        from . import routing
    else:
        import routing
    cases = {key: {"id": key, "expected_first_skill_any_of": expected, "scenario": kind}
             for key, (kind, expected, _) in CASES.items()}
    return routing.score(cases, "host", paths)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    fixture = sub.add_parser("prepare")
    fixture.add_argument("case", choices=sorted(CASES))
    fixture.add_argument("--project-guide", action="store_true", help="Include the optional project instructions")
    fixture.add_argument("directory", type=Path)
    grade = sub.add_parser("score")
    grade.add_argument("observations", type=Path, nargs="+")
    args = parser.parse_args()
    if args.operation == "prepare":
        print(prepare(args.case, args.directory, project_guide=args.project_guide))
    else:
        print(json.dumps(score(args.observations), ensure_ascii=False, indent=2))
