"""Exercise push destination verification against real, local bare repositories."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ADAPTER = Path(__file__).resolve().parents[1] / "adapters/git_push.py"


class PushDestinationTests(unittest.TestCase):
    def setUp(self):
        config = patch.dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        config.start()
        self.addCleanup(config.stop)
        self.temp = tempfile.TemporaryDirectory(prefix="push-destinations-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.git("init")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("checkout", "-b", "feature/push")
        self.git("commit", "--allow-empty", "-m", "Initial")
        self.old = self.git("rev-parse", "HEAD")
        self.fetch = self.bare("fetch.git")
        self.git("remote", "add", "fixture", str(self.fetch))
        self.git("push", "fixture", "HEAD:refs/heads/feature/push")
        self.git("commit", "--allow-empty", "-m", "Reviewed")
        self.head = self.git("rev-parse", "HEAD")
        self.request = self.root / "request.json"
        self.request.write_text(json.dumps({"stage": "push", "branch": "feature/push",
                                           "head": self.head, "repository": str(self.work)}))

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.work, check=True,
                              capture_output=True, text=True).stdout.strip()

    def bare(self, name):
        path = self.root / name
        self.git("init", "--bare", str(path))
        self.git("config", "core.hooksPath", str(path / "hooks"), cwd=path)
        return path

    def push(self):
        return subprocess.run([sys.executable, str(ADAPTER), "--remote", "fixture"],
                              env={**os.environ, "HARNESS_REQUEST": str(self.request)},
                              capture_output=True, text=True)

    def assert_head(self, path, head):
        self.assertEqual(self.git("rev-parse", "refs/heads/feature/push", cwd=path), head)

    def test_branch_advanced_after_review_does_not_change_remote(self):
        self.git("commit", "--allow-empty", "-m", "Unreviewed")
        result = self.push()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["status"], "fail")
        self.assert_head(self.fetch, self.old)

    def test_stale_mr_remote_head_blocks_even_a_fast_forward(self):
        self.git("push", "fixture", "HEAD:refs/heads/feature/push")
        self.git("commit", "--allow-empty", "-m", "Final reviewed delta")
        reviewed = self.git("rev-parse", "HEAD")
        request = json.loads(self.request.read_text())
        request.update(head=reviewed, expected_remote_head=self.old)
        self.request.write_text(json.dumps(request))

        result = self.push()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Remote source changed after MR review", json.loads(result.stdout)["summary"])
        self.assert_head(self.fetch, self.head)

        request["expected_remote_head"] = self.head
        self.request.write_text(json.dumps(request))
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_head(self.fetch, reviewed)

    def test_mr_remote_change_between_probe_and_push_is_rejected(self):
        self.git("commit", "--allow-empty", "-m", "Final delta")
        request = json.loads(self.request.read_text())
        request.update(head=self.git("rev-parse", "HEAD"), expected_remote_head=self.old)
        self.request.write_text(json.dumps(request))
        # Put the intermediate revision on the remote without moving the source ref.
        self.git("push", "fixture", f"{self.head}:refs/heads/intermediate")
        real_git = shutil.which("git")
        shim = self.root / "git"
        shim.write_text(f"#!{sys.executable}\nimport os, subprocess, sys\n"
                        f"real_git = {real_git!r}\n"
                        "if sys.argv[1] == 'push':\n"
                        f"    subprocess.run([real_git, '-C', {str(self.fetch)!r}, 'update-ref', "
                        f"'refs/heads/feature/push', {self.head!r}], check=True)\n"
                        "os.execv(real_git, [real_git, *sys.argv[1:]])\n")
        shim.chmod(0o755)
        with patch.dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"]):
            result = self.push()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("stale info", result.stderr)
        self.assert_head(self.fetch, self.head)

    def test_tag_named_after_reviewed_sha_cannot_redirect_push(self):
        self.git("commit", "--allow-empty", "-m", "Unreviewed")
        self.git("tag", self.head, "HEAD")
        self.git("update-ref", "refs/heads/feature/push", self.head)
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_head(self.fetch, self.head)

    def test_upstream_lock_does_not_turn_verified_push_into_failure(self):
        (self.work / ".git/config.lock").touch()
        result = self.push()
        self.assert_head(self.fetch, self.head)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        response = json.loads(result.stdout)
        self.assertEqual(response["status"], "pass")
        self.assertEqual(response["remote_head"], self.head)
        self.assertIn("upstream", response["summary"])

    def test_push_ignores_automatic_tags_and_sets_branch_upstream(self):
        self.git("config", "push.followTags", "true")
        self.git("config", "remote.fixture.fetch", "+refs/heads/*:refs/remotes/custom/*")
        self.git("tag", "-a", "unrelated", "-m", "Local tag")
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git("tag", cwd=self.fetch), "")
        self.assertEqual(self.git("rev-parse", "--symbolic-full-name", "@{u}"), "refs/remotes/custom/feature/push")

    def test_separate_push_url_is_verified_instead_of_fetch_url(self):
        destination = self.bare("push.git")
        self.git("remote", "set-url", "--push", "fixture", str(destination))
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["remote_head"], self.head)
        self.assert_head(destination, self.head)
        self.assert_head(self.fetch, self.old)

    def test_all_push_urls_receive_and_verify_the_reviewed_head(self):
        destinations = [self.bare("one.git"), self.bare("two.git")]
        for path in destinations:
            self.git("remote", "set-url", "--add", "--push", "fixture", str(path))
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for path in destinations:
            self.assert_head(path, self.head)
        self.assert_head(self.fetch, self.old)

    def test_mismatch_at_second_push_url_fails_even_when_first_matches(self):
        first, second = self.bare("one.git"), self.bare("two.git")
        for path in (first, second):
            self.git("remote", "set-url", "--add", "--push", "fixture", str(path))
        hook = second / "hooks/post-receive"
        hook.write_text(f"#!/bin/sh\ngit update-ref refs/heads/feature/push {self.old}\n")
        hook.chmod(0o755)
        result = self.push()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("does not match", json.loads(result.stdout)["summary"])
        self.assertEqual(json.loads(result.stdout)["status"], "unknown")
        self.assert_head(first, self.head)
        self.assert_head(second, self.old)

    def test_push_instead_of_rewrite_is_resolved_before_verification(self):
        destination = self.bare("rewritten.git")
        self.git("config", f"url.{destination}.pushInsteadOf", str(self.fetch))
        result = self.push()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_head(destination, self.head)
        self.assert_head(self.fetch, self.old)
