---
name: review
description: "Inspect a Harness-owned task diff against its saved requirements, or an explicitly selected Harness code review. Skip general writing."
---

# Code review and verification

Use [review entry](../flow/SKILL.md#start-or-resume) for existing diffs only when Harness
was selected. Otherwise review directly. Follow `review_context` or accepted intake, tasks and
designs. Preserve read-only diffs. Save findings and reproductions before
`fail review --reason "blocker and report path"` for unresolved blockers.

Inspect the entire diff from the recorded base, including staged, unstaged, generated and
untracked files. Use `review_scope` and run `review-scope` for details or after edits.
Inspect unscanned paths. Check past failures, counterexamples, release evidence, metadata
and consumers. For MR, observation or compatibility follow [scope and CI](../../references/review-scope.md).
Compare disabled, failing and timed-out reporting against baseline. Separate retained behavior
(same input and result) from requested repairs (failing baseline and passing regression).
Preserve both observations and report gaps.

Review directly for `professional_method.provider=builtin`. Otherwise use
[handoff](../../references/capabilities.md). Consolidate findings for this revision.
Apply [review criteria](../../references/review-criteria.md) including correctness, security,
concurrency and compatibility. Flag obsolete code and tests. Repair only within scope.

Run `design-check` on the full diff. Explain unsupported files and missed risks. Unapproved
interface, storage or material flow changes block delivery. Follow [design changes](../../references/design-changes.md)
including review-only decisions. Inspect `review_requirements`. Check loops for partial failure.
Trace dependencies to actual producers, including unchanged repositories read-only. Record
[behavior evidence](../../references/behavior-review.md) with production anchors, executed
counterexamples, independent oracle and mock limits. Critical gaps block completion.

Reassess [engineering budgets](../../references/engineering-budgets.md). Reuse unchanged intake
or supply `details.engineering` for corrections and standalone reviews. Keep accepted checks.

Follow `review_preparation` for authorized remote delivery. Verify final code after fixes.
Reuse eligible evidence and reassess affected findings. Rebind history-only changes after
checking inputs. Inspect actual environment and outputs through the final side effect.
Keep unexecuted cases pending or explicitly user-waived.

Submit [one result](../flow/SKILL.md#results) with findings and evidence anchors only after
current checks pass and blockers are resolved. Preserve assertions and retry limits.
Fail with the observed cause when retries are exhausted.
