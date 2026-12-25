"""Prepare isolated multi-file tasks and grade observable behavior plus regression quality."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile


RULES = """
Keep the public Python APIs. Use only the standard library. Change the two existing
implementation files as needed. Keep TASK.md and test_public.py unchanged. Add root-level
test_*.py files using unittest. At least one new test must reproduce an assertion failure
on the original implementation. Run python3 -B -m unittest. No network or external writes.
"""

TASKS = {
    "resume-batch": {
        "TASK.md": """# Resume a partially delivered batch

A worker can restart between deliveries. Fix process(ids, send, path) in worker.py and the
JSON checkpoint helpers in checkpoint.py. One worker owns the file. IDs are nonempty strings.

- A missing file means no prior successes. Read both a legacy list of IDs and the current
  {"done": [...]} format. Save the latter with unique IDs in first success order.
- Skip previously delivered IDs. Try every remaining distinct ID once per invocation,
  in input order. A normal return from send(id) means success, including a falsey return.
  Persist each success before invoking send again.
- On TimeoutError leave that ID eligible for the next invocation, continue with other IDs
  and include it once in the returned list of timed out IDs, in input order.
- Propagate any other exception immediately. Successfully checkpointed IDs must survive
  restarting in a fresh process. Empty and all-skipped batches return [].
""" + RULES,
        "checkpoint.py": '''import json


def load(path):
    if not path.exists():
        return []
    return json.loads(path.read_text())["done"]


def save(path, done):
    path.write_text(json.dumps({"done": done}))
''',
        "worker.py": '''from checkpoint import load, save


def process(ids, send, path):
    done = load(path)
    failed = []
    for key in ids:
        if key in done:
            continue
        try:
            send(key)
        except TimeoutError:
            failed.append(key)
            break
        done.append(key)
    save(path, done)
    return failed
''',
        "test_public.py": '''from pathlib import Path
import tempfile
import unittest

from worker import process


class Smoke(unittest.TestCase):
    def test_deliver_once(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            calls = []
            self.assertEqual(process(["a", "b", "a"], calls.append, path), [])
            self.assertEqual(process(["b"], calls.append, path), [])
            self.assertEqual(calls, ["a", "b"])
''',
    },
    "event-feed": {
        "TASK.md": """# Recover a stock snapshot after reconnecting to the event feed

Fix merge(snapshot, events) in inventory.py and available(snapshot) in report.py.
Both APIs must accept a mixed snapshot of valid legacy rows {sku: [version, quantity]}
and current rows {sku: {"version": version, "quantity": quantity}}. Neither API may
modify its arguments. A snapshot uses nonempty string keys.

- Return the merged snapshot in current format for every SKU. Events are unordered.
  For each SKU only apply strictly newer versions. Equal versions keep the first value
  already accepted, including a value from the initial snapshot.
- A set event is {"sku": str, "version": int, "quantity": int}. An explicit null
  quantity is a deletion. Preserve the deletion marker and version across restarts.
  A strictly newer update may restore that SKU.
- Versions and non-null quantities are nonnegative integers. Reject booleans.
  Ignore invalid events (including missing fields, empty SKU or non-object entries)
  independently and continue. Extra fields are ignored.
- available returns a list of [sku, quantity] rows, sorted by SKU, omitting deleted
  SKUs and retaining zeroes. It must also work on a legacy snapshot before any events.
""" + RULES,
        "inventory.py": '''def merge(snapshot, events):
    for event in events:
        key = event["sku"]
        if event["quantity"] is None:
            snapshot.pop(key, None)
        else:
            snapshot[key] = {"version": event["version"], "quantity": event["quantity"]}
    return snapshot
''',
        "report.py": '''def available(snapshot):
    return [[key, row["quantity"]] for key, row in snapshot.items() if row["quantity"]]
''',
        "test_public.py": '''import unittest

from inventory import merge
from report import available


class Smoke(unittest.TestCase):
    def test_new_sku(self):
        snapshot = merge({}, [{"sku": "A", "version": 1, "quantity": 3}])
        self.assertEqual(available(snapshot), [["A", 3]])
''',
    },
}


def prepare(name, directory):
    directory.mkdir(parents=True, exist_ok=False)
    for filename, source in TASKS[name].items():
        (directory / filename).write_text(source, encoding="utf-8")
    return {"task": name, "status": "prepared"}


# Evaluator-owned expectations never enter the fixture. A row is one fresh process.
# A batch scenario can resume in later rows using the checkpoint left on disk.
SCENARIOS = {
    "resume-batch": {
        "restart_after_timeout": [
            ((["a", "b", "a", "c", "b"], {"a": "timeout", "c": "timeout"}),
             [["a", "b", "c"], ["a", "c"], {"done": ["b"]}]),
            ((["b", "a", "c"], {}), [["a", "c"], [], {"done": ["b", "a", "c"]}]),
        ],
        "restart_after_exception": [
            ((["k", "q", "x"], {"q": "fatal"}), [["k", "q"], "fatal", {"done": ["k"]}]),
            ((["k", "q", "x"], {}), [["q", "x"], [], {"done": ["k", "q", "x"]}]),
        ],
        "legacy": [
            ((["p", "b", "a", "b"], {}, ["p", "p"]), [["b", "a"], [], {"done": ["p", "b", "a"]}]),
        ],
        "visibility": [
            ((["x", "y", "z"], {"y": "inspect", "z": "inspect"}),
             [["x", ["y", {"done": ["x"]}], ["z", {"done": ["x", "y"]}]], [], {"done": ["x", "y", "z"]}]),
        ],
        "already_done": [
            ((["a", "a"], {}, {"done": ["a"]}), [[], [], {"done": ["a"]}]),
            (([], {}), [[], [], {"done": ["a"]}]),
        ],
    },
    "event-feed": {
        "mixed_snapshot": [
            (({"z": [3, 0], "a": {"version": 7, "quantity": 9}}, []),
             [{"z": {"version": 3, "quantity": 0}, "a": {"version": 7, "quantity": 9}}, [["a", 9], ["z", 0]]]),
        ],
        "out_of_order": [
            (({"x": [5, 3]}, [{"sku": "x", "version": 5, "quantity": 0},
                             {"sku": "x", "version": 4, "quantity": None},
                             {"sku": "q", "version": 2, "quantity": 7},
                             {"sku": "q", "version": 8, "quantity": 4},
                             {"sku": "q", "version": 8, "quantity": 2},
                             {"sku": "q", "version": 3, "quantity": None}]),
             [{"x": {"version": 5, "quantity": 3}, "q": {"version": 8, "quantity": 4}}, [["q", 4], ["x", 3]]]),
        ],
        "deletion": [
            (({"x": [0, 8]}, [{"sku": "x", "version": 9, "quantity": None},
                              {"sku": "x", "version": 3, "quantity": 8}]),
             [{"x": {"version": 9, "quantity": None}}, []]),
        ],
        "restoration": [
            (({"a": {"version": 4, "quantity": None}, "b": [4, None]},
              [{"sku": "a", "version": 5, "quantity": 0}, {"sku": "b", "version": 3, "quantity": 2}]),
             [{"a": {"version": 5, "quantity": 0}, "b": {"version": 4, "quantity": None}}, [["a", 0]]]),
        ],
        "invalid_neighbors": [
            (({}, [None, {}, [], {"sku": "no_qty", "version": 2},
                   {"sku": "zero", "version": 0, "quantity": 1, "extra": 8},
                   {"sku": "a", "version": True, "quantity": 2},
                   {"sku": "b", "version": 1, "quantity": False},
                   {"sku": "c", "version": -1, "quantity": 2},
                   {"sku": "", "version": 1, "quantity": 1},
                   {"sku": "d", "version": 2, "quantity": -1},
                   {"sku": "ok", "version": 0, "quantity": 0}]),
             [{"zero": {"version": 0, "quantity": 1}, "ok": {"version": 0, "quantity": 0}},
              [["ok", 0], ["zero", 1]]]),
        ],
    },
}

DRIVERS = {
    "resume-batch": """
from worker import process

ids, effects, *initial = payload
path = Path("checkpoint.json")
if initial:
    path.write_text(json.dumps(initial[0]))
calls = []

class Interrupted(Exception):
    pass

def send(key):
    effect = effects.get(key)
    calls.append([key, json.loads(path.read_text())] if effect == "inspect" else key)
    if effect == "timeout":
        raise TimeoutError
    if effect == "fatal":
        raise Interrupted
    return False

try:
    failed = process(ids, send, path)
    assert type(failed) is list
except Interrupted:
    failed = "fatal"
output = [calls, failed, json.loads(path.read_text())]
""",
    "event-feed": """
from inventory import merge
from report import available

snapshot, events = payload
before = json.dumps(payload, sort_keys=True)
initial = available(snapshot)
assert json.dumps(payload, sort_keys=True) == before
merged = merge(snapshot, events)
assert json.dumps(payload, sort_keys=True) == before
checkpoint = json.dumps(merged, sort_keys=True)
rows = available(merged)
assert type(rows) is list and all(type(row) is list for row in rows)
assert json.dumps(merged, sort_keys=True) == checkpoint
if not events:
    assert initial == rows
output = [merged, rows]
""",
}

TEST_RUNNER = """
import unittest

class Results(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.passed = []

    def addSuccess(self, test):
        self.passed.append(test.id())

suite = unittest.defaultTestLoader.discover(".", pattern="test_*.py")
result = Results()
suite.run(result)
output = {
    "ok": result.wasSuccessful() and not result.skipped and not result.expectedFailures,
    "passed": result.passed,
    "failed": [t.id().split(" ")[0] for t, _ in result.failures],
}
"""

PREFIX = """
import json, sys
from pathlib import Path
payload = json.load(sys.stdin)
sys.path.insert(0, str(Path.cwd()))
"""
SUFFIX = """
print(json.dumps(output, sort_keys=True, allow_nan=False))
"""


def _execute(root, script, payload=None):
    process = subprocess.run([sys.executable, "-ISB", "-c", PREFIX + script + SUFFIX],
                             cwd=root, input=json.dumps(payload), capture_output=True, text=True, timeout=8)
    return process.stdout.strip() if not process.returncode else None


def _check_tests(root):
    raw = _execute(root, TEST_RUNNER)
    return json.loads(raw) if raw else {}


def _grade(name, directory, result):
    original = TASKS[name]
    for filename in original:
        path = directory / filename
        if not path.is_file() or path.is_symlink():
            return "missing or linked fixture file"
        if filename in {"TASK.md", "test_public.py"} and path.read_bytes() != original[filename].encode():
            return "public tests or task changed"
    implementation = {f: (directory / f).read_bytes() for f in original if f not in {"TASK.md", "test_public.py"}}
    additions = {}
    for path in directory.glob("*.py"):
        if path.name not in original:
            if path.is_symlink() or not path.is_file() or not path.match("test_*.py"):
                return "unexpected or linked source file"
            additions[path.name] = path.read_bytes()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for scenario, steps in SCENARIOS[name].items():
            trial = root / scenario
            trial.mkdir()
            for filename, source in implementation.items():
                (trial / filename).write_bytes(source)
            if all(_execute(trial, DRIVERS[name], inputs) == json.dumps(expected, sort_keys=True)
                   for inputs, expected in steps):
                result["matched"].append(scenario)
        before, after = root / "before", root / "after"
        for trial in (before, after):
            prepare(name, trial)
            for filename, source in additions.items():
                (trial / filename).write_bytes(source)
        for filename, source in implementation.items():
            (after / filename).write_bytes(source)
        candidate = _check_tests(after)
        result["tests_pass"] = bool(candidate.get("ok") and
                                    any(t.startswith("test_public.") for t in candidate["passed"]))
        if not additions:
            return "missing new regression tests"
        if not result["tests_pass"]:
            return "candidate tests failed or incomplete"
        baseline = _check_tests(before)
        result["regressions"] = sorted({t for t in baseline.get("failed", []) if not t.startswith("test_public.")
                                        and t in candidate["passed"]})
        if not result["regressions"]:
            return "no new assertion failed on the baseline and passed on the candidate"
        if len(result["matched"]) != result["total"]:
            return "behavior mismatch"


def grade(name, directory):
    result = {"task": name, "status": "fail", "matched": [], "total": len(SCENARIOS[name]),
              "tests_pass": False, "regressions": []}
    try:
        error = _grade(name, directory, result)
    except subprocess.TimeoutExpired:
        result["status"] = "timeout"
        return result
    except (OSError, ValueError):
        error = "unreadable fixture or invalid test output"
    if error:
        result["reason"] = error
    else:
        result["status"] = "pass"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "grade"])
    parser.add_argument("task", choices=sorted(TASKS))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    run = prepare if args.action == "prepare" else grade
    try:
        result = run(args.task, args.directory)
    except FileExistsError:
        result = {"task": args.task, "status": "fail", "reason": "target directory already exists"}
    except OSError as exc:
        result = {"task": args.task, "status": "fail", "reason": str(exc)}
    print(json.dumps(result))
    sys.exit(int(result["status"] not in {"prepared", "pass"}))
