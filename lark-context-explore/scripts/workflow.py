"""Local workflow updates and receipt binding. Does not execute a remote command."""
import copy
import json
import html
import re
import uuid
from datetime import datetime, timezone
from graphlib import CycleError, TopologicalSorter
from urllib.parse import parse_qs, urlsplit

from check_artifacts import stamp
from record_validation import digest, local_path, runtime_observation


DOMAINS = {"documents", "chats", "messages", "meetings", "prehistory", "decision_discussion"}
WRITES = {"document": ["docs", "+create"], "app": ["apps", "+create"], "publish": ["apps", "+html-publish"]}
READBACKS = {"document": ["docs", "+fetch"], "app": ["apps", "+access-scope-get"], "publish": ["apps", "+release-get"]}
READS = {
    "docs": {"+search", "+fetch"},
    "im": {"+chat-search", "+messages-search", "+chat-messages-list", "+messages-mget",
           "+threads-messages-list", "+chat-members-list"},
    "minutes": {"+search", "+detail"}, "vc": {"+search", "+detail"},
    "calendar": {"+search-event"}, "wiki": {"+node-get"},
    "drive": {"+search", "+inspect"}, "contact": {"+search-user"},
    "sheets": {"+info", "+read", "+find"},
    "base": {"+base-get", "+table-list", "+table-get", "+field-list", "+field-get",
             "+record-list", "+record-get", "+record-search"},
    "apps": {"+access-scope-get", "+release-get"},
}


def write_kind(argv):
    return next((kind for kind, command in WRITES.items() if argv[1:3] == command), None)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def probe_key(context, argv):
    return context + ":" + argv[1]


COMMENTS = ["drive", "file.comments", "list"]
REPLIES = ["drive", "file.comment.replys", "list"]


def comment_params(argv):
    """Resolve typed flags over inline --params. Do not read mutable files or stdin."""
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("duplicate comment parameter")
        return dict(pairs)

    params = {}
    if any(a.split("=", 1)[0] == "--params" for a in argv):
        raw = option_value(argv, "--params")
        params = json.loads(raw or "", object_pairs_hook=unique)
        if not isinstance(params, dict):
            raise ValueError("comment params must be an inline object")
    for key in ("file_token", "file_type", "comment_id", "page_token"):
        flag = "--" + key.replace("_", "-")
        if any(a.split("=", 1)[0] == flag for a in argv):
            params[key] = option_value(argv, flag)
        if key in params and (not isinstance(params[key], str) or not params[key].strip()
                              or params[key].startswith("--")):
            raise ValueError("ambiguous comment target or cursor")
    return params


def comment_metadata(argv, page):
    # A card's first reply contains its text. The card may have another
    # cursor even on the final page of the outer file.comments listing.
    anchors, pending = {}, []
    items = page.get("items", [])
    if argv[1:4] == REPLIES:
        items = [{"comment_id": comment_params(argv).get("comment_id"), "reply_list": {"replies": items}}]
    for item in items if isinstance(items, list) else ():
        if not isinstance(item, dict):
            continue
        cid = item.get("comment_id")
        if str(item.get("has_more")).lower() in ("true", "1"):
            token = item.get("next_page_token") or item.get("page_token")
            pending.append([cid if isinstance(cid, str) else None, token if isinstance(token, str) else None])
        replies = response_value(item, "reply_list.replies")
        if isinstance(cid, str) and cid and not item.get("is_deleted") and isinstance(replies, list):
            anchors.setdefault(cid, []).extend(
                row["reply_id"] for row in replies if isinstance(row, dict)
                and isinstance(row.get("reply_id"), str) and row["reply_id"] and not row.get("is_deleted"))
    return {"comment_anchors": anchors, "reply_cursors": pending}


def comment_matches(argv, source, summary):
    if source.get("kind") != "document" or source.get("scope") != ("comments" if argv[1:4] == COMMENTS else "replies"):
        return False
    target = comment_params(argv)
    try:
        url = urlsplit(source.get("locator", ""))
    except (ValueError, AttributeError):
        return False
    query = parse_qs(url.query, keep_blank_values=True)
    cid, rid = query.get("comment_id", []), query.get("reply_id", [])
    path = re.fullmatch(r"/(wiki|docx|docs|sheets|base|slides|file)/([a-zA-Z0-9_-]+)/?", url.path)
    return (len(cid) == len(rid) == 1 and bool(path) and path[2] == target.get("file_token")
            and (argv[1:4] == COMMENTS or cid[0] == target.get("comment_id"))
            and rid[0] in summary.get("comment_anchors", {}).get(cid[0], []))


def read_allowed(argv, *, probe=False):
    if len(argv) < 3 or probe and any(a.split("=", 1)[0] in {"--page-all", "--page-limit", "--transcript"} for a in argv):
        return False
    if argv[1:4] in (COMMENTS, REPLIES):
        try:
            params = comment_params(argv)
        except (ValueError, RecursionError):
            return False
        return bool(params.get("file_token") and (argv[1:4] == COMMENTS or params.get("comment_id")))
    if argv[2] not in READS.get(argv[1], set()):
        return False
    if probe and argv[1:3] == ["docs", "+fetch"]:
        return option_value(argv, "--scope") in ("outline", "section", "keyword", "range")
    return True


def domain_matches(domain, call):
    argv = call.get("argv", [])
    if len(argv) < 3:
        return False
    if domain == "documents":
        return argv[1] in ("docs", "drive", "wiki", "sheets", "base")
    if domain == "chats":
        return argv[1] == "im" and argv[2] in ("+chat-search", "+chat-members-list")
    if domain == "messages":
        return argv[1] == "im" and argv[2] in READS["im"] - {"+chat-search", "+chat-members-list"}
    if domain == "meetings":
        return argv[1] in ("minutes", "vc", "calendar")
    return True  # History and rationale may be found in any primary source.


def response_metadata(response, argv):
    data = response.get("data")
    page = data if isinstance(data, dict) else {}
    more = page.get("has_more", response.get("has_more"))
    # Either envelope may echo the input as page_token. An explicit continuation
    # takes precedence. Two distinct continuations cannot certify either branch.
    tokens = [layer.get("next_page_token") for layer in (page, response) if layer.get("next_page_token")]
    pending = bool(tokens) or any(
        str(layer.get("has_more")).lower() in ("true", "1") for layer in (page, response))
    if not tokens:
        tokens = [layer.get("page_token") for layer in (page, response) if layer.get("page_token")]
    token = tokens[0] if tokens and all(t == tokens[0] for t in tokens) else None
    available = page.get("items", page.get("messages", page.get("results", data)))
    if argv[1:3] == ["docs", "+fetch"]:
        content = response_value(response, "data.document.content")
        available = content.strip() if isinstance(content, str) else None
    details = {}
    if argv[1:3] == ["wiki", "+node-get"]:
        # A search hit may have doc_types=DOCX while its token is the wiki node.
        # Keep identifiers only, never a title or a search snippet.
        node = page.get("node", page)
        if not isinstance(node, dict):
            node = {}
        details = {"wiki_target": [node.get(k) for k in ("node_token", "obj_type", "obj_token")]}
    if argv[1:3] == ["im", "+messages-mget"]:
        rows = page.get("messages")
        details["message_ids"] = [item["message_id"] for item in (rows if isinstance(rows, list) else [])
                                  if isinstance(item, dict) and isinstance(item.get("message_id"), str)
                                  and not item.get("is_deleted") and not item.get("deleted")]
    if argv[1:4] in (COMMENTS, REPLIES) and read_allowed(argv):
        details = comment_metadata(argv, page)
    return {**details, "cursor_version": 2, "has_more": pending or (more is None and bool(tokens)),
            "next_page_token": token if isinstance(token, str) else None,
            "empty_result": not bool(available),
            "document_id": response_value(response, "data.document.document_id"),
            "outer_document_id": response_value(response, "data.document_id") if argv[1:3] == ["docs", "+fetch"] else None}


def document_target(argv):
    target = option_value(argv, "--doc") or ""
    url = urlsplit(target)
    return url.path.rstrip("/").rsplit("/", 1)[-1] if url.scheme in ("http", "https") and url.netloc else target


def wiki_mapping(call, mapping, node, doc):
    """Accept a Wiki alias only with a matching, same-context successful resolver call."""
    argv = mapping.get("argv", [])
    if (not node or not doc or not call.get("context_key") or
            mapping.get("context_key") != call["context_key"] or
            mapping.get("outcome") != "success" or argv[1:3] != ["wiki", "+node-get"] or
            mapping.get("response_summary", {}).get("wiki_target") != [node, "docx", doc]):
        return False
    token = option_value(argv, "--node-token")
    if not token:
        return False
    return token == node or bool(re.fullmatch(r"https://[^/?#]+/wiki/" + re.escape(node) + r"/?(?:[?#].*)?", token))


def source_matches(call, source, calls=()):
    kind, summary, argv = source.get("kind"), call.get("response_summary", {}), call["argv"]
    if summary.get("empty_result") or write_kind(argv):
        return False
    if argv[1:4] in (COMMENTS, REPLIES):
        return read_allowed(argv) and comment_matches(argv, source, summary)
    if argv[1:3] == ["im", "+messages-mget"]:
        requested = (option_value(argv, "--message-ids") or "").split(",")
        ids = set(re.findall(r"(?<![A-Za-z0-9_])om_[A-Za-z0-9_-]+", source.get("locator", "")))
        return (kind == "message" and len(ids) == 1 and ids.issubset(requested)
                and ids.issubset(summary.get("message_ids", [])))
    if kind == "document" and argv[1:3] == ["docs", "+fetch"]:
        target = document_target(argv)
        if not target or source.get("scope") not in (None, option_value(argv, "--scope")):
            return False
        actual = summary.get("document_id") or summary.get("outer_document_id")
        if any(summary.get(key) not in (None, actual) for key in ("document_id", "outer_document_id")):
            return False
        locator = source.get("locator", "")
        try:
            link = urlsplit(locator)
            requested = urlsplit(option_value(argv, "--doc"))
        except (ValueError, AttributeError):
            return False
        # Compare paths, not substrings in a URL, redirect, or a comment permalink.
        match = re.fullmatch(r"/(docx|docs|wiki)/([a-zA-Z0-9_-]+)/?", link.path)
        if {"comment_id", "reply_id"} & parse_qs(link.query, keep_blank_values=True).keys():
            return False
        if (link.path.startswith(("/wiki/", "/docs/", "/docx/")) or
                (link.netloc and actual)) and not match:
            return False
        if match and match[1] != "wiki" and match[2] != (actual or target):
            return False
        req_wiki = requested.path.startswith("/wiki/")
        if requested.netloc and not re.fullmatch(r"/(?:docx|docs|wiki)/[a-zA-Z0-9_-]+/?", requested.path):
            return False
        wiki = match[2] if match and match[1] == "wiki" else None
        if req_wiki or (actual and target != actual) or wiki or "wiki_call_id" in source:
            if not match or not actual or (requested.netloc and not req_wiki and target != actual):
                return False
            node = wiki or target
            if req_wiki and target != node:
                return False
            mapping = next((c for c in calls if c.get("id") == source.get("wiki_call_id")), {})
            return target in (node, actual) and wiki_mapping(call, mapping, node, actual)
        return True
    # Discovery pointers identify the next read, never the contents of the referenced file.
    if (argv[1:3] in (["docs", "+search"], ["drive", "+search"], ["drive", "+inspect"], ["wiki", "+node-get"]) or
            kind == "meeting" and argv[2] != "+detail"):
        return False
    domain = {"document": "documents", "message": "messages", "meeting": "meetings", "chat": "chats"}.get(kind)
    return bool(domain and domain_matches(domain, call))


def page_query(call):
    argv = call["argv"]
    comments = argv[1:4] in (COMMENTS, REPLIES)
    skip = {"--page-token"}
    result = []
    if comments:
        params = comment_params(argv)
        params.pop("page_token", None)
        skip.update({"--params", "--file-token", "--file-type", "--comment-id"})
        result.append(json.dumps(params, sort_keys=True))
    args = iter(argv)
    for arg in args:
        if arg in skip:
            next(args, None)
        elif arg.split("=", 1)[0] not in skip:
            result.append(arg)
    return call["context_key"], tuple(result)


def unfinished_pages(pages):
    # Every consumed cursor needs an earlier issuer, and every issued cursor
    # needs a later consumer. A terminal retry cannot resolve a cursor cycle.
    issued, consumed = {}, {}
    replies, nested = {}, []
    graph = TopologicalSorter()
    for call in pages:
        if call.get("outcome") != "success":
            return True
        argv = call["argv"]
        summary = call.get("response_summary", {})
        if argv[1:4] in (COMMENTS, REPLIES) and not read_allowed(argv):
            return True
        query = page_query(call)
        incoming = option_value(argv, "--page-token")
        start, end = stamp(call["started_at"]), stamp(call["finished_at"])
        if argv[1:4] in (COMMENTS, REPLIES):
            params = comment_params(argv)
            incoming = params.get("page_token")
            target = (call["context_key"], params.get("file_token"), params.get("file_type"))
            if argv[1:4] == COMMENTS:
                cursors = summary.get("reply_cursors")
                if not isinstance(cursors, list):
                    return True
                for entry in cursors:
                    if not isinstance(entry, list) or len(entry) != 2 or not isinstance(entry[0], str) or not entry[0]:
                        return True
                    nested.append((target + (entry[0],), entry[1], end))
            else:
                replies.setdefault(target + (params.get("comment_id"),), []).append((incoming, start, query))
        if incoming:
            consumed.setdefault((query, incoming), []).append(start)
        if summary.get("has_more"):
            token = summary.get("next_page_token")
            if not token:
                return True
            issued.setdefault((query, token), []).append(end)
            graph.add((query, token), (query, incoming))
    # A fresh scan of this exact thread from its first page also suffices.
    for target, token, end in nested:
        for incoming, start, query in replies.get(target, []):
            if start >= end and (not incoming or incoming == token):
                if incoming:
                    issued.setdefault((query, incoming), []).append(end)
                break
        else:
            return True
    if issued.keys() != consumed.keys():
        return True
    try:
        graph.prepare()
    except CycleError:
        return True
    return any(min(times) > min(consumed[key]) or max(times) > max(consumed[key])
               for key, times in issued.items())


def comment_observations(calls, ids):
    """Count observed anchors, including opening posts. Never infer complete coverage."""
    seen, repeats, observed = set(), 0, False
    for key in dict.fromkeys(ids):
        call = calls.get(key, {})
        argv = call.get("argv", [])
        if (call.get("outcome") != "success" or argv[1:4] not in (COMMENTS, REPLIES)
                or not read_allowed(argv)):
            continue
        params = comment_params(argv)
        context, summary = call.get("context_key"), call.get("response_summary")
        if not isinstance(context, str) or not context.strip() or not isinstance(summary, dict):
            return None
        target = (context, params.get("file_type"), params["file_token"])
        anchors = summary.get("comment_anchors")
        if not isinstance(anchors, dict):
            return None
        observed = True
        for card, replies in anchors.items():
            if not isinstance(card, str) or not card or not isinstance(replies, list):
                return None
            for reply in replies:
                if not isinstance(reply, str) or not reply:
                    return None
                record = (*target, card, reply)
                repeats += int(record in seen)
                seen.add(record)
    if observed:
        return {"distinct_records": len(seen), "repeated_records": repeats}


def collection_coverage(run):
    calls = {c["id"]: c for c in run["calls"]}
    errors, missing, gaps = [], [], []
    rows = run.get("coverage", {})
    if not isinstance(rows, dict):
        return {"complete": False, "missing": sorted(DOMAINS), "gaps": [], "errors": ["coverage must be an object"]}
    for domain, row in rows.items():
        if domain not in DOMAINS or not isinstance(row, dict):
            errors.append("unknown/invalid coverage row: " + domain)
            continue
        status = row.get("status")
        if status not in ("examined", "skipped", "partial", "blocked") or not row.get("reason"):
            errors.append(domain + ": coverage status/reason required")
        ids = row.get("call_ids", [])
        if status == "examined" and not ids:
            errors.append(domain + ": examined requires actual calls")
        for cid in ids:
            call = calls.get(cid, {})
            if not call or call.get("outcome") == "pending" or not domain_matches(domain, call):
                errors.append(domain + ": missing, pending or unrelated call " + cid)
            elif status == "examined" and call.get("outcome") != "success":
                errors.append(domain + ": failed query cannot prove examined coverage")
        if status == "examined":
            pages = [calls[i] for i in ids if i in calls]
            scoped = (run.get("coverage_scope") == "targeted" and
                      isinstance(row.get("scope_limit"), str) and row["scope_limit"].strip())
            if not scoped and unfinished_pages(pages):
                gaps.append(domain)
        if status in ("partial", "blocked"):
            gaps.append(domain)
    if run.get("coverage_scope", "targeted") == "full":
        missing = sorted(DOMAINS - rows.keys())
    result = {"complete": not (errors or missing or gaps), "missing": missing, "gaps": gaps, "errors": errors}
    docs = rows.get("documents")
    if isinstance(docs, dict) and docs.get("status") in ("examined", "partial"):
        counts = comment_observations(calls, docs.get("call_ids", []))
        if counts is not None:
            result["comment_observations"] = counts
    return result


def apply_updates(run, evidence, data, *, root=None):
    """Validate a whole batch before modifying either in-memory record."""
    from check_artifacts import validate
    if not isinstance(data, dict) or set(data) - {"questions", "sources", "claims", "coverage", "round", "pending_leads"}:
        raise ValueError("unknown batch update fields")
    candidate, facts = copy.deepcopy(run), copy.deepcopy(evidence)
    for field, owner in (("questions", candidate), ("sources", facts), ("claims", facts)):
        entries = data.get(field, [])
        if not isinstance(entries, list) or len({x["id"] for x in entries}) != len(entries):
            raise ValueError(field + " must have unique IDs")
        indexed = {x["id"]: x for x in owner[field]}
        for entry in entries:
            item = copy.deepcopy(entry)
            if field == "sources":
                if item["id"] in indexed:
                    raise ValueError("source ID exists; preserve its revision")
                if item.get("kind") == "runtime":
                    if item.get("call_id") or root is None:
                        raise ValueError("runtime requires an independent local observation, not a Lark call")
                    path = local_path(root, item["cache"])
                    if path.is_relative_to(root.resolve() / "calls"):
                        raise ValueError("runtime cannot reuse a Lark capture")
                    item.update(runtime_observation(path))
                    item.update(access="readable", fetched_at=item["observed_at"], recorded_at=timestamp(),
                                sha256=digest(path), locator=item["trace_locator"], provenance="direct")
                    indexed[item["id"]] = item
                    continue
                call = next((c for c in candidate["calls"] if c["id"] == item.get("call_id")), {})
                if call.get("outcome") != "success":
                    raise ValueError("source needs successful finished call")
                item.update(access="readable", fetched_at=call["finished_at"], observed_at=call["finished_at"],
                            recorded_at=timestamp(), cache=call["stdout"]["path"], sha256=call["stdout"]["sha256"])
                item.setdefault("provenance", "primary")
                if call.get("response_summary", {}).get("revision") is not None:
                    item["revision"] = str(call["response_summary"]["revision"])
            indexed[item["id"]] = item
        owner[field] = list(indexed.values())
    if "coverage" in data:
        candidate["coverage"].update(data["coverage"])
    if "round" in data:
        candidate["rounds"].append(copy.deepcopy(data["round"]))
    if "pending_leads" in data:
        candidate["pending_leads"] = list(data["pending_leads"])
    errors = validate(candidate, facts) + collection_coverage(candidate)["errors"]
    if errors:
        raise ValueError("; ".join(errors[:5]))
    run.clear()
    run.update(candidate)
    evidence.clear()
    evidence.update(facts)
    return {key: len(data[key]) if isinstance(data[key], (list, dict)) else True for key in data}


def option_value(argv, option):
    if "--" in argv:
        argv = argv[:argv.index("--")]
    values = [argv[index + 1] if index + 1 < len(argv) else None
              for index, arg in enumerate(argv) if arg == option]
    values.extend(arg.split("=", 1)[1] for arg in argv if arg.startswith(option + "="))
    return values[0] if len(values) == 1 else None


def request_options_match(argv, context):
    # Duplicate or valueless continuation flags must not turn a tail page into a first page.
    for flag in ("--page-token", "--profile"):
        if any(arg.split("=", 1)[0] == flag for arg in argv):
            value = option_value(argv, flag)
            if not value or value.startswith("--") or (flag == "--profile" and value != context.get("profile")):
                return False
    return True


def option_matches(argv, option, expected):
    return bool(expected) and option_value(argv, option) == expected


def response_value(response, locator):
    actual = response
    for part in locator.split("."):
        actual = actual.get(part) if isinstance(actual, dict) else None
    return actual


def verified_app_id(root, run, context=None):
    apps = run["operations"]["app"]
    if not apps or apps[-1]["status"] != "succeeded" or not apps[-1].get("verification"):
        raise ValueError("verify the created app's actual visibility before publishing")
    app = apps[-1]
    verified = verify_readback(root, run, "app", app, app["verification"])
    if verified != app["verification"] or context and context != verified["context_key"]:
        raise ValueError("visibility verification and publication must use the same authorization and context")
    return app["receipt"]["id"]


def require_publish_target(root, run, argv, context=None):
    app_id = verified_app_id(root, run, context)
    if not option_matches(argv, "--app-id", app_id):
        raise ValueError("publish and release queries must target the verified app")
    return app_id


def checked_capture(root, call, stream):
    path = local_path(root, call[stream]["path"])
    if digest(path) != call[stream]["sha256"]:
        raise ValueError("call receipt hash changed")
    return path


def check_app_target(response, app_id):
    if any(response_value(response, key) not in (None, app_id) for key in ("data.app_id", "data.app.app_id")):
        raise ValueError("receipt app_id targets another object or release")


def restore_summary(root, call, response=None):
    """Derive legacy metadata strictly from the matching, sealed successful call."""
    if call.get("outcome") != "success":
        return
    summary = call.get("response_summary", {})
    argv = call["argv"]
    if argv[1:4] in (COMMENTS, REPLIES):
        if not read_allowed(argv):
            return
        extra = ("comment_anchors", "reply_cursors")
    elif argv[1:3] == ["wiki", "+node-get"]:
        extra = ("wiki_target",)
    elif argv[1:3] == ["im", "+messages-mget"]:
        extra = ("message_ids",)
    else:
        extra = ()
    if all(key in summary for key in (*extra, "cursor_version", "has_more", "next_page_token", "empty_result",
                                     "document_id", "outer_document_id")):
        return
    if call["stdout"]["path"] != f"calls/{call['id']}/stdout.raw" or call["exit_code"] != 0:
        raise ValueError("cannot recover call metadata without its original successful capture")
    if response is None:
        response = json.loads(checked_capture(root, call, "stdout").read_bytes())
    if response.get("ok") is not True or response.get("identity") != "user":
        raise ValueError("invalid legacy capture")
    recovered = response_metadata(response, call["argv"])
    if "cursor_version" not in summary:
        # Only migrate the exact old interpretation of this receipt. Never
        # repair an arbitrary recorded cursor or trust it over the raw body.
        page = response["data"] if isinstance(response.get("data"), dict) else {}
        prior = (page.get("next_page_token") or page.get("page_token") or
                 response.get("next_page_token") or response.get("page_token"))
        more = page.get("has_more", response.get("has_more"))
        legacy = {"next_page_token": prior if isinstance(prior, str) else None,
                  "has_more": more in (True, "true", "1") or (more is None and bool(prior))}
        if all(summary.get(k, v) == v for k, v in legacy.items()):
            summary.update({k: recovered[k] for k in legacy})
    for key, value in recovered.items():
        summary.setdefault(key, value)
    call["response_summary"] = summary


def successful_call(root, run, item, cid, command, object_id=None):
    call = next((c for c in run["calls"] if c["id"] == cid), {})
    argv = call.get("argv", [])
    if call.get("outcome") != "success" or argv[1:1 + len(command)] != command:
        raise ValueError("operation needs matching successful native CLI call")
    response = json.loads(checked_capture(root, call, "stdout").read_text())
    if response.get("ok") is not True or response.get("identity") != "user":
        raise ValueError("invalid raw operation receipt")
    if command in WRITES.values():
        if call.get("operation_request_tag") != item["request_tag"]:
            raise ValueError("call is not bound to this operation's input version")
        if command == WRITES["publish"]:
            app_id = require_publish_target(root, run, argv, call["context_key"])
            check_app_target(response, app_id)
        return call, response

    writes = [c for c in run["calls"] if c.get("operation_request_tag") == item["request_tag"]
              and READBACKS.get(write_kind(c["argv"])) == command]
    if len(writes) != 1:
        raise ValueError("readback needs its bound write call")
    write = writes[0]
    if call["context_key"] != write["context_key"]:
        raise ValueError("readback must use the bound write's execution context")
    if stamp(call["started_at"]) < stamp(write.get("finished_at") or write["started_at"]):
        raise ValueError("readback started before the bound write")
    if not write.get("finished_at"):
        raise ValueError("finish the original write before reconciliation")
    try:
        original = json.loads(checked_capture(root, write, "stdout").read_bytes())
    except json.JSONDecodeError:
        if write["outcome"] == "success":
            raise
        original = {}  # A timeout may have no body. Never discard an ID returned alongside an error.
    if command == READBACKS["publish"]:
        app_id = require_publish_target(root, run, argv, call["context_key"])
        if not option_matches(write["argv"], "--app-id", app_id):
            raise ValueError("the original publish call did not target the verified app")
        if write.get("outcome") != "success" or not object_id:
            raise ValueError("reconciliation requires the original publish release ID")
        if (response_value(original, "data.release_id") != object_id or
                any(response_value(original, k) not in (None, app_id) for k in ("data.app_id", "data.app.app_id"))):
            raise ValueError("release ID or application does not match the original publish receipt")
        matches = (option_matches(argv, "--release-id", object_id) and
                   response_value(response, "data.release_id") in (None, object_id) and
                   all(response_value(response, k) in (None, app_id) for k in ("data.app_id", "data.app.app_id")))
        if matches:
            current_readback(run, "publish", call, (app_id, object_id))
    elif command == READBACKS["document"]:
        target = document_target(argv)
        matches = target == object_id and all(
            response_value(envelope, key) in (None, object_id)
            for envelope in (original, response) for key in ("data.document_id", "data.document.document_id"))
    else:
        check_app_target(original, object_id)
        check_app_target(response, object_id)
        matches = option_matches(argv, "--app-id", object_id)
    if not object_id or not matches:
        raise ValueError("readback call targets another object or release")
    return call, response


def values(value):
    if isinstance(value, dict):
        return [v for item in value.values() for v in values(item)]
    if isinstance(value, list):
        return [v for item in value for v in values(item)]
    return [str(value)]


def normalized_text(text):
    return " ".join(html.unescape(re.sub(r"</?[A-Za-z][^>]*>", " ", text)).split())


def document_checks(text, requested):
    source = normalized_text(text)
    if requested is None and len(source) > 1000:
        raise ValueError("select short readback checks from the submitted document before writing")
    anchors = [source] if requested is None else requested
    if not isinstance(anchors, list) or not anchors or not all(
            isinstance(a, str) and normalized_text(a) and normalized_text(a) in source for a in anchors):
        raise ValueError("bind nonempty verification checks from the submitted document")
    return [normalized_text(a) for a in anchors]


def check_content(kind, response, checks, item):
    content = (response_value(response, "data.document.content") if kind == "document"
               else "\n".join(values(response.get("data"))))
    if not isinstance(content, str) or not isinstance(checks, list) or not checks or not all(
            isinstance(x, str) and x.strip() for x in checks):
        raise ValueError("readback checks must match actual returned content")
    if kind == "document":
        checks = [normalized_text(x) for x in checks]
        content = normalized_text(content)
        if checks != item.get("checks"):
            raise ValueError("actual returned checks must match those bound before submission")
    if not all(x in content for x in checks):
        raise ValueError("readback checks must match actual returned content")


def current_readback(run, kind, call, target):
    def relevant(other):
        argv = other["argv"]
        if argv[1:3] != READBACKS[kind]:
            return False
        if kind == "app":
            return option_value(argv, "--app-id") in (None, target)
        if kind == "publish":
            return (option_value(argv, "--app-id"), option_value(argv, "--release-id")) == target
        if document_target(argv) != target:
            return False
        # A different keyword/window is not a verification of the original passages.
        if other is call or option_value(argv, "--scope") == "full":
            return True
        return all(option_value(argv, key) == option_value(call["argv"], key)
                   for key in ("--scope", "--keyword", "--section", "--range"))

    # A rejected verify command rolls back its ledger update, but the newer call is durable.
    # Overlapping reads must be followed by a fresh sequential check.
    related = [c for c in run["calls"] if relevant(c)]
    if related[-1]["id"] != call["id"] or any(
            not c.get("finished_at") or stamp(c["finished_at"]) > stamp(call["started_at"]) for c in related[:-1]):
        raise ValueError("need the latest, non-overlapping readback of document content, release or app visibility")


def verified_scope(response, locator, expected):
    keys = ("scope", "visibility", "access_scope", "visibility_scope")
    paths = [prefix + key for prefix in ("data.", "data.app.") for key in keys]
    actual = response_value(response, locator)
    candidates = [response_value(response, path) for path in paths]
    if (locator not in paths or not isinstance(actual, str) or not actual or actual != expected or
            any(v is not None and v != actual for v in candidates)):
        raise ValueError("actual visibility must match authorized audience with an unambiguous response locator")
    return actual


def verify_readback(root, run, kind, item, data):
    call, response = successful_call(root, run, item, data.get("call_id"), READBACKS[kind], item["receipt"]["id"])
    current_readback(run, kind, call, item["receipt"]["id"])
    checks = data.get("checks")
    check_content(kind, response, checks, item)
    verification = {"call_id": call["id"], "checked_at": call["finished_at"],
                    "content_sha256": item["content_sha256"], "checks": checks}
    if kind == "document":
        revision = response_value(response, "data.document.revision_id")
        if revision is None or not str(revision):
            raise ValueError("document readback must include its revision")
        verification["revision"] = str(revision)
    else:
        expected = run["delivery"].get("expected_visibility", "creator")
        locator = data.get("visibility_locator", "")
        actual = verified_scope(response, locator, expected)
        verification["context_key"] = call["context_key"]
        verification.update(expected_visibility=expected, actual_visibility=actual, visibility_locator=locator)
    return verification


def check_receipt(kind, command, status, receipt, response):
    observed = set(values(response.get("data")))
    if not receipt or not all(str(v) in observed for v in receipt.values()):
        raise ValueError("IDs/URLs must come from this call's raw receipt")
    if kind in ("app", "document") and not receipt.get("id"):
        raise ValueError("created object ID required")
    if kind == "app":
        check_app_target(response, receipt["id"])
        if command == WRITES["app"] and response_value(response, "data.app.app_id") != receipt["id"]:
            raise ValueError("app ID must match data.app.app_id")
    if kind == "document":
        for key, field in (("document_id", "id"), ("url", "url")):
            if not any(response_value(response, prefix + key) == receipt.get(field)
                       for prefix in ("data.", "data.document.")):
                raise ValueError(f"document {key} must come from the corresponding receipt field")
        for prefix in ("data.", "data.document."):
            if response_value(response, prefix + "document_id") not in (None, receipt["id"]):
                raise ValueError("document ID must match the returned document_id")
            if response_value(response, prefix + "url") not in (None, receipt.get("url")):
                raise ValueError("document URL must match the returned url")
    if status == "submitted":
        if not receipt.get("release_id") or response_value(response, "data.release_id") != receipt["release_id"]:
            raise ValueError("submitted publication needs matching data.release_id")
        return
    if kind in ("publish", "document") and not receipt.get("url"):
        raise ValueError("successful delivery URL required")
    if kind == "publish":
        if response_value(response, "data.applied") is False or response_value(response, "data.status") not in (None, "finished"):
            raise ValueError("publish success requires finished status when reported")
        if receipt.get("release_id") and response_value(response, "data.release_id") != receipt["release_id"]:
            raise ValueError("publish release_id must match the returned release_id")
    if command == READBACKS["publish"]:
        if response_value(response, "data.status") != "finished" or response_value(response, "data.online_url") != receipt["url"]:
            raise ValueError("release needs finished status and matching online URL")
    elif command == WRITES["publish"] and response_value(response, "data.url") != receipt["url"]:
        raise ValueError("publish URL must match data.url")


def negative_receipt(root, run, kind, item):
    """A failed command (including a timeout) is not proof the server rejected the write."""
    call = next((c for c in run["calls"] if c["id"] == item.get("call_id")), {})
    if kind == "publish" and call.get("argv", [])[1:3] == READBACKS["publish"]:
        _, response = successful_call(root, run, item, item["call_id"], READBACKS[kind], item.get("release_id"))
        return (response_value(response, "data.status") == "failed" and
                response_value(response, "data.applied") is False)
    if not call or call.get("outcome") != "failed" or write_kind(call["argv"]) != kind:
        raise ValueError("failed operation needs matching failed call")
    if call.get("operation_request_tag") != item["request_tag"]:
        raise ValueError("call is not bound to this operation's input version")
    if kind == "publish":
        require_publish_target(root, run, call["argv"], call["context_key"])
    checked_capture(root, call, "stderr")
    raw = checked_capture(root, call, "stdout")
    try:
        response = json.loads(raw.read_bytes())
    except ValueError:
        return False
    if kind == "publish":
        check_app_target(response, option_value(call["argv"], "--app-id"))
    return (not call.get("context_failure") and isinstance(response, dict) and response.get("ok") is False and
            response.get("identity") == "user" and response_value(response, "data.applied") is False and
            response_value(response, "data.status") == "rejected" and
            not any(response_value(response, "data." + key) for key in
                    ("document_id", "document", "app", "app_id", "release_id", "url")))


def verify_retry(root, run, kind, previous):
    if (previous.get("status") != "failed" or previous.get("confirmed_not_applied") is not True or
            not previous.get("reason") or not negative_receipt(root, run, kind, previous)):
        raise ValueError("reconcile existing operation; no uncertain/applied retry")


def operation(root, run, data):
    kind, action = data.get("kind"), data.get("action")
    if kind not in ("document", "app", "publish"):
        raise ValueError("unknown operation kind")
    allowed = run["delivery"]["document"] if kind == "document" else run["delivery"]["publish"]
    if run["delivery"]["read_only"] or not allowed:
        raise ValueError("operation outside authorized delivery scope")
    attempts = run["operations"][kind]
    if action == "start":
        if len(attempts) >= 2:
            raise ValueError("reconcile existing operation; no further retry")
        if attempts:
            verify_retry(root, run, kind, attempts[-1])
        ids = data.get("artifact_ids", [])
        if not ids:
            raise ValueError("bind the actual input artifacts before writing")
        bindings = {}
        for aid in ids:
            artifact = run["artifacts"][aid]
            path = local_path(root, artifact["path"])
            if digest(path) != artifact["sha256"]:
                raise ValueError("artifact changed; register current file first")
            bindings[aid] = artifact["sha256"]
        if attempts and (bindings != attempts[-1].get("input_artifacts") or ids[0] != attempts[-1].get("content_artifact")):
            raise ValueError("retry requires the same bound input artifacts and primary file")
        if kind == "publish":
            verified_app_id(root, run)
        item = {"status": "inflight", "request_tag": uuid.uuid4().hex, "started_at": timestamp(),
                "content_sha256": bindings[ids[0]], "content_artifact": ids[0], "input_artifacts": bindings,
                "receipt": {}, "confirmed_not_applied": False}
        if kind == "document":
            document = local_path(root, run["artifacts"][ids[0]]["path"])
            bound = attempts[-1].get("checks") if attempts else None
            item["checks"] = document_checks(document.read_text(), data.get("checks", bound))
            if attempts and item["checks"] != bound:
                raise ValueError("retry cannot change the original document checks")
        attempts.append(item)
    elif action == "result":
        if not attempts or attempts[-1]["status"] not in ("inflight", "unknown", "submitted"):
            raise ValueError("no unresolved operation to reconcile")
        item = attempts[-1]
        status = data["status"]
        if status not in ("unknown", "submitted", "succeeded", "failed"):
            raise ValueError("invalid result state")
        if status == "submitted" and kind != "publish":
            raise ValueError("only publication may be submitted")
        receipt = data.get("receipt", {})
        release_id = item.get("release_id") or item["receipt"].get("release_id")
        if kind == "publish" and release_id and receipt.get("release_id") not in (None, release_id):
            raise ValueError("cannot replace an existing release_id")
        if status in ("succeeded", "submitted", "failed"):
            command = WRITES[kind]
            reconciled = data.get("reconciled") is True
            if reconciled:
                if not data.get("reason"):
                    raise ValueError("reconciliation needs its matching reason")
                command = READBACKS[kind]
            elif item["status"] == "submitted" and kind == "publish":
                command = READBACKS[kind]
            if reconciled and not release_id:
                release_id = receipt.get("release_id")
            if status == "failed" and command == READBACKS["publish"]:
                call, response = successful_call(root, run, item, data.get("call_id"), command, release_id)
                if response_value(response, "data.status") != "failed":
                    raise ValueError("release failure must be confirmed by release status")
            elif status == "failed":
                if command != WRITES[kind]:
                    raise ValueError("a failed readback cannot settle an uncertain write")
                if not negative_receipt(root, run, kind, {**item, "call_id": data.get("call_id")}):
                    status = "unknown"
            else:
                target = release_id if kind == "publish" else receipt.get("id")
                call, response = successful_call(root, run, item, data.get("call_id"), command, target)
                if reconciled:
                    check_content(kind, response, data.get("checks"), item)
                check_receipt(kind, command, status, receipt, response)
            if status == "failed" and data.get("confirmed_not_applied"):
                if not data.get("reason") or (command == READBACKS["publish"] and
                                              response_value(response, "data.applied") is not False):
                    raise ValueError("confirmed-not-applied needs a negative receipt and reconciliation reason")
            if status in ("submitted", "succeeded"):
                item["receipt_command"] = command.copy()
        if kind == "publish" and status == "unknown":
            # Keep the last server receipt, not a candidate release supplied during a timeout.
            receipt = {}
        item.update(status=status, receipt=receipt or item["receipt"], call_id=data.get("call_id"),
                    confirmed_not_applied=status == "failed" and data.get("confirmed_not_applied") is True,
                    reason=data.get("reason"), updated_at=timestamp())
        if kind == "publish" and receipt.get("release_id"):
            item["release_id"] = receipt["release_id"]
    elif action == "verify":
        if not attempts or attempts[-1]["status"] != "succeeded" or kind == "publish":
            raise ValueError("verify a successful document or app")
        item = attempts[-1]
        item["verification"] = verify_readback(root, run, kind, item, data)
    else:
        raise ValueError("operation action must be start/result/verify")
    return copy.deepcopy(item)


def delivery_checks(root, run):
    missing = []
    for kind, attempts in run["operations"].items():
        if len(attempts) > 1:
            try:
                verify_retry(root, run, kind, attempts[-2])
            except (KeyError, ValueError, OSError, TypeError) as exc:
                missing.append(kind + ": invalid retry evidence: " + str(exc))
        if not attempts or attempts[-1]["status"] != "succeeded":
            continue
        item = attempts[-1]
        bindings = item.get("input_artifacts", {})
        if not bindings:
            missing.append(kind + ": legacy/unbound input; reconcile current version")
        for aid, sha in bindings.items():
            artifact = run["artifacts"].get(aid, {})
            try:
                matched = artifact.get("sha256") == sha == digest(local_path(root, artifact["path"]))
            except (KeyError, ValueError, OSError):
                matched = False
            if not matched:
                missing.append(kind + ": input artifact changed: " + aid)
        try:
            # Recheck recorded call and readback hashes, never trust a standalone succeeded flag.
            command = item.get("receipt_command") or WRITES[kind]
            call = next((c for c in run["calls"] if c["id"] == item.get("call_id")), {})
            if kind == "publish" and call.get("argv", [])[1:3] == ["apps", "+release-get"]:
                command = ["apps", "+release-get"]
            if command not in (WRITES[kind], READBACKS[kind]):
                raise ValueError("operation receipt command mismatch")
            release_id = item.get("release_id") or item["receipt"].get("release_id")
            target = release_id if kind == "publish" else item["receipt"]["id"]
            _, response = successful_call(root, run, item, item.get("call_id"), command, target)
            check_receipt(kind, command, item["status"], item["receipt"], response)
            if kind in ("document", "app"):
                verify = item.get("verification", {})
                if verify.get("content_sha256") != item.get("content_sha256"):
                    raise ValueError("missing/current-version readback required")
                checked = verify_readback(root, run, kind, item, verify)
                if any(verify.get(k) != v for k, v in checked.items()):
                    raise ValueError("readback revision or verification details do not match receipt")
        except (KeyError, ValueError, OSError, TypeError) as exc:
            missing.append(kind + ": " + str(exc))
    if run["delivery"]["publish"] and not any(x.get("status") == "succeeded" for x in run["operations"]["app"]):
        missing.append("publish: verified application receipt required")
    return missing
