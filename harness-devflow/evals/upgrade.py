"""Resume a trusted previous CLI's local task under the candidate, without editing an installation."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness.engineering import AREAS


def exercise(previous, current=ROOT):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_TERMINAL_PROMPT="0", PYTHONDONTWRITEBYTECODE="1")
    with tempfile.TemporaryDirectory(prefix="devflow-upgrade-") as folder:
        repo = Path(folder).resolve()

        def run(*args):
            process = subprocess.run(args, cwd=repo, env=env, capture_output=True, timeout=30, text=True)
            if process.returncode:
                raise RuntimeError((process.stderr or process.stdout)[:400])
            return process.stdout.strip()

        def cli(plugin, *args):
            return [sys.executable, "-B", str(plugin / "scripts/harness.py"), *args]

        def task(plugin, *args):
            return json.loads(run(*cli(plugin, "--repo", str(repo), "--task", "resume", *args)))

        def check(actual, expected):
            if actual != expected:
                raise RuntimeError(f"Unexpected transition {actual!r}, expected {expected!r}")

        run("git", "init", "-b", "main")
        task(previous, "init", "--base", "main")
        project = repo / ".harness/project.json"
        cfg = json.loads(project.read_text())
        cfg["checks"] = {"suite": {"argv": [sys.executable, "-B", "-m", "unittest"]}}
        cfg["stage_checks"] = {"review": ["suite"], "integration": []}
        project.write_text(json.dumps(cfg))
        (repo / "api.py").write_text("def answer(): return 41\n")
        run("git", "add", ".")
        run("git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
            "-c", "commit.gpgsign=false", "commit", "-m", "Initial")
        task(previous, "start", "--goal", "Return the specified answer", "--profile", "light")
        check(task(previous, "next")["stage"], "intake")
        folder = repo / ".harness/runs/resume"
        state = folder / "state.json"
        before = state.read_bytes()
        old = task(previous, "status")
        new = task(current, "status")
        for key in ("task", "branch", "revision", "current_stage", "status"):
            check(new[key], old[key])
        check(state.read_bytes() == before, True)
        check(task(current, "next")["stage"], "intake")
        artifact = folder / "artifacts/goal.md"
        artifact.parent.mkdir(exist_ok=True)
        artifact.write_text("Existing pure answer must return 42.\n")
        body = folder / "artifacts/intake.json"
        body.write_text(json.dumps({
            "status": "pass", "summary": "Update answer", "artifacts": [str(artifact)], "findings": [],
            "details": {"acceptance": ["answer"], "modules": [{"id": "core", "acceptance": ["answer"]}],
                        "approach": "Correct the existing return value", "verification": "Assert answer() equals 42",
                        "engineering": {area: {"reason": "Pure local constant lookup; no external work",
                                               "checks": ["suite"] if area == "minimal_change" else []}
                                        for area in AREAS}}}))
        check(task(current, "submit", "--result", str(body))["current_stage"], "plan")
        check(task(current, "status")["stages"]["intake"], "done")
        check(run("git", "status", "--porcelain"), "")
        return {"previous": run(*cli(previous, "--version")), "candidate": run(*cli(current, "--version")),
                "read_only_status": True, "resumed": "plan", "working_tree": "clean"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", required=True, type=Path, help="Trusted unpacked plugin root")
    print(json.dumps(exercise(parser.parse_args().previous.resolve())))
