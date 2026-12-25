---
name: review
description: "Review changes for an active Harness task or an explicitly requested Harness review of an existing diff."
---

# Code review and verification

Run `next` for the selected `review` stage on the owning branch. For a read-only request,
preserve the diff and report proposed fixes. Use the relevant [review criteria](../../references/review-criteria.md)
and [runtime sections](../flow/references/runtime.md) for the returned action.

Run review-scope for the full diff. For an existing MR start with --mr URL, or
--target-ref for offline review. Apply [scope and CI checks](../../references/review-scope.md)
including release evidence for old behavior, counterexamples, previous CI failures
and title/description drift. Recheck related repositories after a contract change.

For instrumentation alone use `start-review --observation` on direct entry. Compare with
the base including disabled, failing and timed-out reporting. First ask which accepted
outcome would fail if each added mechanism were removed. If the goal changed, reassess
the whole diff. Flag superseded code and tests, removing them only within authorized repair scope.

Compare the actual diff with the accepted design. For interface, storage or consequential
flow changes, follow [design changes](../../references/design-changes.md) and verify approval for each delta.
An unapproved delta blocks delivery even if tests pass. Report the missing decision. When
asked to resolve it, prepare a concrete proposal and obtain approval before applying it.
For `start-review`, preserve its review-only history and record the actual decision in the report.
Run `design-check` on the whole actual diff, including generated/untracked files. Runtime completion
rechecks contracts and approval even if `findings` is empty. Explain unsupported files and semantic
limits; a passing syntax scan does not establish unchanged behavior.

Apply the conditional [behavior review](../../references/behavior-review.md). Inspect
`design-check.review_requirements`: changed loops require a partial-failure assessment;
recognized dependency calls require tracing outcomes to the actual producer. Follow relevant
unchanged repositories read-only when the conversion happens there. Add applicable risks the
syntax scan misses. Record `details.behavior_review` with an independent oracle, concrete
consumer/producer anchors, executed counterexamples and the actual mock boundary. A test that
asserts the old behavior is not an independent oracle. Explain genuine inapplicability with
code evidence; missing critical evidence blocks review even with passing checks and no findings.

Reassess [engineering budgets](../../references/engineering-budgets.md) against the actual diff.
Reuse intake's assessment when unchanged; supply `details.engineering` for corrections or
`start-review` without intake. Do not drop accepted checks or treat functional success as cost evidence.

If the user asks to review existing changes and no task exists, configure actual project checks
and use `start-review --goal ... --base <explicit-baseline> --acceptance ...`.
Read the returned `review_context` instead of requiring absent intake or plan reports.
Do not create development-stage reports for work that happened outside this workflow.
For a read-only review with unresolved blockers, first save the report
with findings and reproduction evidence, then `fail review --reason "blocker and report path"`
and report the findings. Do not submit a passing result or make unrequested repairs.

Read `professional_method` from `next`. For `builtin`, perform the review below directly;
do not prepare a second capability invocation or launch another host session. For a selected
professional provider, use [capability handoff](../../references/capabilities.md):
`use-skill review --reason ...`, then `record-skill review --result ...`.
Confirm that reused native findings cover the current revision and scope. Carry host-native
or professional review findings into the final Harness report rather
than performing a second full review to normalize them. Resolve findings and refresh affected
evidence before finalizing; code changes after completion require reopening review.

Read intake acceptance, planned verification and any selected design/scenario artifacts; review the diff from the recorded base SHA through HEAD and all relevant staged, unstaged and untracked changes. Light tasks use their compact approach and verification, without requiring missing design documents. Assess changed behavior and its necessary context; avoid unrelated historical cleanup. Cover correctness, security, concurrency, compatibility and operational risks as applicable. Record material coverage gaps honestly.

For authorized delivery, inspect the diff, make agreed fixes and commit only intended changes before final
verification and the review report. Follow `review_preparation` in the work packet. Local
review may remain uncommitted. This ordering avoids finishing a review that the required
delivery commit immediately invalidates.

Inspect `verify-plan`, then use `verify` for the selected batch. Run the critical path before
regression and packaging. Reuse eligible deterministic evidence under its declared policy;
see [focused tasks](../../references/focused-tasks.md). Do not rerun a batch merely for another
stage receipt. After fixes, reassess changed behavior and affected findings. If only Git
history changed, confirm the effective diff/inputs, reuse eligible checks and bind a new
report to current HEAD; do not restart the complete investigation or full semantic review.

Trace the accepted journey through its final observable side effect. Check the oracle and actual
environment for each step: file replay, source inspection and compilation cannot prove OS control,
background lifecycle or external persistence. Error-reporting/partial-output tests do not prove a
successful product outcome. Preserve unexecuted steps as pending or explicitly user-waived.

Write the report with an explicit findings array, code/evidence anchors and all required check receipt IDs. Complete `review` only with no unresolved blockers and fresh successful checks. A check's exit code establishes command success; assess whether its assertions actually cover the intended behavior.

If verification cannot converge within the retry budget, fail the stage with the observed cause and required decision. Do not increase limits or replace tests with no-ops to pass the gate.

Submit the stage result body with `submit --result FILE`; envelope fields and current command receipts are generated by the core. Continue with `next`.

For `profile=codex`, apply the shared [acceptance and verification contract](../../references/codex-workflow.md).
Keep command, agent and human evidence distinct; reuse that contract instead of loading another copy.
