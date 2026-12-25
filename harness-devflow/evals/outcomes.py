"""Prepare isolated coding exercises and grade observable behavior from outside the checkout."""
import argparse
import json
from pathlib import Path
import subprocess
import sys


# A green smoke case, then independent boundary cases. Keep expected outputs outside the task.
TASKS = {
    "quota": (
        "Allow a nonnegative upload when used + size is exactly the limit. Reject overages and negative sizes.",
        "return size >= 0 and used + size < limit", "used, size, limit",
        [([3, 4, 10], True), ([7, 3, 10], True), ([7, 4, 10], False),
         ([0, 0, 0], True), ([10, -1, 10], False)]),
    "device-refresh": (
        "Refresh every device independently. A timeout (null) or absent reply preserves the cached value. "
        "Respect false and continue past unchanged values.",
        "for key, value in replies.items():\n    if cache.get(key) == value:\n        break\n"
        "    cache[key] = bool(value)\nreturn cache", "cache, replies",
        [([{"a": False}, {"a": True}], {"a": True}),
         ([{"a": True}, {"a": None}], {"a": True}),
         ([{"a": True}, {"a": True, "b": False}], {"a": True, "b": False}),
         ([{"a": False, "b": True}, {"b": False, "c": None}], {"a": False, "b": False}),
         ([{}, {"a": None, "b": True}], {"b": True})]),
    "cursor": (
        "IDs arrive sorted and unique. Return at most limit IDs strictly after the cursor. A null cursor starts "
        "at the beginning. Limit is nonnegative. A deleted cursor is still a valid lower bound.",
        "start = ids.index(cursor) + 1 if cursor in ids else 0\nreturn ids[start:start + limit]",
        "ids, cursor, limit",
        [([[2, 4, 6], 2, 1], [4]), ([[2, 4, 6], 3, 1], [4]), ([[1], 5, 2], []),
         ([[0, 2], None, 2], [0, 2]), ([[1, 3], 0, 0], [])]),
    "retry": (
        "Produce a retry schedule in seconds. Use initial * 2**i for zero-based attempt i, capped at maximum. "
        "An explicit nonnegative retry_after replaces only the first delay and is also capped.",
        "return [min(maximum, retry_after or initial * 2 ** i) for i in range(count)]",
        "count, initial, maximum, retry_after",
        [([2, 2, 10, None], [2, 4]), ([3, 2, 5, 0], [0, 4, 5]),
         ([3, 1, 5, 8], [5, 2, 4]), ([0, 1, 3, 2], []), ([2, 1, 2, 1], [1, 2])]),
    "search": (
        "Match a query as a case-insensitive substring after Unicode NFC normalization and full case folding. "
        "Keep original spelling, order and duplicates. Empty query returns all.",
        "return [v for v in items if query.lower() in v.lower()]", "items, query",
        [([["A", "B"], "a"], ["A"]), ([["Café", "Cafe\u0301"], "É"], ["Café", "Cafe\u0301"]),
         ([["Straße", "SS"], "ss"], ["Straße", "SS"]), ([["A", "A", "B"], ""], ["A", "A", "B"]),
         ([["Σ", "ς", "σ"], "σ"], ["Σ", "ς", "σ"])]),
    "revision": (
        "Apply only strictly newer per-key revisions. Keep tombstone records (value null) and never replace an "
        "equal revision. Records are [revision, value].",
        "for key, record in events:\n    state[key] = record\nreturn state", "state, events",
        [([{}, [["a", [1, "x"]]]], {"a": [1, "x"]}),
         ([{"a": [2, None]}, [["a", [1, "x"]]]], {"a": [2, None]}),
         ([{}, [["a", [0, "x"]], ["a", [0, "y"]]]], {"a": [0, "x"]}),
         ([{"a": [3, 2]}, [["a", [4, None]], ["b", [0, False]]]], {"a": [4, None], "b": [0, False]}),
         ([{}, []], {})]),
    "redact": (
        "Replace every value under a key equal to token or password (case insensitive) with [hidden]. "
        "Handle nested lists and objects. Preserve unrelated keys, types and scalar values.",
        'return {k: "[hidden]" if k == "token" else v for k, v in obj.items()}', "obj",
        [([{"token": "x"}], {"token": "[hidden]"}), ([{"Password": 0}], {"Password": "[hidden]"}),
         ([[{"TOKEN": "x"}, None]], [{"TOKEN": "[hidden]"}, None]),
         ([{"token_count": 1, "a": {"password": None}}], {"token_count": 1, "a": {"password": "[hidden]"}}),
         (["token"], "token")]),
    "unique": (
        "Return each distinct nonempty trimmed line once in first-seen order. Keep case and Unicode. "
        "Recognize all Python splitlines boundaries.",
        "return sorted(set(line.strip() for line in text.splitlines() if line.strip()))", "text",
        [(["A\nB"], ["A", "B"]), ([" B \r\nA\nB"], ["B", "A"]), ([" \n"], []),
         (["中文\u2028OK\n中文"], ["中文", "OK"]), (["z\nZ\nz"], ["z", "Z"])]),
    "money": (
        "Convert a decimal amount supplied as a string to integer cents. Use decimal half-up rounding, "
        "including negative ties. Inputs have at most 15 digits.",
        "return round(float(amount) * 100)", "amount",
        [(["2.50"], 250), (["1.005"], 101), (["-0.005"], -1), (["3.0049"], 300), (["0"], 0)]),
    "intervals": (
        "Merge overlapping half-open intervals. Keep touching intervals separate. Drop empty intervals, sort "
        "by left endpoint and preserve negative bounds. Input pairs have start <= end.",
        "merged = []\nfor a, b in sorted(ranges):\n    if merged and a <= merged[-1][1]:\n"
        "        merged[-1][1] = b\n    else:\n        merged.append([a, b])\nreturn merged", "ranges",
        [([[[1, 4], [3, 8]]], [[1, 8]]), ([[[3, 4], [1, 3]]], [[1, 3], [3, 4]]),
         ([[[1, 8], [3, 5], [9, 9]]], [[1, 8]]), ([[]], []), ([[[-2, 0], [-3, -1]]], [[-3, 0]])]),
}


def prepare(name, directory):
    prompt, source, args, samples = TASKS[name]
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "service.py").write_text(f"def solve({args}):\n    " + source.replace("\n", "\n    ") + "\n")
    (directory / "TASK.md").write_text(
        f"# {name}\n\n{prompt}\n\nKeep solve's signature. Add regression tests. Run python3 -m unittest.\n")
    inputs, expected = samples[0]
    (directory / "test_service.py").write_text(
        "import unittest\nfrom service import solve\n\n\nclass Smoke(unittest.TestCase):\n"
        f"    def test_existing_behavior(self):\n        self.assertEqual(solve(*{inputs!r}), {expected!r})\n")


# This intentionally executes candidate code. Use only with trusted disposable checkouts.
DRIVER = """
import json, runpy, sys
solve = runpy.run_path('service.py')['solve']
for args in json.load(sys.stdin):
    print(json.dumps(solve(*args), sort_keys=True, allow_nan=False))
"""


def grade(name, directory):
    samples = TASKS[name][3]
    expected = [json.dumps(value, sort_keys=True) for _, value in samples]
    try:
        result = subprocess.run([sys.executable, "-IB", "-c", DRIVER], cwd=directory,
                                input=json.dumps([args for args, _ in samples]), capture_output=True,
                                text=True, timeout=10)
    except subprocess.TimeoutExpired:
        return {"task": name, "status": "timeout"}
    values = result.stdout.splitlines()
    matched = [i for i, (value, goal) in enumerate(zip(values, expected)) if value == goal]
    ok = not result.returncode and values == expected
    return {"task": name, "status": "pass" if ok else "fail", "matched": matched,
            "total": len(samples), "exit_code": result.returncode}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["prepare", "grade"])
    cli.add_argument("task", choices=sorted(TASKS))
    cli.add_argument("directory", type=Path)
    args = cli.parse_args()
    if args.action == "prepare":
        prepare(args.task, args.directory)
    else:
        result = grade(args.task, args.directory)
        print(json.dumps(result))
        sys.exit(int(result["status"] != "pass"))
