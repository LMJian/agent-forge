"""Minimal, de-identified replay of a DOCX search hit linked via a Wiki node."""
import copy
from test_run_state import LedgerFixture, check_files
from workflow import apply_updates, read_allowed
import run_state as state


class NodeProof(LedgerFixture):
    def lookup(self, data, argv, *, profile="default"):
        ctx = dict(self.request["execution_context"], profile=profile)
        req = dict(self.request, argv=["lark-cli", *argv, "--as", "user"], execution_context=ctx)
        pending = state.prepare(self.root, self.run, req, probe=True)
        self.complete(pending, {"ok": True, "identity": "user", "data": data})
        return pending["call_id"]

    def prepare_pair(self, resolver="NodeA", kind="docx", profile="default", target="NodeA"):
        read = self.lookup({"document": {"document_id": "DocA", "revision_id": 4, "content": "<fragment>Intro</fragment>"}},
                           ["docs", "+fetch", "--doc", target, "--scope", "outline"])
        mapping = self.lookup({"node_token": "NodeA", "obj_type": kind, "obj_token": "DocA"},
                              ["wiki", "+node-get", "--node-token", resolver], profile=profile)
        return dict(id="s1", kind="document", locator="https://example.invalid/wiki/NodeA",
                    scope="outline", call_id=read, wiki_call_id=mapping)

    def record(self, source):
        apply_updates(copy.deepcopy(self.run), copy.deepcopy(self.evidence), {"sources": [source]}, root=self.root)

    def test_wiki_resolves_same_document_and_locator_only(self):
        source = self.prepare_pair()
        self.record(source)
        self.record(dict(source, locator="https://example.invalid/docx/DocA"))
        self.record(dict(source, locator="https://example.invalid/wiki/NodeA?view=one#h1"))
        for bad in ("sheets/SheetB", "wiki/NodeA/NodeB", "wiki/NodeA?comment_id=C&reply_id=R",
                    "docx/DocA?reply_id=R", "wiki/NodeB#refer=/wiki/NodeA"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.record(dict(source, locator="https://example.invalid/" + bad))
        for change in (dict(wiki_call_id=None), dict(wiki_call_id=source["call_id"]),
                       dict(locator="https://example.invalid/wiki/NodeB"),
                       dict(locator="https://example.invalid/docx/DocB"), dict(scope="full")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.record(dict(source, **change))

    def test_explicit_object_id_and_wiki_source(self):
        self.record(self.prepare_pair(target="DocA"))

    def test_other_context_object_type_or_requested_node_not_evidence(self):
        for change in (dict(profile="other"), dict(resolver="NodeB"), dict(kind="sheet"), dict(target="DocB")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.record(self.prepare_pair(**change))

    def test_restore_real_shape_but_reject_forged_mapping(self):
        source = self.prepare_pair()
        summary = self.run["calls"][-1]["response_summary"]
        del summary["wiki_target"]
        self.assertEqual(check_files(self.root, self.run, self.evidence)[0], [])
        self.record(source)
        summary["wiki_target"][-1] = "DocB"
        self.assertTrue(check_files(self.root, self.run, self.evidence)[0])

    def test_auto_pagination_is_not_a_single_probe(self):
        for option in ("--page-limit=2", "--page-all", "--page-limit"):
            self.assertFalse(read_allowed(["lark-cli", "im", "+messages-search", option, "2"], probe=True))

    def test_wiki_url_cannot_stand_in_for_missing_document_id(self):
        read = self.lookup({"document": {"content": "<fragment>Intro</fragment>"}},
                           ["docs", "+fetch", "--doc", "https://example.invalid/wiki/NodeA", "--scope", "outline"])
        with self.assertRaises(ValueError):
            self.record(dict(id="s", kind="document", locator="https://example.invalid/docx/NodeA",
                             scope="outline", call_id=read))

    def test_batch_lookup_cannot_lend_evidence_to_a_different_message(self):
        read = self.lookup({"messages": [{"message_id": "om_first"}, {"message_id": "om_foreign"},
                                         {"message_id": "om_removed", "deleted": True}]},
                           ["im", "+messages-mget", "--message-ids", "om_first,om_removed,om_missing"])
        sample = dict(id="s", kind="message", call_id=read, locator="om_first")
        self.record(sample)
        for key in ("om_first_extra", "om_missing", "om_removed", "om_foreign", "om_first om_missing"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.record(dict(sample, locator=key))

    def test_batch_lookup_upgrade_uses_the_original_list(self):
        read = self.lookup({"messages": [{"message_id": "om_target"}]},
                           ["im", "+messages-mget", "--message-ids=om_target"])
        summary = self.run["calls"][-1]["response_summary"]
        del summary["message_ids"]
        self.assertEqual(check_files(self.root, self.run, self.evidence)[0], [])
        self.record(dict(id="s", kind="message", call_id=read, locator="message om_target"))
