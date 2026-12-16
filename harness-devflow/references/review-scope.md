# Verify the complete change

Use one task per repository. For an existing Codebase MR or GitHub PR supply its
canonical HTTPS URL to `--mr` on `start-review` or `start`. Use the source branch in the same repository. Review forks offline. The origin, local Git
objects and authenticated read-only CLI (bytedcli or gh) must be available.
Verify the target and source before starting. If only local inspection is authorized
or available, use `--target-ref origin/main` and identify remote checks as unverified.
For a local patch use `--base`. A patch base never narrows a linked review.

## Review source and decisions

Run `review-scope` after edits. Its id covers the base, current code and detected risks.
Read all paths including unscanned files. These language and keyword hints do not
discover every compatibility assumption, consumer, deleted field or business effect.
Trace each kept API, stored shape, fallback and historical test to the actual writer
and consumer. Run `review-origin --path PATH --symbol TEXT` on production code.
For Thrift and Proto also pass --owner REQUEST_OR_SERVICE and supply the same owner
in origin. Field numbers are local to the declaring type. Verify the full declaration.
Check the first matching change and the pinned base. The result is path-specific.
For nested declarations or more than 64 IDL revisions, inspect history manually if
the scanner cannot establish the declaration or first change.
Follow renames or shallow history separately. Branch SDK generation, a dependent
unmerged MR, a mock, a locally written fixture and a PPE run do not establish release.
Remove temporary dependencies together, preserving real base callers and stored bytes.
For independently deployed consumers or actual persisted data record a versioned
observation, the affected environment, removal impact and transition exit condition.

Compare decisions to the user's original words. Record confirmed, undecided and
explicitly deferred items separately. Reopen affected stages when the contract changes.
Repeat the comparison across IDL, generated clients, caller and server, stored shape,
tests and MR text. Include the other repositories' actual revisions. For multiple
services count entries, RPCs and emitted events independently. Exercise validation
before dispatch and failure after the RPC. Include duplicate/retry cases. If coverage
is deliberately narrower, keep the gap visible even when the local change passes.

## Submit the evidence

Provide `details.scope_review` for every returned key. Example for a genuine existing
reader (use actual project paths, quotes and check output).

~~~json
{
  "id": "<review-scope id>",
  "items": {
    "compatibility:tests/test_reader.py": {
      "status": "verified",
      "reason": "The deployed reader still opens records without timestamps",
      "source": {"path": "docs/reader.md", "quote": "Existing records remain readable."},
      "origin": {"kind": "baseline", "path": "reader.py", "symbol": "def read_record(",
                 "breakage": "Existing callers cannot read their stored records"},
      "cases": {"legacy_input": {"check": "unit", "marker": "test_read_without_time",
                                 "baseline": "time absent", "observed": "time absent"}}
    }
  }
}
~~~

Use repository-relative paths. Keep external evidence as a sanitized, attributable
excerpt under the task's artifacts. The runtime pins files and verifies literal text.
The reviewer must verify attribution, the causal link and the actual test oracle.
For independent releases use `origin.kind=release` with path, quote, consumer, version,
environment, breakage and exit. The first three identifying values must appear in the
quote. A pending criterion left out of scope uses only `status=deferred` and reason,
with a matching open warning in findings. When resolved, supply the actual decision.
Never use generic permission to review, fix or push as a specific design approval.
If a mechanism, identity, storage or reporting hint is a false positive, use
`status=not_applicable` with a concrete reason and a source excerpt from the same path
containing the flagged code. This cannot dismiss compatibility, wire or acceptance items.

- For wire changes include producer, consumer, sdk, storage and documentation in the
  item. Give versions, actual usage and any inapplicability. Re-evaluate numbering
  against the released contract and compare framework context and existing shared
  fields before adding custom propagation.
- For a mechanism include existing_alternative and failure_without_change. Compare
  existing pools, retries, timeouts, queue overload, shutdown, dependency failure
  and measurable delivery cost. Remove layers unsupported by the agreed contract.
- Use every listed case name. Compare the retained business result on the same
  input in the baseline and candidate. For storage, test final encoded/encrypted
  size at the limit, stable identity and retries, old records, reconstruction,
  filtering and mixed batches. Compare first writes and overwrites.
- For reporting add integer entries, rpc_calls and events per case. Compare enabled
  and disabled behavior and verify types and empty values against registration.
  Count gaps require an open warning equal to the item's reason. For unreachable
  storage/reporting cases other than old_data and on_off, use not_applicable with a reason and an independent
  production source object. At least one executed case is required per item.
- Use a distinct executed test name or assertion marker in the selected current
  review check's stdout/stderr, on a success line such as "test_name ... ok" or
  "--- PASS: TestName". Build/static checks
  cannot prove behavior. Attach concrete before/after evidence for each comparison.

## Remote CI and metadata

The linked review reads the previous pushed SHA, title/body digest and checks.
Inspect the actual title and description and each failed job's annotations and logs.
Separate changed paths from other modules. Run the equivalent project lint and
incremental coverage checks where available. Preserve actual thresholds. Record
platform-only checks and unavailable logs as open gaps. A check name alone cannot
prove a failure is unrelated.

~~~json
{
  "mr_review": {
    "head": "<remote source SHA>",
    "description_id": "<current title and description digest>",
    "description": "aligned",
    "contract": "Describe the actual API, SDK, tests and remaining gaps",
    "checks": {
      "Lint": {"state": "failed", "status": "local_fix", "check": "lint",
               "reason": "Removed unused import", "reproduction": "Project lint passed on the corrected file"}
    }
  }
}
~~~

Place mr_review in details. For outdated text use description "outdated" and keep
contract as an open warning. Give each non-success check its exact state and reason.
Use "local_fix" with a current check, "unrelated" with disjoint annotations, "external"
for platform-only issues or "pending" for unfinished results. For the last three
include an unresolved warning matching reason. A known failure cannot simply be pending.
Use `mr-status` explicitly. The next-stage prompt only provides the command. Changes to the reviewed remote commit or target require a
fresh review. After an authorized push compare the remote SHA with the reviewed commit and read the checks again.
A nonzero result indicates failed, incomplete, mismatched or unavailable evidence.
A successful push can have outstanding CI. Never retry a push to refresh checks.
