"""Run named workflow invariants using their owning executable assertions, without a model."""
import argparse
import json
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
GROUPS = json.loads((ROOT / "evals/workflows.json").read_text())


def load(groups):
    names = [name for group in groups for name in GROUPS[group]]
    original = sys.path[:]
    try:
        sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
        suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    finally:
        sys.path[:] = original
    actual = [case.id() for sub in suite for case in sub]
    if not names or actual != names or len(set(names)) != len(names):
        raise ValueError("Missing or duplicate workflow cases: " + str(set(names) - set(actual)))
    return suite


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", action="append", choices=sorted(GROUPS))
    groups = parser.parse_args().group or list(GROUPS)
    result = unittest.TextTestRunner(verbosity=2).run(load(groups))
    success = result.wasSuccessful() and not result.skipped
    print(json.dumps({"groups": groups, "ran": result.testsRun, "passed": success,
                      "failures": [t.id() for t, _ in result.errors + result.failures],
                      "skipped": [t.id() for t, _ in result.skipped]}))
    sys.exit(int(not success))
