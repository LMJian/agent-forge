"""Synthetic offline documents. Never read an account or send a request."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from check_document_update import check_document_update, MAX_BYTES


def response(revision, **doc):
    return {"ok": True, "identity": "user", "data": {"document": dict(revision_id=revision, **doc)}}


class DocumentUpdate(unittest.TestCase):
    def setUp(self):
        self.doc = "DocFixture"
        self.xml = '<title id="a">试验</title><p id="b">这里有原字。</p><p id="c">未修改</p>'
        self.args = dict(doc_id=self.doc, old="原字", new="新字",
                         before=response(3, document_id=self.doc, content=self.xml),
                         receipt=response(4, url="https://team.larkoffice.com/docx/" + self.doc),
                         after=response(4, document_id=self.doc, content=self.xml.replace("原字", "新字")))
        self.args["receipt"]["data"].update(result="success", warnings=[])

    def rejected(self, **overrides):
        self.assertEqual(check_document_update(**{**self.args, **overrides}), {"status": "not_verified"})

    def test_real_shape_without_document_id_on_update(self):
        self.assertEqual(check_document_update(**self.args),
                         dict(status="verified", before_revision=3, after_revision=4, anchors=3, changes=1))
        self.args["after"]["data"]["document"]["content"] = self.xml.replace("原字", "X &amp; Y")
        self.assertEqual(check_document_update(**{**self.args, "new": "X & Y"})["status"], "verified")

    def test_all_three_exits_and_envelopes_must_succeed(self):
        for key in ("before", "receipt", "after"):
            self.rejected(**{key + "_exit": 1})
            for field, value in (("identity", "bot"), ("ok", 1), ("ok", False), ("error", "denied"),
                                 ("data", None), ("has_more", True), ("code", 999)):
                self.rejected(**{key: {**self.args[key], field: value}})
            for field, value in (("document_id", "other"), ("revision_id", "3"), ("revision_id", True),
                                 ("revision_id", 12)):
                obj = copy.deepcopy(self.args[key])
                obj["data"]["document"][field] = value
                self.rejected(**{key: obj})

    def test_contradictory_signals_at_any_level_override_outer_success(self):
        for name in ("before", "receipt", "after"):
            for depth in range(3):
                for key, value in (("status", "pending"), ("status", "failed"), ("status", "unknown"),
                                   ("partial", True), ("is_partial", True), ("pending", True),
                                   ("result", "failed"), ("ok", False), ("identity", "bot"),
                                   ("success", False), ("code", False), ("task_id", "queued")):
                    with self.subTest(name=name, depth=depth, key=key, value=value):
                        obj = copy.deepcopy(self.args[name])
                        (obj, obj["data"], obj["data"]["document"])[depth][key] = value
                        self.rejected(**{name: obj})

    def test_echoed_cursor_does_not_invent_a_gap_or_replace_success_fields(self):
        self.args["after"]["data"].update(page_token="prior", has_more=False, partial=False, status="success")
        self.assertEqual(check_document_update(**self.args)["status"], "verified")
        for name in ("before", "receipt", "after"):
            for key in ("identity", "ok"):
                obj = copy.deepcopy(self.args[name])
                obj.pop(key)
                obj["data"].update(ok=True, identity="user")
                self.rejected(**{name: obj})

    def test_top_level_and_data_cannot_switch_document_or_revision(self):
        url = self.args["receipt"]["data"]["document"]["url"]
        for name in ("before", "receipt", "after"):
            for depth in range(2):
                obj = copy.deepcopy(self.args[name])
                item = (obj, obj["data"])[depth]
                item.update(url=url, revision_id=obj["data"]["document"]["revision_id"])
                self.assertEqual(check_document_update(**{**self.args, name: obj})["status"], "verified")
                item["url"] = url + "B"
                self.rejected(**{name: obj})
                item.update(url=url, revision_id=24)
                self.rejected(**{name: obj})
        self.args["receipt"]["data"]["url"] = self.args["receipt"]["data"]["document"].pop("url")
        self.rejected()

    def test_unbound_partial_or_unknown_receipts(self):
        for key in ("warnings", "result", "document"):
            receipt = copy.deepcopy(self.args["receipt"])
            receipt["data"].pop(key)
            self.rejected(receipt=receipt)
        for changes in (dict(result="submitted"), dict(result=None), dict(warnings=["partial"]), dict(task_id="async")):
            receipt = copy.deepcopy(self.args["receipt"])
            receipt["data"].update(changes)
            self.rejected(receipt=receipt)
        after = copy.deepcopy(self.args["after"])
        after["data"]["document"].pop("document_id")
        self.rejected(after=after)
        self.rejected(receipt={"success": True})
        self.rejected(before=None)

    def test_exact_host_path_and_document_token(self):
        urls = ["https://evillarkoffice.com", "https://x.larkoffice.com.invalid", "https://x@x.larkoffice.com",
                "http://x.larkoffice.com", "https://x.larkoffice.com:443", "https://x.larkoffice.com.invalid?k="]
        for url in [s + "/docx/DocFixture" for s in urls] + [
                "https://x.larkoffice.com/docx/DocFixture2", "https://x.larkoffice.com/wiki/DocFixture",
                "https://x.larkoffice.com/docx/DocFixture?redirect=1", "https://x.larkoffice.com/docx/%44ocFixture"]:
            obj = copy.deepcopy(self.args["receipt"])
            obj["data"]["document"]["url"] = url
            self.rejected(receipt=obj)

    def test_incidental_changes_including_anchors_are_rejected(self):
        final = self.xml.replace("原字", "新字")
        for xml in [self.xml, final + " ", final.replace('id="c"', 'id="d"'), final.replace("未修改", "修改"),
                    final.replace("试验", "另一标题")]:
            self.rejected(after=response(4, document_id=self.doc, content=xml))
        for overrides in (dict(old=""), dict(old="absent"), dict(new=""), dict(new="原字"), dict(new="多\n行")):
            self.rejected(**overrides)

    def test_only_a_unique_text_hit_matches(self):
        for xml, old in [(self.xml.replace("试验", "原字"), "原字"), (self.xml.replace("试验", "&#21407;字"), "原字"),
                         (self.xml.replace("原字", "aaa"), "aa"), (self.xml, "试验"), (self.xml, 'id="b"'),
                         (self.xml.replace('id="c"', 'id="b"'), "原字"), (self.xml.replace('id="a"', ""), "原字"),
                         (self.xml.replace("原字", "<b>原字</b>"), "原字"), (self.xml + "<x>", "原字"),
                         ('<!DOCTYPE p [<!ENTITY x "xx">]>' + self.xml, "原字"),
                         ("<?xml version='1.0'?>" + self.xml, "原字"),
                         (self.xml + "tail", "原字"), (self.xml + "<!--note-->", "原字"),
                         (self.xml.replace("未修改", "&missing;"), "原字"),
                         (self.xml.replace("试验", "<![CDATA[试验]]>"), "原字")]:
            self.rejected(before=response(3, document_id=self.doc, content=xml), old=old,
                          after=response(4, document_id=self.doc, content=xml.replace(old, "新字", 1)))

    def test_cli_limits_and_private_diagnostics(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            argv = [sys.executable, "-B", str(SCRIPTS / "check_document_update.py")]
            for name, value in self.args.items():
                if isinstance(value, dict):
                    path = root / name
                    path.write_text(json.dumps(value))
                    value = str(path)
                argv.extend(("--" + name.replace("_", "-"), value))

            def invoke(expected, *extra):
                p = subprocess.run([*argv, *extra], text=True, capture_output=True, timeout=8)
                self.assertEqual(p.returncode, int(expected != "verified"))
                self.assertEqual(p.stderr, "")
                self.assertEqual(json.loads(p.stdout)["status"], expected)
                for text in [str(root), self.doc, "原字", "新字", "SECRET", "team.larkoffice"]:
                    self.assertNotIn(text, p.stdout)

            invoke("verified")
            invoke("not_verified", "--receipt-exit", "3")
            invoke("invalid_input", "--SECRET")
            invoke("invalid_input", "--receipt-exit", "3", "--receipt-exit", "0")
            path = root / "receipt"
            path.rename(root / "good")
            path.symlink_to(root / "good")
            invoke("invalid_input")
            path.unlink()
            os.mkfifo(path)
            invoke("invalid_input")
            path.unlink()
            (root / "good").rename(path)
            for raw in ('{"ok":true,"ok":true}', '{"x":NaN}', "SECRET", "x" * (MAX_BYTES + 1)):
                path.write_text(raw)
                invoke("invalid_input")
