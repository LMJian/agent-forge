"""Offline handoff evaluations. Real local ledger and CLI, synthetic external responses only."""
import copy
import json
import unittest

from test_run_state import LedgerFixture
import test_workflow
import run_state as state
from check_artifacts import validate
from record_validation import assess
from workflow import apply_updates, check_receipt, collection_coverage, delivery_checks, operation, WRITES


class ResumePaths(LedgerFixture):
    def command(self, *args):
        result = self.invoke(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_stopped_reader_resume_real_cli_and_finish_the_question(self):
        interrupted = state.prepare(self.root, self.run, self.request, probe=True)
        self.save()
        def snapshot():
            return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.rglob("*") if p.is_file()}
        before = snapshot()
        status = self.command("status")
        self.assertEqual(before, snapshot())
        self.assertEqual(status["pending_calls"], [interrupted["call_id"]])
        self.assertEqual("collection", status["active_phase"])
        self.command("close-read", "--call-id", interrupted["call_id"], "--reason", "reader stopped before launch")
        self.run = json.loads((self.root / "run.json").read_text())
        self.assertEqual("interrupted", self.run["calls"][0]["outcome"])
        with self.assertRaisesRegex(ValueError, "unverified"):
            state.prepare(self.root, self.run, self.request)
        self.fact()
        self.report()
        result = assess(self.root, self.run, self.evidence, validate)
        self.assertEqual({"reserved": 2, "sealed": 1, "pending": 0, "interrupted": 1}, result["call_counts"])
        self.assertTrue(result["delivery_complete"], result)
        self.assertNotIn("exit_code", self.run["calls"][0])

    def test_cannot_close_a_nonempty_capture_or_exhausted_budget_by_omission(self):
        self.run["limits"]["collection"]["calls"] = 1
        read = state.prepare(self.root, self.run, self.request, probe=True)
        with self.assertRaisesRegex(ValueError, "reason"):
            state.close_read(self.root, self.run, read["call_id"], "")
        (self.root / read["capture_stderr"]).write_text("diagnostic")
        with self.assertRaisesRegex(ValueError, "capture"):
            state.close_read(self.root, self.run, read["call_id"], "cancelled")
        self.complete(read, code=1, err="diagnostic")
        with self.assertRaisesRegex(ValueError, "budget"):
            state.prepare(self.root, self.run, self.request, probe=True)

    def test_status_previews_a_batch_but_stale_or_foreign_journal_cannot_drop_a_call(self):
        self.save()
        journal = self.root / ".ledger-transaction.json"
        candidate = copy.deepcopy(self.run)
        candidate["pending_leads"] = ["revisit date"]
        state.save(journal, {"run": candidate, "evidence": self.evidence})
        self.assertTrue(self.command("status")["batch_recovery_pending"])
        self.assertTrue(journal.exists())
        self.command("clock", "--clock-action", "pause", "--reason", "offline")
        self.assertFalse(journal.exists())
        self.assertEqual(json.loads((self.root / "run.json").read_text())["pending_leads"], ["revisit date"])
        self.probe()
        self.save()
        for stale in (candidate, dict(self.run, run_id="another-task")):
            state.save(journal, {"run": stale, "evidence": self.evidence})
            result = self.invoke("clock", "--clock-action", "pause", "--reason", "pause")
            self.assertNotEqual(0, result.returncode)
            self.assertIn("earlier ledger", result.stderr)
            self.assertEqual(json.loads((self.root / "run.json").read_text()), self.run)

    def test_legacy_metadata_restores_real_pagination_and_rejects_tampered_captures(self):
        req = {**self.request, "argv": ["lark-cli", "im", "+messages-search", "--query", "Handoff", "--as", "user"]}
        first = state.prepare(self.root, self.run, req, probe=True)
        self.complete(first, {"ok": True, "identity": "user",
                              "data": {"items": [{"text": "draft"}], "has_more": True, "page_token": "p2"}})
        row = {"status": "examined", "call_ids": [first["call_id"]], "reason": "messages"}
        self.run["coverage"] = {"messages": row}
        self.run["calls"][0]["response_summary"] = {"ok": True, "identity": "user"}
        self.save()
        with state.ledger(self.root) as run:
            self.assertEqual(["messages"], collection_coverage(run)["gaps"])
            self.run = run
            page = state.prepare(self.root, run, dict(req, argv=req["argv"] + ["--page-token=p2"]))
            self.complete(page, {"ok": True, "identity": "user",
                                 "data": {"items": [{"text": "approved"}], "has_more": False}})
            run["coverage"]["messages"]["call_ids"].append(page["call_id"])
        run = json.loads((self.root / "run.json").read_text())
        self.assertTrue(collection_coverage(run)["complete"])
        self.assertTrue(assess(self.root, run, self.evidence, validate)["artifacts_valid"])
        run["calls"][0]["response_summary"] = {}
        state.save(self.root / "run.json", run)
        (self.root / run["calls"][0]["stdout"]["path"]).write_text("{}")
        with self.assertRaisesRegex(ValueError, "receipt hash changed"):
            with state.ledger(self.root):
                self.fail("unverified metadata was accepted")

    def test_pagination_conflict_and_profile_alias_cannot_hide_a_gap(self):
        first = state.prepare(self.root, self.run, self.request, probe=True)
        self.complete(first, {"ok": True, "identity": "user", "has_more": True,
                              "data": {"document": {"content": "excerpt"}, "has_more": False,
                                       "next_page_token": "p2"}})
        self.run["coverage"]["documents"] = {"status": "examined", "call_ids": [first["call_id"]], "reason": "doc"}
        self.assertFalse(collection_coverage(self.run)["complete"])
        for flags in (["--page-token=p1", "--page-token", "p2"], ["--profile=other"], ["--page-token"]):
            with self.assertRaisesRegex(ValueError, "page token"):
                state.prepare(self.root, self.run, dict(self.request, argv=self.request["argv"] + flags))
        other = copy.deepcopy(self.request)
        other["execution_context"]["profile"] = "other"
        other["argv"].append("--profile=other")
        with self.assertRaisesRegex(ValueError, "unverified"):
            state.prepare(self.root, self.run, other)
        self.complete(state.prepare(self.root, self.run, other, probe=True))
        self.assertEqual([], validate(self.run, self.evidence))

    def test_repeated_cursor_is_not_progress_even_if_a_later_retry_returns_a_tail(self):
        request = {**self.request, "argv": ["lark-cli", "im", "+messages-search", "--query", "slow", "--as", "user"]}
        ids = []
        for index, more in enumerate((True, True, False)):
            argv = request["argv"] + (["--page-token", "same"] if index else [])
            reservation = state.prepare(self.root, self.run, dict(request, argv=argv), probe=index == 0)
            self.complete(reservation, {"ok": True, "identity": "user",
                          "data": {"items": [], "has_more": more, "page_token": "same" if more else ""}})
            ids.append(reservation["call_id"])
        self.run["coverage"]["messages"] = dict(status="examined", reason="all pages", call_ids=ids)
        self.assertFalse(collection_coverage(self.run)["complete"])

    def message_page(self, current, data, *, query="handoff", **envelope):
        argv = ["lark-cli", "im", "+messages-search", "--query", query, "--as", "user"]
        if current:
            argv.extend(["--page-token", current])
        reserved = state.prepare(self.root, self.run, dict(self.request, argv=argv), probe=not self.run["calls"])
        result = self.complete(reserved, dict(ok=True, identity="user", data=dict(items=[], **data), **envelope))
        row = self.run["coverage"].setdefault("messages", dict(status="examined", call_ids=[], reason="messages"))
        row["call_ids"].append(reserved["call_id"])
        return result

    def test_explicit_continuation_beats_echo_and_only_exact_legacy_cursor_is_migrated(self):
        self.message_page(None, dict(next_page_token="p2"))
        result = self.message_page("p2", dict(has_more=True, page_token="p2"), next_page_token="p3")
        self.assertEqual("p3", result["next_page_token"])
        self.message_page("p3", dict(has_more=False))
        self.assertTrue(collection_coverage(self.run)["complete"])
        summary = self.run["calls"][1]["response_summary"]
        summary.pop("cursor_version")
        summary["next_page_token"] = "p2"  # Old reader selected data.page_token.
        self.save()
        with state.ledger(self.root) as restored:
            self.assertTrue(collection_coverage(restored)["complete"])
            self.assertTrue(assess(self.root, restored, self.evidence, validate)["artifacts_valid"])
        summary["next_page_token"] = "unrelated"
        self.assertFalse(assess(self.root, self.run, self.evidence, validate)["artifacts_valid"])
        self.assertEqual("unrelated", summary["next_page_token"])

    def test_only_following_the_echo_does_not_certify_coverage(self):
        self.message_page(None, dict(page_token="p2", has_more=True), next_page_token="p3")
        self.message_page("p2", dict(has_more=False))
        self.assertEqual(["messages"], collection_coverage(self.run)["gaps"])

    def test_conflicting_explicit_continuations_cannot_certify_either_path(self):
        result = self.message_page(None, dict(next_page_token="p2"), next_page_token="p3")
        self.assertIsNone(result["next_page_token"])
        self.assertTrue(result["has_more"])
        self.message_page("p2", dict(has_more=False))
        self.message_page("p3", dict(has_more=False))
        self.assertFalse(collection_coverage(self.run)["complete"])

    def test_cursor_cycle_is_query_local_and_a_tail_retry_cannot_close_it(self):
        self.message_page(None, dict(next_page_token="p2"))
        self.message_page("p2", dict(next_page_token="p3"))
        self.message_page("p3", dict(has_more=False))
        self.message_page(None, dict(next_page_token="p3"), query="other")
        self.message_page("p3", dict(next_page_token="p2"), query="other")
        self.message_page("p2", dict(has_more=False), query="other")
        self.assertTrue(collection_coverage(self.run)["complete"])
        self.message_page("p3", dict(next_page_token="p2"))
        self.message_page("p2", dict(has_more=False))
        self.assertEqual(["messages"], collection_coverage(self.run)["gaps"])

    def test_malformed_document_is_sealed_without_becoming_a_readable_source(self):
        reserved = state.prepare(self.root, self.run, self.request, probe=True)
        self.complete(reserved, {"ok": True, "identity": "user", "data": {"document": {"content": 42}}})
        self.assertTrue((self.root / self.run["calls"][0]["stdout"]["path"]).is_file())
        with self.assertRaisesRegex(ValueError, "does not match"):
            apply_updates(self.run, self.evidence, {"sources": [dict(id="s", kind="document", locator="source",
                                                                     call_id=reserved["call_id"])]})


class DeliveryPaths(unittest.TestCase):
    def setUp(self):
        self.flow = test_workflow.WorkflowScenarios()
        self.flow.setUp()
        self.addCleanup(self.flow.doCleanups)

    def test_url_only_counts_for_the_verified_application_and_final_status(self):
        f = self.flow
        f.prepare_publish()
        url = "https://example.invalid/page"
        call = ["apps", "+html-publish", "--app-id", "app_fixture", "--path", "index.html"]
        for extra in ({"status": "pending"}, {"status": "failed"}, {"applied": False},
                      {"app_id": "app_other"}, {"app": {"app_id": "app_other"}}, {"status": "finished"}):
            checkpoint = copy.deepcopy(f.run)
            cid = f.request(call, {"ok": True, "identity": "user", "data": {"url": url, **extra}}, phase="delivery")
            data = dict(kind="publish", action="result", status="succeeded", call_id=cid, receipt={"url": url})
            if extra == {"status": "finished"}:
                operation(f.root, f.run, data)
                self.assertFalse(delivery_checks(f.root, f.run))
            else:
                with self.assertRaises(ValueError):
                    operation(f.root, f.run, data)
            f.run = checkpoint

    def test_pending_write_cannot_be_closed_as_read_or_replayed_after_resume(self):
        f = self.flow
        f.ready_for_create()
        req = dict(f.request_template, phase="delivery",
                   argv=["lark-cli", "docs", "+create", "--content", "@background.xml", "--as", "user"])
        reservation = state.prepare(f.root, f.run, req)
        f.save()
        with state.ledger(f.root) as run:
            with self.assertRaisesRegex(ValueError, "pending read"):
                state.close_read(f.root, run, reservation["call_id"], "no output")
            with self.assertRaisesRegex(ValueError, "already reserved"):
                state.prepare(f.root, run, req)
        status = state.resume_status(f.root)
        self.assertEqual(status["operations"]["document"]["write_call_id"], reservation["call_id"])
        self.assertEqual(status["pending_calls"], [reservation["call_id"]])

    def test_create_receipt_cannot_be_reconciled_to_prior_document_with_same_content(self):
        f = self.flow
        f.ready_for_create()
        f.request(["docs", "+create", "--content", "@background.xml"],
                  {"ok": True, "identity": "user", "data": {"document_id": "new", "url": "https://example.invalid/new"}},
                  phase="delivery")
        for target in ("old", "new"):
            url = "https://example.invalid/" + target
            cid = f.request(["docs", "+fetch", "--doc", target, "--scope", "keyword"],
                            {"ok": True, "identity": "user", "data": {"document": {
                                "document_id": target, "url": url, "revision_id": 1, "content": "Decision A & B"}}},
                            phase="delivery")
            data = dict(kind="document", action="result", status="succeeded", reconciled=True, reason="recovered",
                        checks=["Decision A & B"], call_id=cid, receipt={"id": target, "url": url})
            if target == "old":
                with self.assertRaisesRegex(ValueError, "another object"):
                    operation(f.root, f.run, data)
            else:
                operation(f.root, f.run, data)
                operation(f.root, f.run, dict(kind="document", action="verify", call_id=cid, checks=data["checks"]))
                self.assertFalse(delivery_checks(f.root, f.run))

    def test_document_id_and_url_need_their_own_response_fields(self):
        receipt = {"id": "old", "url": "https://example.invalid/old"}
        with self.assertRaisesRegex(ValueError, "document"):
            check_receipt("document", WRITES["document"], "succeeded", receipt,
                          {"data": {"parent_id": receipt["id"], "parent_url": receipt["url"]}})

    def test_retry_cannot_exchange_primary_input_and_reference_or_change_checks(self):
        f = self.flow
        f.probe_with_helper()
        f.run["delivery"].update(document=True, read_only=False)
        state.clock(f.run, "pause", reason="ready")
        state.clock(f.run, "resume", phase="delivery")
        for base in ("main", "other"):
            f.report("Heading and body", base + ".xml")
        start = dict(kind="document", action="start", artifact_ids=["main.xml", "other.xml"], checks=["Heading", "body"])
        operation(f.root, f.run, start)
        cid = f.request(["docs", "+create", "--content", "@main.xml"], {"ok": False, "identity": "user",
                         "data": {"status": "rejected", "applied": False}}, phase="delivery", code=1)
        operation(f.root, f.run, dict(kind="document", action="result", status="failed", call_id=cid,
                                      confirmed_not_applied=True, reason="rejected"))
        with self.assertRaisesRegex(ValueError, "primary file"):
            operation(f.root, f.run, dict(start, artifact_ids=["other.xml", "main.xml"]))
        with self.assertRaisesRegex(ValueError, "checks"):
            operation(f.root, f.run, dict(start, checks=["Heading"]))
        del start["checks"]
        self.assertEqual(["Heading", "body"], operation(f.root, f.run, start)["checks"])
