"""Real adapter processes with a disposable gh double. No network, credentials or real PR."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


PLUGIN = Path(__file__).resolve().parents[1]
GH = r"""
import json, sys
from pathlib import Path
store = Path(__file__).parent / "provider.json"
db = json.loads(store.read_text())
args = sys.argv[1:]
assert args[0] == "pr" and args[args.index("--repo")+1] == "example/test"
pr = db["pr"]
if args[1] == "list":
    state = args[args.index("--state")+1]
    assert args[args.index("--head")+1] == "feature"
    print(json.dumps([pr] if pr and state in ("all",pr["state"].lower()) else []))
elif args[1] == "create":
    db["writes"] += 1
    db["pr"] = dict(number=42, url="https://example.invalid/example/test/pull/42", state="OPEN",
                    headRefOid="abc", isCrossRepository=False, headRefName="feature", baseRefName="main")
    store.write_text(json.dumps(db))
    if db.get("lost"):
        sys.exit("simulated connection loss after provider commit")
    print(db["pr"]["url"])
elif args[1] == "view":
    assert args[2] in ("42",pr["url"])
    print(json.dumps(pr))
else:
    raise AssertionError(args[:2])
"""


class DeliveryLab(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "python3").symlink_to(sys.executable)
        gh = self.root / "gh"
        gh.write_text("#!/usr/bin/env python3\n" + GH)
        gh.chmod(0o700)
        self.file = self.root / "provider.json"
        self.file.write_text(json.dumps({"writes": 0, "pr": None}))
        (self.root / "body").write_text("Local adapter fixture")
        self.request = self.root / "request.json"

    def update(self, **changes):
        db = json.loads(self.file.read_text())
        db["pr"].update(changes)
        self.file.write_text(json.dumps(db))

    def request_adapter(self, stage, prior=None):
        self.request.write_text(json.dumps({"stage": stage, "head": "abc", "branch": "feature",
                                            "prior_results": [prior] if prior else []}))
        # Never allow a fallback to an installed gh executable.
        env = {"PATH": str(self.root), "HARNESS_REQUEST": str(self.request)}
        result = subprocess.run([sys.executable, "-B", str(PLUGIN / "adapters/github.py"), "--repo", "example/test",
                                 "--base", "main", "--title-file", "body", "--body-file", "body"],
                                cwd=self.root, env=env, timeout=12, capture_output=True, text=True)
        data = json.loads(result.stdout)
        self.assertEqual(result.returncode == 0, data["status"] in ("pass", "pending"))
        return data

    def test_lost_reply_and_closed_or_merged_pr_never_duplicate_remote_write(self):
        self.file.write_text(json.dumps({"writes": 0, "lost": True, "pr": None}))
        self.assertEqual(self.request_adapter("pr")["status"], "unknown")
        self.update(state="CLOSED")
        self.assertEqual(self.request_adapter("pr")["status"], "fail")
        self.update(state="MERGED")
        rc = self.request_adapter("pr")
        self.assertEqual((rc["status"], rc["external_id"]), ("pass", "42"))
        self.assertEqual(json.loads(self.file.read_text())["writes"], 1)

    def test_monitor_observes_ci_retry_closure_retarget_and_merge(self):
        prior = self.request_adapter("pr")
        self.assertEqual(prior["status"], "pass")
        self.update(headRefOid="new", baseRefName="other")
        self.assertEqual(self.request_adapter("pr")["status"], "fail")
        self.update(headRefOid="abc", baseRefName="main")
        for conclusion in ("FAILURE", "SUCCESS"):
            self.update(statusCheckRollup=[{"conclusion": conclusion}])
            view = self.request_adapter("monitor", prior)
            self.assertEqual((view["status"], view["signals"]["statusCheckRollup"][0]["conclusion"]),
                             ("pending", conclusion))
        self.update(state="CLOSED")
        self.assertEqual(self.request_adapter("monitor", prior)["state"], "closed")
        self.update(state="MERGED", baseRefName="other")
        self.assertEqual(self.request_adapter("monitor", prior)["status"], "fail")
        self.update(baseRefName="main")
        self.assertEqual(self.request_adapter("monitor", prior)["status"], "pass")
        self.assertEqual(json.loads(self.file.read_text())["writes"], 1)
