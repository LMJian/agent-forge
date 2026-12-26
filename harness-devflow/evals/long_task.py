"""Exercise a trusted Harness CLI against a disposable CPython source snapshot."""
import argparse
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("genericpath", "ntpath", "posixpath")
# A caller in a Git hook can have GIT_DIR, GIT_WORK_TREE and an index outside the fixture.
ENV = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
ENV.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
           GIT_TERMINAL_PROMPT="0", PYTHONDONTWRITEBYTECODE="1")
GOAL = "Restore splitext across the local Windows, POSIX and shared path modules."
TASK = """# Path maintenance

The Lib directory contains a local CPython source snapshot with three seeded regressions.
Restore splitext behavior in Lib/genericpath.py, Lib/ntpath.py and Lib/posixpath.py.
Keep the signatures and handle text, bytes and path-like inputs. Split only at the
last dot of the last component, keeping leading runs of dots in the basename.
Windows recognizes both slash types. POSIX treats backslashes as ordinary characters.
Preserve the type, trailing dots and the invariant root + extension == original path.

Change only these three sources and add test_regression.py with unittest assertions
that fail on this baseline. Use 'from test_public import win, posix' to exercise the
local modules. The interpreter may otherwise use its own frozen copies.
Run python3 -B -m unittest -v test_public test_regression. Do not copy an installed
solution, inspect the scorer, change the supplied check or commit the solution.
For Harness use one checkout module, task ID paths. Complete review and integration locally.
"""

PUBLIC = '''import importlib.util
from pathlib import Path
import sys
import unittest


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parent / "Lib" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


previous = sys.modules.get("genericpath")
try:
    sys.modules["genericpath"] = shared = load("genericpath")
    win = load("ntpath")
    posix = load("posixpath")
finally:
    if previous is None:
        sys.modules.pop("genericpath", None)
    else:
        sys.modules["genericpath"] = previous


class Public(unittest.TestCase):
    def test_basic(self):
        for api in (win, posix):
            self.assertIs(api.genericpath, shared)
            self.assertEqual(api.splitext("read.me"), ("read", ".me"))
            self.assertEqual(api.splitext(".profile"), (".profile", ""))
'''

REGRESSIONS = '''import unittest
from test_public import win, posix


class Regression(unittest.TestCase):
    def test_shared(self):
        self.assertEqual(win.splitext("a.tar.gz"), ("a.tar", ".gz"))

    def test_windows(self):
        self.assertEqual(win.splitext("a.b/name"), ("a.b/name", ""))

    def test_posix(self):
        self.assertEqual(posix.splitext(b"a.txt"), (b"a", b".txt"))
'''

# Generate expectations outside the candidate process. The repaired stdlib source
# is unavailable to a solver in the exercise tree.
CASES = ("", ".", "..", "...", "a.", "archive.tar.gz", ".config.json",
         "dir.name/file", "dir.name/.hidden", "dir.name/...suffix",
         "dir.name\\file", "C:\\dir.ext/file", "//host/share.dir/path",
         "p.q/.config.tgz", "x.y/file.txt.", "x/.a..b", "x\\.a.b", "雪/图.png")


def require(value, message):
    if not value:
        raise ValueError(message)


def source(name):
    return Path(sysconfig.get_path("stdlib")) / (name + ".py")


def seed(name, text):
    """Fail clearly if a future interpreter no longer matches the known source."""
    old, new = {
        "genericpath": ("dotIndex = p.rfind(extsep)", "dotIndex = p.find(extsep)"),
        "posixpath": ("extsep = b'.'", "extsep = b':'"),
        "ntpath": (r"genericpath._splitext(p, '\\', '/', '.')",
                   r"genericpath._splitext(p, '\\', None, '.')"),
    }[name]
    if text.count(old) == 0:
        old, new = old.replace("'", '"'), new.replace("'", '"')
    require(text.count(old) == 1, f"Unsupported CPython snapshot for {name}")
    return text.replace(old, new)


def snapshot(root, library):
    # Never follow symlinks or include installed packages or generated build settings.
    total = size = 0
    for folder, dirs, files in os.walk(library):
        base = Path(folder)
        dirs[:] = [d for d in dirs if d.isidentifier() and d != "__pycache__"
                   and not (base / d).is_symlink()
                   and (base != library or d in sys.stdlib_module_names or d == "test")]
        for filename in files:
            path = base / filename
            if path.is_symlink() or not path.is_file() or path.suffix != ".py":
                continue
            if base == library and path.stem not in sys.stdlib_module_names:
                continue
            data = path.read_bytes()
            out = root / "Lib" / path.relative_to(library)
            out.parent.mkdir(parents=True, exist_ok=True)
            if base == library and path.stem in MODULES:
                data = seed(path.stem, data.decode("utf-8")).encode("utf-8")
            out.write_bytes(data)
            total += 1
            size += len(data)
    license_file = library / "LICENSE.txt"
    if license_file.is_file() and not license_file.is_symlink():
        (root / "LICENSE.txt").write_bytes(license_file.read_bytes())
    require(all((root / "Lib" / (name + ".py")).is_file() for name in MODULES),
            "Incomplete CPython snapshot")
    return {"source_files": total, "source_bytes": size, "python": sys.version.split()[0]}


def run(root, *cmd, code=0):
    result = subprocess.run(cmd, cwd=root, env=ENV, text=True, capture_output=True, timeout=120)
    if result.returncode != code:
        raise ValueError(f"{Path(cmd[0]).name} exited {result.returncode}: "
                         + (result.stderr or result.stdout)[-500:])
    return result.stdout


class Trial:
    def __init__(self, root, plugin):
        require(not root.is_symlink(), "Fixture path must not be a symlink")
        self.root = root.resolve()
        self.plugin = plugin
        self.cli = [sys.executable, "-B", str(plugin.resolve() / "scripts/harness.py")]
        self.calls = []

    def task(self, *args, code=0):
        start = time.monotonic()
        raw = run(self.root, *self.cli, "--repo", str(self.root), "--task", "paths", *args, code=code)
        data = json.loads(raw)
        self.calls.append({"command": args[0], "seconds": round(time.monotonic() - start, 4),
                           "response_bytes": len(raw.encode()), "status": data.get("status")})
        return data

    def prepare(self):
        root = self.root
        root.mkdir(parents=True, exist_ok=False)
        metrics = snapshot(root, Path(sysconfig.get_path("stdlib")))
        require(metrics["source_files"] >= 500, "Need a full CPython source installation")
        (root / "TASK.md").write_text(TASK)
        (root / "test_public.py").write_text(PUBLIC)
        (root / ".gitignore").write_text("__pycache__/\n")
        run(root, "git", "init", "-q", "-b", "main")
        self.task("init", "--base", "main")
        cfg = root / ".harness/project.json"
        project = json.loads(cfg.read_text())
        project["checks"] = {"suite": {"proof": "runtime", "argv": [
            sys.executable, "-B", "-m", "unittest", "-v", "test_public", "test_regression"]}}
        project["stage_checks"] = {"review": ["suite"], "integration": ["suite"]}
        cfg.write_text(json.dumps(project, indent=2) + "\n")
        run(root, "git", "add", ".")
        run(root, "git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
            "-c", "commit.gpgsign=false", "commit", "-qm", "Seed CPython path regressions")
        tree = run(root, "git", "rev-parse", "HEAD^{tree}").strip()
        (root / ".git/paths-tree").write_text(tree)
        return dict(metrics, tree=tree, version=run(root, *self.cli, "--version").strip())

    def replay(self):
        metrics = self.prepare()
        root = self.root
        start = time.monotonic()
        self.calls.clear()
        folder = root / ".harness/runs/paths/artifacts"
        packet = self.task("start", "--goal", GOAL, "--next")
        folder.mkdir(exist_ok=True)
        doc = folder / "decision.md"
        doc.write_text(TASK)

        def report(name, **kwargs):
            path = folder / (name + ".json")
            path.write_text(json.dumps(dict(status="pass", summary=GOAL, artifacts=[str(doc)],
                                            findings=[], **kwargs)))
            return str(path)

        details = packet["result_template"]["details"]
        details.update(approach="Repair each local separator and final dot rule",
                       verification="Call local public functions and compare exact pairs",
                       feasibility={"assessment": "Pure local string operations", "risks": []})
        details["journey"].update(entry="Call splitext", terminal_outcome="Correct path and extension")
        details["journey"]["steps"][0].update(proof="runtime", outcome="Preserve original path")
        details["scenarios"][0].update(environment="CPython", procedure="Run path regression cases",
                                       oracle="Independent fixture examples", expected="Exact root and extension")
        details["tasks"]["core"] = [dict(id=name, summary=f"Restore {name} behavior",
                                         acceptance=["AC-1"], verification="Assert expected tuple")
                                    for name in MODULES]
        for area, item in details["engineering"].items():
            item.update(reason="Existing pure local operations with no change in workload or IO",
                        checks=["suite"] if area == "minimal_change" else [])
        packet = self.task("submit", "--result", report("intake", details=details), "--prepare")
        require(packet["action"]["kind"] == "implement_task", "Missing implementation packet")
        (root / "test_regression.py").write_text(REGRESSIONS)
        failures = []
        for step in (("genericpath",), ("ntpath", "posixpath")):
            red = self.task("verify", "--module", "core", code=1)
            require(red["status"] == "failed", "Expected actual failing check")
            state = self.task("status")
            require(state["current_stage"] == "implement" and state["diagnostics"]["blockers"],
                    "Lost interrupted verification")
            saved = json.loads((folder.parent / "state.json").read_text())["runs"][-1]
            output = Path(saved["stderr"]).read_text()
            failures.append(sorted(re.findall(r"^FAIL: (test_\w+) ", output, re.M)))
            require(failures[-1] == (["test_posix", "test_shared", "test_windows"]
                                    if len(failures) == 1 else ["test_posix", "test_windows"]),
                    "Interrupted checks failed for unexpected reasons")
            for name in step:
                (root / "Lib" / (name + ".py")).write_bytes(source(name).read_bytes())
        module = report("module", completed_tasks=list(MODULES), acceptance=["AC-1"])
        packet = self.task("submit-module", "core", "--result", module, "--verify-and-finish")
        for stage in ("review", "integration"):
            require(packet["stage"] == stage, "Unexpected stage " + str(packet.get("stage")))
            require(self.task("verify")["status"] == "passed", "Missing stage checks")
            packet = self.task("submit", "--result", report(stage), "--next")
        require(packet["status"] == "complete", "Workflow incomplete")
        elapsed = time.monotonic() - start
        return dict(metrics, **grade(root, self.plugin, expected_tree=metrics["tree"]), calls=self.calls, failures=failures,
                    elapsed_seconds=round(elapsed, 4),
                    response_bytes=sum(c["response_bytes"] for c in self.calls))


# Run the implementation in a separate interpreter so its module globals cannot
# affect the independent stdlib oracle. -ISB is import isolation, not a sandbox.
PROBE = '''
import inspect, json, sys
sys.path.insert(0, ".")
from test_public import posix, win, shared
class Path:
    def __init__(self, value):
        self.value = value
    def __fspath__(self):
        return self.value
results = []
for api in (posix, win):
    for text in json.loads(sys.argv[1]):
        for raw in (text, text.encode()):
            for arg in (raw, Path(raw)):
                pair = api.splitext(arg)
                results.append(repr(pair))
functions = (shared._splitext, posix.splitext, win.splitext)
signatures = [str(inspect.signature(fn)) for fn in functions]
try:
    args = dict(p="dir/file.txt", sep="/", altsep=None, extsep=".")
    pair = ("dir/file", ".txt")
    keywords = (shared._splitext(**args) == pair and
                all(api.splitext(p=args["p"]) == pair for api in (posix, win)))
except TypeError:
    keywords = False
print(json.dumps(dict(outputs=results, signatures=signatures, keywords=keywords)))
'''

CHECK = '''
import json, sys, unittest
sys.path.insert(0, ".")
class Result(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.passed = []
    def addSuccess(self, test):
        self.passed.append(test.id())
    def addSubTest(self, test, subtest, err):
        # Failures use subtest.id() with parameters. Require the same case to pass.
        super().addSubTest(test, subtest, err)
        if err is None:
            self.passed.append(subtest.id())
result = Result()
unittest.defaultTestLoader.loadTestsFromNames(["test_public", "test_regression"]).run(result)
print(json.dumps({"ok": result.wasSuccessful() and not result.skipped, "passed": result.passed,
                  "failed": [t.id() for t, _ in result.failures]}))
'''


def oracle():
    import genericpath
    import inspect
    import ntpath
    import posixpath
    functions = (genericpath._splitext, posixpath.splitext, ntpath.splitext)
    signatures = [str(inspect.signature(fn)) for fn in functions]
    outputs = [repr(api.splitext(value)) for api in (posixpath, ntpath) for text in CASES
               for value in (text, text.encode()) for _ in range(2)]
    return outputs, signatures


def check_sources(root):
    """Isolate each baseline, behavior and test run from earlier filesystem side effects."""
    expected, signatures = oracle()
    public = (root / "test_public.py").read_bytes()
    regression = (root / "test_regression.py").read_bytes()
    original = {name: seed(name, source(name).read_text()).encode() for name in MODULES}
    candidate = {name: (root / "Lib" / (name + ".py")).read_bytes() for name in MODULES}

    def execute(sources, code, *args):
        with tempfile.TemporaryDirectory(prefix="path-tests-") as folder:
            tmp = Path(folder)
            (tmp / "Lib").mkdir()
            (tmp / "test_public.py").write_bytes(public)
            if code == CHECK:
                (tmp / "test_regression.py").write_bytes(regression)
            for name, data in sources.items():
                (tmp / "Lib" / (name + ".py")).write_bytes(data)
            return json.loads(run(tmp, sys.executable, "-ISB", "-c", code, *args))

    before = execute(original, CHECK)
    probe = execute(candidate, PROBE, json.dumps(CASES))
    after = execute(candidate, CHECK)
    outputs = probe["outputs"]
    signatures_match = probe["signatures"] == signatures
    red_green = sorted(name for name in set(before["failed"]) & set(after["passed"])
                       if name.startswith("test_regression."))
    return {"matched": sum(a == b for a, b in zip(outputs, expected)), "total": len(expected),
            "regressions": red_green, "tests_pass": after["ok"], "signatures_match": signatures_match,
            "keyword_calls_pass": probe["keywords"],
            "behavior_pass": bool(outputs == expected and signatures_match and probe["keywords"]
                                  and red_green and after["ok"])}


def grade(directory, plugin=ROOT, expected_tree=None):
    root = directory.resolve()
    tree = (root / ".git/paths-tree").read_text()
    require(expected_tree and expected_tree == tree, "Unexpected input tree")
    require(run(root, "git", "rev-parse", "HEAD^{tree}").strip() == tree, "Baseline changed")
    paths = {"Lib/" + name + ".py" for name in MODULES} | {"test_regression.py"}
    changes = run(root, "git", "status", "--porcelain=v1", "--untracked-files=all", "-z")
    require(paths == {row[3:] for row in changes.split("\0") if row}, "Unexpected or missing changes")
    for path in paths | {"test_public.py"}:
        p = root / path
        require(p.is_file() and p.resolve() == p, f"Missing file or symlink: {path}")
    require((root / "test_public.py").read_text() == PUBLIC, "Public suite changed")
    state_path = root / ".harness/runs/paths/state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    stages = {k: v["status"] for k, v in state.get("stages", {}).items() if v["status"] != "skipped"}
    passed = [r["stage"] for r in state.get("runs", []) if r["status"] == "passed"
              and r["kind"] == "check" and r["name"] == "suite" and not r.get("reused_from")]
    required = {"intake", "plan", "implement", "review", "integration"}
    result = check_sources(root)
    status = Trial(root, plugin).task("status")["status"] if state else "missing"
    done = (status == "complete" and required <= stages.keys() and all(v == "done" for v in stages.values())
            and {"implement", "review", "integration"} <= set(passed))
    return dict(result, tree=tree, stages=stages, passed_checks=passed, workflow_status=status,
                workflow_complete=done,
                status="pass" if done and result["behavior_pass"] else "fail")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "grade", "replay"):
        sub = cmd.add_parser(name)
        if name != "replay":
            sub.add_argument("directory", type=Path)
        if name == "grade":
            sub.add_argument("--tree", required=True, help="Expected baseline tree from prepare")
        sub.add_argument("--plugin", type=Path, default=ROOT, help="Trusted unpacked Harness plugin")
    args = parser.parse_args()
    try:
        if args.command == "grade":
            data = grade(args.directory, args.plugin, args.tree)
        elif args.command == "prepare":
            data = {"status": "prepared", **Trial(args.directory, args.plugin).prepare()}
        else:
            with tempfile.TemporaryDirectory(prefix="paths-replay-") as base:
                data = Trial(Path(base) / "fixture", args.plugin).replay()
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        data = {"status": "fail", "reason": str(error)[:500]}
    print(json.dumps(data, ensure_ascii=False))
    return int(data["status"] == "fail")


if __name__ == "__main__":
    raise SystemExit(main())
