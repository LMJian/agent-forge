"""Diff-derived review requirements. A passing test is not proof of a prior release."""
from __future__ import annotations

from collections import Counter
import io
import tokenize
from pathlib import Path
import re

from . import check_scope, git
from .design_guard import _source, MAX_TOTAL, test_path
from .engineering import measures_business_io
from .model import HarnessError, digest, nonempty, require
from .storage import inside, read_json

# These are prompts for investigation, not judgments about the code.
COMPAT_HINT = re.compile(r"\blegacy\b|(?-i:[Ll]egacy[A-Z])|legacy_(?:data|key|format|record)|backward.?compat|compatib|"
                    r"\bcompat\b|旧(?:协议|接口|客户端|版本|格式)|兼容|历史数据", re.I)
RELEASE_CLAIM = re.compile(r"已(?:有|被|经)?下游|下游(?:已|正在)使用|已(?:经)?生成\s*SDK|分支\s*SDK|"
                           r"SDK.{0,20}(?:已生成|已使用)|already (?:generated|consumed|in use)", re.I)
MECHANISM = re.compile(r"\b(?:make\(\s*chan\b|go\s+\w|gopool\.CtxGo|asyncio\.create_task|threading\.Thread)|"
                       r"\b(?:\w*fallback|new\w*(?:queue|cache))\w*\s*(?:\(|:=|=)|\b(?:retry|backoff|setnx|queue)\s*[.(]", re.I)
SERIALIZED = re.compile(r'\b(?:json|db|gorm|bson|msgpack):"(?!-")|\bALTER\s+TABLE\b', re.I)
IDENTITY = re.compile(r"\b(?:Digest|sha256\.Sum256|idempotency\w*|dedup\w*)\(")
REPORT = re.compile(r"(?:\b(?:report|track|emit|send|publish)\w*event|\b(?:byteio|telemetry|analytics)\.\w+)\(", re.I)
WIRE = re.compile(r"\brpc\s+\w+|\b\w+\s+\w+\s*\(\s*(?:\d+\s*:|\))|\b\d+\s*:\s*(?:optional|required)\b"
                  r"|\b\w+\s+\w+\s*=\s*\d+\s*;")
UNSETTLED = re.compile(r"待确认|未确认|待定|暂缓|待讨论|待决定|\b(?:tbd|pending|undecided|deferred|proposed)\b", re.I)
SOURCE = {".go", ".py", ".java", ".kt", ".ts", ".js", ".rs", ".proto", ".thrift", ".sql", ".json"}
EXPECT = {"compatibility": ["legacy_input"], "mechanism": ["failure_isolation"],
          "storage": ["size_boundary", "retry_identity", "old_data", "copy_filter", "mixed_batch"],
          "identity": ["retry_identity"], "reporting": ["on_off", "early_failure", "post_rpc_failure"],
          "wire": ["existing_caller"], "acceptance": ["counterexample"]}
OBSERVATION = "reporting:<task>"


def validate_fields(details):
    fields = details.get("observation_fields")
    require(isinstance(fields, dict) and fields, "Map details.observation_fields before implementing or reviewing")
    for field, mapping in fields.items():
        nonempty(field, "observation field name")
        require(isinstance(mapping, dict), f"{field}: give source and missing behavior")
        for key in ("source", "missing"):
            nonempty(mapping.get(key), f"observation_fields.{field}.{key}")
    return fields


def protects_existing(text):
    return bool(COMPAT_HINT.search(text) or RELEASE_CLAIM.search(text)) and not re.search(
        r"(?:删除|移除|无需|不再|remove|drop).{0,16}(?:兼容|旧协议|legacy|compat)", text, re.I)


def baseline(root, ref):
    require(isinstance(ref, str) and ref and not ref.startswith("-"), "Expected target branch or revision")
    target = git.git(root, "rev-parse", "--verify", f"{ref}^{{commit}}")
    return git.git(root, "merge-base", target, "HEAD")


def code_lines(path, text):
    # Do not classify an example embedded in a Python string as an actual
    # mechanism. Preserve comments, identifiers and line numbers for provenance.
    lines = text.splitlines()
    if path.endswith(".py"):
        try:
            for token in tokenize.generate_tokens(io.StringIO(text).readline):
                if token.type == tokenize.STRING:
                    start, end = token.start[0], token.end[0]
                    for n in range(start - 1, min(len(lines), end)):
                        left = token.start[1] if n == start - 1 else 0
                        right = token.end[1] if n == end - 1 else len(lines[n])
                        lines[n] = lines[n][:left] + " " * (right - left) + lines[n][right:]
        except (tokenize.TokenError, IndentationError):
            return text.splitlines()
    return lines


def inventory(root, state):
    base = state["base_sha"]
    fingerprint = git.fingerprint(root)
    delta = check_scope.changed_paths(root, base)
    items, skipped, total = {}, [], 0
    # A field-only edit may never touch the emitter. Check the whole operation
    # once, independent of how many helpers contain reporting calls.
    if state.get("observation"):
        items[OBSERVATION] = {"cases": EXPECT["reporting"] + ["send_failure", "send_timeout"], "hits": [], "paths": []}

    def add(kind, path, line, sample):
        key = OBSERVATION if kind == "reporting" and state.get("observation") else kind + ":" + path
        item = items.setdefault(key, {"cases": EXPECT[kind], "hits": []})
        if kind == "compatibility" and test_path(path):
            # A nested historical fixture must prove the enclosing key too.
            fields = re.findall(r'"([\w.-]+)"\s*:\s*\{', sample)
            if fields:
                item["objects"] = sorted(set(fields) | set(item.get("objects", [])))
        if len(item["hits"]) < 4:
            item["hits"].append({"line": line, "sample": sample.strip()[:150]})
            if key == OBSERVATION:
                item["hits"][-1]["path"] = path

    for path in delta["paths"]:
        suffix = Path(path).suffix
        if path.startswith((".harness/", ".artifacts/")):
            continue
        if OBSERVATION in items and suffix in SOURCE and not test_path(path):
            items[OBSERVATION]["paths"].append(path)
        if path in delta["opaque"] or suffix not in SOURCE:
            skipped.append(path)
            continue
        try:
            old, new = _source(root, base, path)
        except (UnicodeError, HarnessError) as exc:
            if isinstance(exc, HarnessError) and "exceeds limit" not in str(exc) and "not a bounded file" not in str(exc):
                raise
            skipped.append(path)
            continue
        if not new or old == new:
            continue
        total += len(new.encode()) + len((old or "").encode())
        require(total <= MAX_TOTAL, "Review source budget exceeded; split the change or extend the scanner")
        testing = test_path(path)
        prior = Counter((old or "").splitlines())
        for num, (line, code) in enumerate(zip(new.splitlines(), code_lines(path, new)), 1):
            if prior[line]:
                prior[line] -= 1
                continue
            if protects_existing(code) or testing and "_legacy_" in code.lower():
                add("compatibility", path, num, line)
            if testing or line.lstrip().startswith(("//", "#", "/*", "*")):
                continue
            if suffix in {".proto", ".thrift"} and WIRE.search(line):
                add("wire", path, num, line)
            if suffix != ".json" and MECHANISM.search(code):
                add("mechanism", path, num, line)
            if REPORT.search(code):
                add("reporting", path, num, line)
            if IDENTITY.search(code):
                add("identity", path, num, line)
            if (old or suffix == ".sql" or re.search(r"storage|persist|database", path, re.I)) and SERIALIZED.search(line):
                add("storage", path, num, line)
    criteria = state.get("review_context", {}).get("acceptance", [])
    intake = state.get("stages", {}).get("intake", {})
    fields = None
    if intake.get("status") == "done":
        details = read_json(inside(root, intake["report"]))["details"]
        criteria = details["acceptance"]
        fields = details.get("observation_fields")
    for n, text in enumerate(criteria, 1):
        if UNSETTLED.search(text) or protects_existing(text):
            add("acceptance", str(n), n, text)
            items[f"acceptance:{n}"].update(unsettled=bool(UNSETTLED.search(text)), needs_origin=protects_existing(text))
    require(git.fingerprint(root) == fingerprint, "Diff changed during review scan")
    return {"base_sha": base, "head": git.head(root), "changed": len(delta["paths"]),
            "unscanned": skipped[:24], "unscanned_count": len(skipped), "items": items,
            "id": digest([base, fingerprint, items, criteria, fields])}


def assert_decision(note, *, pinned=False):
    text = nonempty(note, "decision").strip()
    require(not UNSETTLED.search(text), "Pending or deferred scope is not a decision")
    if pinned and text.casefold() in {"同意", "可以", "批准", "确认", "yes", "ok", "approve"}:
        return
    # A separate delivery restriction ("do not push") must not invalidate a
    # specific decision on the design. Reject workflow-only and negative replies.
    decision = re.search(r"批准|确认|同意|授权|保留|改成|改为|新增|删除|统一使用|使用.{1,60}传递|"
                         r"\b(?:approve[sd]?|accept|authorize|retain|add|remove|replace|use)\b", text, re.I)
    require(decision and text[decision.end():].strip(" .。!！") and
            not re.search(r"不同意|不批准|不授权|不要(?:保留|新增|删除)|拒绝|不确认|"
                          r"\b(?:not|don't|reject)\s+(?:approve|accept|authorize|use|add|retain|replace|remove)\b|[?？]", text, re.I)
            and not re.match(r"\s*(?:\$?harness-devflow|(?:code\s*)?review|push|修复|测试|提交|fix\b|test\s*(?:and push)?$)",
                             text[decision.end():], re.I),
            "Generic review/fix/push instructions cannot approve a contract; quote the specific decision")


def evidence(root, ref, artifacts):
    require(isinstance(ref, dict), "Supply a source with path and exact quote")
    name = nonempty(ref.get("path"), "source.path")
    quote = nonempty(ref.get("quote"), "source.quote")
    path = inside(root, name)
    require(path.is_file() and path.stat().st_size <= 1024 * 1024 and not test_path(path.relative_to(root)),
            "Use a bounded independent requirement or production source, not a test")
    text = path.read_text(encoding="utf-8")
    require(quote in text, "Source quote was not found")
    # A substring chopped out of a pending decision is not approval.
    line = text.index(quote)
    end = text.find("\n", line + len(quote))
    excerpt = text[text.rfind("\n", 0, line) + 1:end if end >= 0 else None]
    require(not UNSETTLED.search(excerpt), "Unsettled source cannot justify retained behavior")
    artifacts.append(path.relative_to(root).as_posix())
    return quote


def has_symbol(text, symbol, owner):
    if not text:
        return False
    if owner:
        # Field numbers and even identical declarations can recur under different requests.
        text = re.sub(r'/\*.*?\*/|//[^\n]*|#[^\n]*', '', text, flags=re.S)
        block = re.search(r'(?m)^\s*(?:struct|message|service|union|exception|enum)\s+' +
                          re.escape(owner) + r'\b[^{}]*\{([^{}]*)\}', text)
        if not block:
            return False  # Nested definitions need an independent schema excerpt.
        text = block[1]
    token = re.compile((r"(?<!\w)" if symbol[0].isalnum() else "") + re.escape(symbol)
                       + (r"(?!\w)" if symbol[-1].isalnum() else ""))
    return any(token.search(line.split("//", 1)[0].split("#", 1)[0]) and not line.lstrip().startswith(("/*", "*"))
               for line in text.splitlines())


def production_source(root, base, path, symbol, owner):
    parts = Path(path)
    require(not test_path(path) and parts.suffix in SOURCE and not parts.is_absolute()
            and not set(parts.parts).intersection({".harness", ".artifacts", ".git", ".."}),
            "Use a production path in the pinned baseline")
    require(1 <= len(symbol.strip()) <= 512 and "\n" not in symbol, "Specify a single production symbol")
    old, current = _source(root, base, path)
    if parts.suffix in {".thrift", ".proto"}:
        require(isinstance(owner, str) and re.fullmatch(r"\w+", owner), "Identify the IDL request or service with owner")
    else:
        require(owner is None, "owner applies only to IDL declarations")
    return old, current


def origin(root, base, path, symbol, owner=None):
    """Only explicit history queries need to traverse earlier commits."""
    old, current = production_source(root, base, path, symbol, owner)
    found = has_symbol(old, symbol, owner)
    revision = base if found else base + "..HEAD"
    pathspec = ":(literal)" + path
    if owner:
        history = git.git(root, "log", "-65", "--reverse", "--format=%H", revision, "--", pathspec).splitlines()
        first = None
        if len(history) <= 64:
            for commit in history:
                previous, _ = _source(root, commit, path)
                if has_symbol(previous, symbol, owner):
                    first = commit
                    break
    else:
        history = git.git(root, "log", "--reverse", "--format=%H", "-S", symbol, revision, "--", pathspec)
        first = history.splitlines()[0] if history else None
    return {"base_sha": base, "in_baseline": found, "in_candidate": has_symbol(current, symbol, owner),
            "owner": owner, "first_change_in_path": first}


def provenance(root, base, proof, artifacts, objects=()):
    require(isinstance(proof, dict), "Compatibility needs a verified baseline or independent release")
    kind = proof.get("kind")
    if kind == "baseline":
        path = nonempty(proof.get("path"), "baseline.path")
        symbol = nonempty(proof.get("symbol"), "baseline.symbol")
        owner = proof.get("owner")
        old, _ = production_source(root, base, path, symbol, owner)
        require(has_symbol(old, symbol, owner), "Compatibility target missing from baseline; a branch SDK is not a release")
        for name in objects:
            require(re.search(r'"' + re.escape(name) + r'[,"]', symbol),
                    f"Historical fixture needs baseline proof of nested object {name}")
    else:
        require(kind == "release", "Only baseline or independent release evidence establishes compatibility")
        quote = evidence(root, proof, artifacts)
        for field in ("consumer", "version", "environment"):
            require(nonempty(proof.get(field), field) in quote, f"Missing release evidence: {field}")
        nonempty(proof.get("exit"), "exit condition for transitional support")
        require(not re.search(r"ppe|test|fixture|branch|local|未发布|未合入|分支", proof["environment"], re.I),
                "Test and branch usage are not independent releases")
    nonempty(proof.get("breakage"), "what removal would break")


def executed(root, runs, marker):
    name = re.escape(marker)
    prefix = re.compile(rf"\s*(?:(?:---\s+)?PASS(?:ED)?(?::\s*|\s+)|ok\s+|[✓✔]\s+){name}(?:\s+\(\d+(?:\.\d+)?s\))?\s*")
    suffix = re.compile(rf"\s*{name}(?:\s+\([^()]+\))?\s+(?:\.\.\.\s+ok|PASSED(?:\s+\[\s*\d+%\])?)\s*")
    # Match a completed case exactly. A passing subtest or a diagnostic mentioning it is insufficient.
    for run in runs:
        for entry in run["evidence"]:
            if Path(entry["path"]).name not in {"stdout.log", "stderr.log"}:
                continue
            with inside(root, entry["path"]).open(errors="replace") as stream:
                for line in stream:
                    if prefix.fullmatch(line) or suffix.fullmatch(line):
                        return True
    return False


def validate(workflow, state, report):
    root = workflow.root
    scope = inventory(root, state)
    if state.get("observation"):
        details = report.get("details", {})
        if state["stages"]["intake"]["status"] == "done":
            planned = validate_fields(workflow.report_for(state, "intake")["details"])
            require(details.get("observation_fields", planned) == planned,
                    "Observation fields changed; reopen intake and recheck the full diff")
        else:
            validate_fields(details)
    details = report.get("details", {})
    if scope["items"] and "review_scope" in details and "scope_review" not in details:
        raise HarnessError("details.review_scope is the wrong field. Submit details.scope_review "
                           "with the current review-scope id and one assessment per key in items. "
                           "See references/review-scope.md.")
    data = details.get("scope_review", {})
    require(isinstance(data, dict), "scope_review must be an object")
    if not scope["items"] and not data:
        return []
    require(data.get("id") == scope["id"], "Missing or stale scope_review; run review-scope for the full diff")
    answers = data.get("items")
    require(isinstance(answers, dict) and set(answers) == set(scope["items"]),
            "scope_review must address each current review-scope item")
    artifacts, executed_markers = [], {}
    for key, item in answers.items():
        kind, path = key.split(":", 1)
        require(isinstance(item, dict), f"Invalid assessment for {key}")
        reason = nonempty(item.get("reason"), key+".reason")
        status = item.get("status")
        if status == "deferred":
            require(kind == "acceptance" and scope["items"][key]["unsettled"],
                    "Only explicit pending criteria can be deferred; remove unapproved implementation")
            require(any(f.get("severity") == "warning" and f.get("message") == reason and not f.get("resolved")
                        for f in report["findings"]), "Keep deferred scope visible as an unresolved warning")
            continue
        if status == "not_applicable":
            require(key != OBSERVATION, "Observation evidence cannot be waived")
            require(kind in {"mechanism", "identity", "storage", "reporting"},
                    "A compatibility claim, decision or wire change needs independent evidence")
            quote = evidence(root, item.get("source"), artifacts)
            require(artifacts[-1] == path and any(h["sample"] in quote for h in scope["items"][key]["hits"]),
                    "Cite the flagged code to explain an inapplicable risk")
            continue
        require(status == "verified", f"Unverified review evidence for {key}")
        quote = evidence(root, item.get("source"), artifacts)
        require(artifacts[-1] != path and quote != reason and
                artifacts[-1] not in scope["items"][key].get("paths", []),
                "An implementation or its own rationale cannot be the independent requirement")
        if kind == "wire":
            for field in ("producer", "consumer", "sdk", "storage", "documentation"):
                nonempty(item.get(field), "cross-repository review: " + field)
        if (kind == "compatibility" or scope["items"][key].get("needs_origin")
                or protects_existing(reason) or protects_existing(quote)):
            provenance(root, state["base_sha"], item.get("origin"), artifacts, scope["items"][key].get("objects", []))
        if kind == "mechanism" or (state.get("observation") and kind in {"storage", "wire"}):
            nonempty(item.get("existing_alternative"), f"{key}: existing alternative considered")
            nonempty(item.get("failure_without_change"), f"{key}: which requirement fails without this change")
        cases = item.get("cases")
        require(isinstance(cases, dict) and set(cases) == set(scope["items"][key]["cases"]),
                f"Missing counterexamples for {key}")
        markers = set()
        for scenario, case in cases.items():
            require(isinstance(case, dict), "Expected a regression case")
            if "not_applicable" in case:
                require(kind in {"storage", "reporting"} and scenario not in {"on_off", "old_data", "send_failure", "send_timeout"},
                        "A required regression cannot be waived")
                nonempty(case["not_applicable"], "explain unreachable scenario")
                evidence(root, case.get("source"), artifacts)
                require(Path(artifacts[-1]).suffix in SOURCE, "Cite production code for an unreachable case")
                continue
            check = nonempty(case.get("check"), "case.check")
            runs = [r for r in state["runs"] if r["id"] in report["checks"] and r["name"] == check
                    and r["status"] == "passed" and r["stage"] == "review" and r["kind"] == "check"]
            require(check in state["config"]["stage_checks"]["review"] and runs and
                    state["config"]["checks"][check].get("proof") not in {"static", "build"},
                    "Regression needs a current behavioral review check")
            if key == OBSERVATION:
                require(measures_business_io(state["config"]["checks"][check]),
                        f"{scenario}: the check exercising this case must measure business_io_delta")
            marker = nonempty(case.get("marker"), "specific executed test or assertion in check output").strip()
            require(re.fullmatch(r"[\w./:\[\]-]{3,256}", marker) and marker.lower() not in {"pass", "passed", "tests"},
                    "Name the executed test, not a generic status")
            if (check, marker) not in executed_markers:
                executed_markers[check, marker] = executed(root, runs, marker)
            require(marker not in markers and executed_markers[check, marker],
                    f"{scenario}: need distinct executed regression evidence in the selected check output")
            markers.add(marker)
            before = nonempty(case.get("baseline"), "baseline observation")
            after = nonempty(case.get("observed"), "candidate observation")
            if kind == "reporting":
                for field in ("entries", "rpc_calls", "events"):
                    require(type(case.get(field)) is int and case[field] >= 0, f"{scenario}: missing {field}")
                if key == OBSERVATION:
                    require(case["entries"] > 0, f"{scenario}: exercise at least one request")
                    if scenario == "on_off":
                        require(case["events"] > 0, "Exercise a real enabled observation")
                expected_loss = scenario in {"send_failure", "send_timeout"} and case["events"] < case["entries"]
                require(expected_loss or case["entries"] == case["events"] or any(
                    f.get("severity") == "warning" and not f.get("resolved") and f.get("message") == reason
                    for f in report["findings"]), "Keep event count gaps visible as an unresolved warning")
            require(before == after, f"{key}/{scenario}: Retained behavior differs from the baseline. "
                    "Compare the same previously supported input on both versions. Record a requested bug fix "
                    "separately with its failing baseline and passing regression. Do not rewrite observations.")
        require(markers, f"{key}: need at least one executed regression")
    return artifacts
