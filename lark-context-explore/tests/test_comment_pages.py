"""Local replay of comment cards, native list parameters and independent reply cursors."""
import json

from test_run_state import LedgerFixture, check_files
import run_state as state
from workflow import apply_updates, collection_coverage


def card(comment="C1", reply="R1", **fields):
    return {"comment_id": comment, "reply_list": {"replies": [{"reply_id": reply}]}, **fields}


def query(target="A", comment=None, **extra):
    return {"file_type": "docx", "file_token": target, **({"comment_id": comment} if comment else {}), **extra}


class CommentPages(LedgerFixture):
    def page(self, items, *, params=None, flags=(), more="", replies=False, inline=False):
        params = query() if params is None else params
        argv = ["lark-cli", "drive", "file.comment.replys" if replies else "file.comments", "list"]
        if inline:
            argv.append("--params=" + json.dumps(params))
        else:
            for key, value in params.items():
                argv.extend(("--" + key.replace("_", "-"), value))
        self.request["argv"] = [*argv, *flags, "--as", "user"]
        reservation = state.prepare(self.root, self.run, self.request, probe=not self.run["calls"])
        self.complete(reservation, {"ok": True, "identity": "user",
                                    "data": {"items": items, "has_more": bool(more), "page_token": more}})
        return reservation["call_id"]

    def complete_scan(self, *ids):
        self.run["coverage"] = {"documents": {"status": "examined", "call_ids": list(ids), "reason": "comments"}}
        return collection_coverage(self.run)["complete"]

    def cite(self, call, scope="comments", file="A", comment="C1", reply="R1"):
        locator = f"https://example.invalid/wiki/{file}?comment_id={comment}&reply_id={reply}"
        source = dict(id=call, call_id=call, kind="document", scope=scope, locator=locator)
        apply_updates(self.run, self.evidence, {"sources": [source]})

    def test_comment_proves_only_its_own_file_card_and_reply(self):
        page = self.page([card(), card("C2", "R2")])
        for arguments in (dict(scope="full"), dict(scope="replies"), dict(file="B"),
                          dict(comment="C2"), dict(reply="R2"), dict(comment="")):
            with self.subTest(arguments=arguments), self.assertRaisesRegex(ValueError, "source kind or object"):
                self.cite(page, **arguments)
        self.cite(page)
        self.assertEqual(self.evidence["sources"][0]["access"], "readable")

    def test_empty_deleted_or_missing_reply_does_not_prove_text(self):
        for rows in ([], [{"comment_id": "C1"}], [card(is_deleted=True)],
                     [{"comment_id": "C1", "reply_list": {"replies": [{"reply_id": "R1", "is_deleted": True}]}}]):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "source kind or object"):
                self.cite(self.page(rows))

    def test_typed_and_inline_pages_have_one_query_with_explicit_precedence(self):
        first = self.page([card()], more="next")
        wrong = self.page([card()], params=query("B", page_token="next"), inline=True)
        tail = self.page([card()], params=query("B", page_token="other"), inline=True,
                         flags=["--file-token", "A", "--page-token=next"])
        self.assertFalse(self.complete_scan(first, wrong))
        self.assertFalse(self.complete_scan(tail))
        self.assertTrue(self.complete_scan(first, tail))
        self.cite(tail)

    def test_tail_in_params_cannot_become_a_first_page(self):
        first = self.page([card()], more="second")
        tail = self.page([card()], params=query(page_token="second"), inline=True)
        self.assertFalse(self.complete_scan(tail))
        self.assertTrue(self.complete_scan(first, tail))

    def test_opaque_or_ambiguous_params_are_not_silently_ignored(self):
        for params in ("-", "@path", "[1]", '{"page_token":0}', '{"page_token":"p","page_token":"q"}'):
            with self.subTest(params=params), self.assertRaisesRegex(ValueError, "supported read"):
                self.page([], flags=["--params", params])
        self.assertEqual(self.run["calls"], [])

    def test_outer_complete_does_not_hide_inner_reply_cursor(self):
        first = self.page([card(has_more=True, page_token="inner")])
        self.assertFalse(self.complete_scan(first))
        rows = [{"reply_id": "R3"}]
        for params in (query("B", "C1", page_token="inner"), query("A", "C2", page_token="inner"),
                       query("A", "C1", page_token="other")):
            wrong = self.page(rows, params=params, replies=True)
            self.assertFalse(self.complete_scan(first, wrong))
        follow = self.page(rows, params=query("A", "C1", page_token="inner"), replies=True,
                           inline=True, more="next")
        self.assertFalse(self.complete_scan(first, follow))
        end = self.page([{"reply_id": "R4"}], params=query("A", "C1", page_token="next"), replies=True)
        self.assertTrue(self.complete_scan(first, follow, end))
        with self.assertRaisesRegex(ValueError, "source kind or object"):
            self.cite(follow, "replies", reply="R4")
        self.cite(follow, "replies", reply="R3")

    def test_complete_thread_scan_after_card_without_cursor(self):
        first = self.page([card(has_more=True)])
        self.assertFalse(self.complete_scan(first))
        replies = self.page([{"reply_id": "R1"}], params=query("A", "C1"), replies=True)
        self.assertTrue(self.complete_scan(first, replies))

    def test_legacy_anchor_restore_uses_sealed_receipt_and_cannot_replace_mismatched_ids(self):
        first = self.page([card()])
        summary = self.run["calls"][0]["response_summary"]
        del summary["comment_anchors"], summary["reply_cursors"]
        self.save()
        with state.ledger(self.root) as run:
            self.assertEqual(run["calls"][0]["response_summary"]["comment_anchors"], {"C1": ["R1"]})
            self.run = run
        self.cite(first)
        self.run["calls"][0]["response_summary"]["comment_anchors"]["C1"] = ["R2"]
        errors, _ = check_files(self.root, self.run, self.evidence)
        self.assertTrue(any("comment_anchors" in e for e in errors), errors)

    def test_overlapping_inline_and_reply_pages_only_count_distinct_anchors(self):
        rows = [{"reply_id": f"R{i}"} for i in range(8)]
        thread = {"comment_id": "C", "reply_list": {"replies": rows}}
        first = self.page([thread], more="outer")
        inline = self.page(rows[:1], params=query("A", "C"), replies=True, more="inner")
        tail = self.page(rows[1:2], params=query("A", "C", page_token="inner"), replies=True,
                         more="pending", inline=True)
        self.assertFalse(self.complete_scan(first, inline, tail, first))
        result = collection_coverage(self.run)
        self.assertEqual(result["comment_observations"], {"distinct_records": 8, "repeated_records": 2})
        self.assertEqual(result["gaps"], ["documents"])
        whole = self.page(rows, params=query("A", "C"), replies=True)
        self.assertTrue(self.complete_scan(whole))
        self.assertEqual(collection_coverage(self.run)["comment_observations"],
                         {"distinct_records": 8, "repeated_records": 0})
        self.assertFalse(self.complete_scan(first, whole))
        self.assertEqual(collection_coverage(self.run)["comment_observations"],
                         {"distinct_records": 8, "repeated_records": 8})

    def test_independent_file_and_card_do_not_merge_or_reveal_anchors(self):
        first = self.page([card(), card("C2")])
        second = self.page([card()], params=query("B"))
        deleted = self.page([card(is_deleted=True)])
        empty = self.page([], params=query("D", is_solved=False), inline=True)
        self.assertTrue(self.complete_scan(first, second, deleted, empty))
        self.assertEqual(collection_coverage(self.run)["comment_observations"],
                         {"distinct_records": 3, "repeated_records": 0})
        self.assertTrue(self.complete_scan(empty))
        self.assertEqual(collection_coverage(self.run)["comment_observations"],
                         {"distinct_records": 0, "repeated_records": 0})
        self.run["coverage"]["documents"]["status"] = "skipped"
        self.assertNotIn("comment_observations", collection_coverage(self.run))

    def test_partial_overlap_stays_partial_and_scoped_to_execution_context(self):
        a = self.page([card()])
        b = self.page([card()])
        self.run["calls"][-1]["context_key"] = "other"
        self.run["coverage"] = {"documents": {"status": "partial", "call_ids": [a, b], "reason": "sample"}}
        result = collection_coverage(self.run)
        self.assertFalse(result["complete"])
        self.assertEqual(result["comment_observations"], {"distinct_records": 2, "repeated_records": 0})

    def test_duplicate_cards_keep_every_visible_reply(self):
        call = self.page([card(), card(reply="R2"), card()])
        self.assertTrue(self.complete_scan(call))
        self.assertEqual(collection_coverage(self.run)["comment_observations"],
                         {"distinct_records": 2, "repeated_records": 1})
        self.cite(call, reply="R2")

    def test_partial_invalid_receipt_cannot_supply_a_count(self):
        a = self.page([card()])
        self.run["coverage"] = {"documents": {"status": "partial", "call_ids": [a], "reason": "sample"}}
        original = self.run["calls"][0]
        for patch in ({"context_key": None}, {"context_key": []}, {"response_summary": None},
                      {"response_summary": {"comment_anchors": {"C1": "not a list"}}}):
            with self.subTest(patch=patch):
                self.run["calls"][0] = {**original, **patch}
                result = collection_coverage(self.run)
                self.assertFalse(result["complete"])
                self.assertNotIn("comment_observations", result)
