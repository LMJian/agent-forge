# Evidence-driven review criteria

Apply criteria only when the changed behavior makes them relevant. A recommendation should
identify the trigger, the resulting failure and a concrete correction or verification gap.

When a task needs a new full-repository code-coverage gate and the project/user has not specified
one, use **85%** as the default minimum, not 95%. This is a default for configuring the actual
coverage command, not an extra mandatory check for every task. Preserve explicitly configured
project/CI thresholds unless the user authorizes changing them. Do not automatically rewrite a
consumer script or treat an existing 95% check as passed at 85%. Incremental coverage and functional
acceptance have separate requirements; this default does not lower them.

Use [engineering budgets](engineering-budgets.md) for explicit applicability, workload,
measured cost/retry/work/data-size bounds and retained-behavior regression. Inspect total
chain cost and existing mechanisms before adding state, retries, dedup or shared-service changes.

| Area | Questions that affect delivery |
| --- | --- |
| Requirements | Does each acceptance criterion map to a design decision, implementation and observable test? |
| Contracts | Do callers and implementations agree on types, nullability, errors, ordering and compatibility? |
| Design approval | Does the actual interface/storage/flow diff match the explicitly accepted design? Are material deltas disclosed and approved under [design changes](design-changes.md)? |
| State/data | Are transitions, ownership, consistency, idempotency, migration and recovery semantics closed? |
| Concurrency | Can retries, cancellation, partial failures or concurrent updates lose or duplicate work? |
| Security | Are changed trust boundaries, input validation, access checks and secret handling correct? |
| Resources | Are timeouts, cleanup, bounds and downstream load appropriate for the actual operation? |
| Operations | Can the shipped behavior be observed, rolled back and deployed in the intended order? |
| Tests | Do assertions observe the complete journey and final side effect in the required environment? Does the retained failure fail the old behavior and pass the fix? |

Use `blocker` for concrete correctness/security/data-loss or required-acceptance failures that
prevent proceeding; `warning` for a material follow-up that does not invalidate the deliverable;
`suggestion` for a useful optional improvement. Do not promote preferences into blockers.
Record uncertainty and inspect evidence before assigning severity. `resolved` means the
correction was made and verified, not that the finding was inconvenient.

Scale defensive code to the actual boundary. Validate untrusted input and required contracts;
inside trusted code, use established invariants and error handling. Recommend new retries,
fallbacks, compatibility layers or abstractions only with a concrete failure or requirement.
Recheck affected findings after a fix. Recompute the [complete review scope](review-scope.md)
when the baseline, data format, consumer or delivery endpoint changes. Check that superseded
code, fixtures and MR text were removed together. Reopen related findings even if the
previous round closed them. Review placement of SDK calls, business logic and initialization,
including startup failure and shutdown, against existing project conventions.

For changed batch/multiple-entity handling, check a mixed result: one item is denied or fails,
another is valid. Preserve unrelated successful items unless the accepted operation is atomic.
For a new/changed dependency-to-state decision, follow the call to its production producer,
including unchanged repositories: distinguish a usable result, confirmed unavailability,
successful empty result and query failure/timeout. An unknown query result must not silently
become confirmed disabled, revoked or absent and trigger destructive state changes.
Consumer mocks that directly return the expected enum do not verify this conversion.

Use an independent oracle from the accepted requirement or protocol, not just existing code,
test assertions or reference parity. Record sources, executed scenarios, actual mock boundaries
and remaining critical gaps under [behavior review](behavior-review.md). Syntax hints select
required assessments; they do not replace semantic review or require unrelated test matrices.

Plans should be implementable and tie tasks to acceptance criteria. Review the complete relevant
diff, partitioned when necessary. Missing coverage should remain visible. Independent review
can improve confidence when available, but no specific model, agent count or vendor is required.

Check proof boundaries independently of test names/counts: a recovery/partial-output test can pass
while the required successful operation remains broken. Reference parity is not an independent
correctness oracle. Run critical paths before broad regression; reuse only identical declared
deterministic inputs, and keep live/device checks fresh. Missing permission is pending verification,
not product acceptance or an implicitly authorized scope reduction.
