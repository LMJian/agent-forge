# Verify the complete change

Use one task per repository. For an existing Codebase MR or GitHub PR supply its
canonical HTTPS URL to `--mr` on `start-review` or `start`. Use the source branch in the same repository. Review forks offline. The origin, local Git
objects and authenticated read-only CLI (bytedcli or gh) must be available.
Verify the target and source before starting. If only local inspection is authorized
or available, use `--target-ref origin/main` and identify remote checks as unverified.
For a local patch use `--base`. A patch base never narrows a linked review.

## Pin the effective decisions and verification

Use `--review-plan FILE` for an existing MR that will be pushed. Local reviews may also
use a plan. A plain `--acceptance` remains available for focused local inspection. Build
the plan from the latest confirmed decisions and stable source references. Keep stale
document language, proposed options and deferred decisions visible with their own status.
Do not add them to the scenarios' acceptance lists.

The plan uses the same `journey` and `scenarios` as Codex intake. Its accepted decision
IDs serve as acceptance IDs. A minimal plan:

```json
{
  "decisions": [
    {"id": "old-admission", "status": "superseded", "statement": "Check authorization before enqueue", "source": "Earlier design revision"},
    {"id": "consume-auth", "status": "accepted", "statement": "Require current authorization in the storage consumer", "source": "User decision at the review meeting", "supersedes": ["old-admission"]}
  ],
  "journey": {
    "entry": "Consume a previously queued report",
    "terminal_outcome": "Revoked users' reports are never stored",
    "steps": [{"id": "write", "outcome": "Do not write after revoke", "acceptance": ["consume-auth"], "proof": "runtime"}]
  },
  "scenarios": [
    {"id": "revoke", "level": "product", "executor": "command", "acceptance": ["consume-auth"],
     "procedure": "Enqueue while allowed, revoke, then consume", "expected": "No store write",
     "oracle": "Current authorization at write time", "steps": ["write"], "proof": "runtime",
     "environment": "local-fixture", "check": "queue-e2e", "marker": "TestRejectsRevokedReport"}
  ]
}
```

Give each command case a specific success marker and match the check's `environment` and
`proof`. A green process without the passing assertion leaves the case blocked. For manual
results, record the actual observation, source artifact and environment. A scoped user waiver
is visible as a waiver and expires when the plan changes. Use
`configure-review --review-plan FILE --reason ...` to record a new decision in the same task.
The runtime keeps the previous plan and invalidates its case results and downstream stages.
Run acceptance checks again after changing the plan, including checks that normally allow reuse.
A check assigned only to integration is required at that stage. Integration runs before push
by default. Select `--integration-position after_push` for an authorized preview workflow.

For an asynchronous write, test the old task arriving after a newer commit, a partially
applied write and retry, and the authoritative read after index refresh. For authorization,
exercise changes between enqueue and consume, during output review, and between pages when
applicable. For a changed retention policy, test both query and cleanup with old data. Choose
only the applicable boundaries. Real broker routing, deployed consumer version, live mapping,
model configuration and dependency permissions need evidence in that target environment.
Keep such cases separate from synthetic local runs. Record the concrete identifier that
connects the write, projection and read, rather than assuming an ACK proves the final result.

Use `--task-config FILE` on `start` or `start-review` to override `checks`, `stage_checks`
and `adapters` without editing project defaults. Each supplied section replaces that section
for this task. The task stores a snapshot and `sync-config --task-config FILE --reason ...`
replaces it explicitly. A linked MR push uses the bundled Git adapter with `--remote origin`.
To change a plan and its check names or environment together, pass both files to `configure-review`.
Existing-change review preflights its checks and linked destination. Development checks
validate their script path when they run in the owning checkout, where the script may be new.

## Review source and decisions

Run `review-scope` after edits. Its id covers the base, code, acceptance, intake field map and risks.
When semantics change, reopen intake and affected stages or start a fresh standalone review.
Reassess the full diff, tests and MR text against the latest user decision. Branch code and
tests alone cannot establish a requirement.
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

## Observation-only work

Use `--observation` on `start` and `start-review` when removing telemetry should leave
business behavior intact. Decide from the goal, not event names or file paths. Treat
required transactions, audit records and guaranteed delivery as business contracts.
For mixed work, isolate the business change and compare instrumentation against that baseline.

At intake or standalone review, map each field in `details.observation_fields`, for example
`{"duration_ms":{"source":"elapsed time at request completion, milliseconds","missing":"omit"}}`.
Reuse this map at review. Prefer existing results, context and delivery infrastructure.
Do not substitute a different meaning for missing data. Identify which accepted outcome
requires any new storage, protocol or processing and evaluate a cheaper alternative.
Keep changes to business behavior separate and follow the existing design decision rules.

`reporting:<task>` covers the operation even if no emitter changed. Exercise all affected
entry points. Provide distinct passing cases for `on_off` (including a real enabled emission),
`send_failure` and `send_timeout`. Compare results, errors, persisted state and business
calls against the base on identical inputs. Check that reporting cannot stall completion.
Use the existing [budget mechanism](engineering-budgets.md) in `details.engineering.io.checks`:

~~~json
{"business_io_delta":{"area":"io","unit":"count","min":0,"max":0}}
~~~

Each executed observation case must exercise a request and use a check with this metric
in its own `budget.metrics`. Measure the sum of absolute differences
in business operation counts per input, mode and operation (reads, writes, RPCs, etc.),
including background work. Exclude only the telemetry delivery itself. Report the measured
value via `HARNESS_METRICS_FILE`. Inspect the test counters and baseline: the runner verifies
the bound, but cannot tell what the project measured.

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

For a fix that adds support for previously failing data, test both obligations. For example,
if an existing reader accepts an object but crashes on an older list, compare the already
supported object on both versions for the retained case. Document the actual list failure,
the required result and the newly passing test in separate acceptance evidence. Confirm that
the supported case exercises the flagged contract. Never substitute an unrelated happy path
or mark an actual regression as retained.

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
- For a mechanism include existing_alternative and failure_without_change. In observation-only
  work, also give both for storage and wire changes. Compare
  existing pools, retries, timeouts, queue overload, shutdown, dependency failure
  and measurable delivery cost. Remove layers unsupported by the agreed contract.
- Use every listed case name. Compare the retained business result on the same
  input in the baseline and candidate. For storage, test final encoded/encrypted
  size at the limit, stable identity and retries, old records, reconstruction,
  filtering and mixed batches. Compare first writes and overwrites.
- For reporting add integer entries, rpc_calls and events per case. Compare enabled
  and disabled behavior and verify types and empty values against registration.
  Count gaps require an open warning equal to the item's reason, except expected losses
  during deliberate send failure or timeout. Duplicate emissions still need a warning.
  For unreachable storage/reporting cases other than old_data, on_off, send_failure and send_timeout,
  use not_applicable with a reason and an independent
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
