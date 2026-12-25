"""Only the host knows the actual decision. Detect conflicting notes without dropping clear scope."""
import unittest

from harness.consent import release_decision
from harness.model import HarnessError


class ConsentTextTests(unittest.TestCase):
    def check(self, note, execute):
        expected = {"action": "deploy" if execute else "release", "binding": "test-only",
                    "status": "pending", "actor": "", "source": "",
                    "deployment": {"target": "billing", "version": "v1", "environment": "staging"}}
        decision = dict(expected, status="approved", actor="test-user", source="test-message")
        release_decision(note, decision=decision, expected=expected, execute=execute)

    def test_subsecond_deadline_uses_actual_clock_precision(self):
        from unittest.mock import patch
        from datetime import datetime, timezone
        from harness.consent import check_expiry, decision_time
        with patch("harness.consent.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2030, 1, 1, 0, 0, 0, 900000, tzinfo=timezone.utc)
            self.assertEqual(decision_time(), "2030-01-01T00:00:00.900000+00:00")
            with self.assertRaisesRegex(HarnessError, "expired"):
                check_expiry({"expires_at": "2030-01-01T00:00:00.100Z"})

    def test_restriction_on_a_separate_action_preserves_valid_consent(self):
        for note, execute in (("同意发布方案，暂不部署", False), ("Approve the release only", False),
                              ("Only deploy billing v1 to staging", True), ("只部署到暂存环境", True),
                              ("Deploy billing v1 to staging only", True)):
            with self.subTest(note=note):
                self.check(note, execute)

    def test_declined_or_mismatched_requests_still_block_approved_template(self):
        for note, execute in (("I decline to approve this release", False),
                              ("暂停部署", True), ("若成功则部署", True), ("Approve push", False),
                              ("同意推送", False), ("Deploy when green", True), ("Hold deployment", True),
                              ("I decline to deploy", True), ("Only deploy billing v2 to staging", True),
                              ("Approve the release only", True), ("Deploy billing v1 to prod only", True),
                              ("同意发布方案，暂不部署", True), ("只有检查通过才部署", True)):
            with self.subTest(note=note), self.assertRaises(HarnessError):
                self.check(note, execute)
