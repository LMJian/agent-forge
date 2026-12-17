"""Evidence requirements for partial failures and dependency-to-state conversion.

Checks completeness, source/test boundaries and real current check receipts. This
does not infer arbitrary business semantics or certify that a test oracle is right.
"""
from .model import nonempty, require
from .design_guard import test_path
from .storage import inside


AREAS = {"partial_failure": {"mixed_success"},
         "dependency_outcomes": {"ready", "confirmed_unavailable", "empty_success", "dependency_error"}}
MAX_SUPPLEMENTAL_SOURCES = 64


def anchor(workflow, value, label, *, production=False, files=None):
    require(isinstance(value, dict), f"{label} needs path, line and symbol")
    path = inside(workflow.root, nonempty(value.get("path"), f"{label}.path"))
    require(path.is_file() and path.stat().st_size <= 2 * 1024 * 1024, f"{label} is not a bounded source file")
    line = value.get("line")
    if files is None:
        files = {}
    if path not in files:
        files[path] = len(path.read_text(encoding="utf-8").splitlines())
    require(type(line) is int and 1 <= line <= files[path],
            f"{label}.line is outside its actual source")
    nonempty(value.get("symbol"), f"{label}.symbol")
    name = path.relative_to(workflow.root).as_posix()
    if production:
        require(not test_path(name),
                f"{label}: a mock/test is not production dependency evidence")
        if name.startswith(".harness/"):
            origin = value.get("origin", {})
            require(isinstance(origin, dict), f"{label}.origin must identify copied dependency provenance")
            for field in ("repository", "revision", "path"):
                nonempty(origin.get(field), f"{label}.origin.{field} (copied dependency provenance)")
    return name


def validate(workflow, state, report, scan):
    required = scan.get("review_requirements", {})
    assessment = report.get("details", {}).get("behavior_review", {})
    require(isinstance(assessment, dict) and set(assessment) <= set(AREAS),
            "behavior_review supports partial_failure and dependency_outcomes")
    require(set(required) <= set(assessment), "Missing behavior review evidence: " +
            ", ".join(sorted(set(required) - set(assessment))) + "; provide sources, oracle, cases and mock boundary")
    artifacts, files = [], {}
    for area, item in assessment.items():
        require(isinstance(item, dict) and item.get("status") in {"verified", "not_applicable", "unverified"},
                f"behavior_review.{area} needs an explicit status")
        require(item["status"] != "unverified", f"Unverified {area} blocks review; tests alone cannot clear this gap")
        for field in ("reason", "oracle"):
            nonempty(item.get(field), f"behavior_review.{area}.{field}")
        flagged = {(r["path"], r["symbol"]) for r in required.get(area, [])}
        sources = item.get("sources")
        # The scanner already bounds its inputs. Reserve space for every
        # required function as well as a bounded set of supporting anchors.
        limit = len(flagged) + MAX_SUPPLEMENTAL_SOURCES
        require(isinstance(sources, list) and 0 < len(sources) <= limit,
                f"{area}.sources needs bounded concrete code anchors")
        covered, roles = set(), set()
        for source in sources:
            name = anchor(workflow, source, f"{area}.sources", production=True, files=files)
            role = source.get("role")
            require(role in {"consumer", "producer", "contract"}, "Source role must identify producer, consumer or contract")
            covered.add((name, source["symbol"])); roles.add(role); artifacts.append(name)
            origin = source.get("origin", {})
            if (name.startswith(".harness/") and origin.get("repository") == str(workflow.root) and
                    origin.get("revision") == state["base_sha"]):
                # Deleted/renamed functions need a pinned baseline extract, not
                # a nonexistent current file. External producer paths cannot
                # satisfy this repository's changed-function coverage.
                covered.add((origin["path"], source["symbol"]))
        require(flagged <= covered,
                f"{area}: explain every changed function flagged by the scan")
        require(item.get("coverage_gaps", []) == [], f"{area}: unresolved critical-path coverage gaps block review")
        if item["status"] == "not_applicable":
            # Loop != batch API. A local encoding loop or an explicitly atomic
            # transaction may be inapplicable, but needs a concrete code/oracle basis.
            continue
        nonempty(item.get("mock_boundary"), f"{area}.mock_boundary (where real code stops and substitutes begin)")
        require("coverage_gaps" in item, f"{area}.coverage_gaps must explicitly declare critical-path coverage")
        require("consumer" in roles, f"{area} needs actual consumer code evidence")
        if area == "dependency_outcomes":
            require("producer" in roles, "Trace dependency outcomes to their production source; a consumer mock is insufficient")
        cases = item.get("cases")
        require(isinstance(cases, dict) and AREAS[area] <= set(cases) and len(cases) <= 64,
                f"{area}: missing required counterexample scenarios {sorted(AREAS[area])}")
        for scenario, case in cases.items():
            require(isinstance(case, dict), "Each behavioral scenario needs expected action and executed test evidence")
            for field in ("input", "expected", "expected_action", "observed"):
                nonempty(case.get(field), f"{area}.{scenario}.{field}")
            if area == "partial_failure" and scenario == "mixed_success":
                require(case["expected_action"] == "preserve_successful_items",
                        "A partial-failure oracle must preserve unrelated successful items; explain atomic semantics as not_applicable")
            if area == "dependency_outcomes" and scenario == "dependency_error":
                require(case["expected_action"] in {"retry", "return_error", "keep_state"},
                        "A dependency error is unknown, not confirmed disabled; it must not pause/withdraw/delete state")
            check = nonempty(case.get("check"), f"{area}.{scenario}.check")
            require(check in state["config"]["stage_checks"].get("review", []) and
                    state["config"]["checks"][check].get("proof") not in {"static", "build"},
                    f"{area}.{scenario}: use a configured behavioral review check")
            require(any(r["id"] in report.get("checks", []) and r["name"] == check and
                        r["kind"] == "check" and r["stage"] == "review" and
                        r["epoch"] == state["stages"]["review"]["epoch"] and r["status"] == "passed"
                        for r in state["runs"]), f"{area}.{scenario}: no successful current review receipt for {check}")
            artifacts.append(anchor(workflow, case.get("test"), f"{area}.{scenario}.test", files=files))
    from . import mr_checks, review_scope
    artifacts.extend(review_scope.validate(workflow, state, report))
    mr_checks.validate(workflow.root, state, report)
    return list(dict.fromkeys(artifacts))
