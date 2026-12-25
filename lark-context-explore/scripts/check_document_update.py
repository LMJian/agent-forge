"""Offline comparison of a single Docx paragraph substitution. Never executes Lark."""
import argparse
import json
import os
import re
import stat
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape


MAX_BYTES = 4 * 1024 * 1024
HOST = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+larkoffice\.com"


def require(ok):
    if not ok:
        raise ValueError("not verified")


def document(payload, doc_id, is_receipt=False):
    data = payload["data"]
    doc = data["document"]
    require(payload["ok"] is True and payload["identity"] == "user")
    for item in (payload, data, doc):
        require(isinstance(item, dict) and not item.get("error") and not item.get("warnings"))
        require(not item.get("has_more") and not item.get("next_page_token") and not item.get("truncated"))
        require(item.get("document_id", doc_id) == doc_id)
        # Optional nested fields can contradict the required outer success envelope.
        # An echoed page_token alone is not a continuation.
        require(item.get("ok", True) is True and item.get("success", True) is True)
        require(item.get("identity", "user") == "user")
        require(type(item.get("code", 0)) is int and item.get("code", 0) == 0)
        require(not any(item.get(k) for k in ("partial", "is_partial", "pending", "task_id")))
        if "result" in item:
            require(item["result"] == "success")
        if "status" in item:
            require(item["status"] in ("success", "succeeded", "completed", "finished"))
        if "revision_id" in item:
            require(type(item["revision_id"]) is int and item["revision_id"] == doc["revision_id"])
        if "url" in item:
            require(re.fullmatch(r"https://" + HOST + "/docx/" + doc_id, item["url"]))
    require(type(doc["revision_id"]) is int and doc["revision_id"] > 0)
    if is_receipt:
        require("url" in doc)
        require(data["result"] == "success" and data["warnings"] == [])
    else:
        require(doc["document_id"] == doc_id)
    return doc


def parse_fragment(xml):
    # No declarations, DTDs, custom entities, comments, CDATA or processing instructions.
    require(isinstance(xml, str) and len(xml.encode()) <= MAX_BYTES and "<!" not in xml and "<?" not in xml)
    root = ET.fromstring("<fragment>" + xml + "</fragment>")
    require(not (root.text or "").strip() and not any((child.tail or "").strip() for child in root))
    ids = [node.get("id") for node in root.iter() if "id" in node.attrib]
    require(len(root) > 0 and all(child.get("id", "").strip() for child in root))
    require(all(ids) and len(set(ids)) == len(ids))
    return root, len(ids)


def check_document_update(before, receipt, after, *, doc_id, old, new,
                          before_exit=0, receipt_exit=0, after_exit=0):
    """Accept parsed CLI outputs. Missing process status means the caller confirmed exit 0."""
    try:
        require(all(type(v) is int and v == 0 for v in (before_exit, receipt_exit, after_exit)))
        require(re.fullmatch(r"[A-Za-z0-9_-]+", doc_id))
        require(old != new and all(isinstance(v, str) and v.strip() and len(v.splitlines()) == 1
                                   and "\n" not in v and "\r" not in v for v in (old, new)))
        first = document(before, doc_id)
        result = document(receipt, doc_id, is_receipt=True)
        last = document(after, doc_id)
        require(first["revision_id"] + 1 == result["revision_id"] == last["revision_id"])
        original = first["content"]
        root, anchors = parse_fragment(original)
        needle = escape(old)
        pos = original.find(needle)
        require(pos >= 0 and original.find(needle, pos + 1) == -1)
        expected = original[:pos] + escape(new) + original[pos + len(needle):]
        require(last["content"] == expected)
        updated, count = parse_fragment(last["content"])
        require(count == anchors)
        # A lexical hit inside an attribute, tag or entity is not a text replacement.
        hits = [text for text in root.itertext() if old in text]
        require(len(hits) == 1 and hits[0].find(old, hits[0].find(old) + 1) == -1)
        paragraphs = [p for p in root.findall("p") if not len(p) and old in (p.text or "")]
        require(len(paragraphs) == 1)
        target = paragraphs[0]
        observed = next(p for p in updated.findall("p") if p.get("id") == target.get("id"))
        require(observed.text == target.text.replace(old, new, 1))
        return {"status": "verified", "before_revision": first["revision_id"],
                "after_revision": last["revision_id"], "anchors": anchors, "changes": 1}
    except (AttributeError, KeyError, StopIteration, TypeError, ValueError, ET.ParseError, RecursionError):
        return {"status": "not_verified"}


def unique(pairs):
    require(len(pairs) == len(dict(pairs)))
    return dict(pairs)


def read_json(path):
    def opener(name, flags):
        return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)
    with open(path, "rb", opener=opener) as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode))
        raw = stream.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES)
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=lambda _: require(False))


class Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        require(not hasattr(namespace, self.dest))
        setattr(namespace, self.dest, values)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("invalid input")  # argparse's defaults can echo private arguments.


def main():
    parser = Parser(description=__doc__, allow_abbrev=False, argument_default=argparse.SUPPRESS)
    for name in ("before", "receipt", "after", "doc-id", "old", "new"):
        parser.add_argument("--" + name, required=True, action=Once)
    for name in ("before", "receipt", "after"):
        parser.add_argument("--" + name + "-exit", type=int, action=Once)
    try:
        args = vars(parser.parse_args())
        for key in ("before", "receipt", "after"):
            args[key] = read_json(args[key])
        result = check_document_update(**args)
    except (OSError, ValueError, RecursionError):
        result = {"status": "invalid_input"}
    print(json.dumps(result))
    return 0 if result["status"] == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
