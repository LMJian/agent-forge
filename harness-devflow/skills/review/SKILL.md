---
name: review
description: "Review changes for an active Harness task or an explicitly requested Harness review of an existing diff."
---

# Code review and verification

For an existing diff without a task use [review entry](../flow/SKILL.md#start-or-resume).
Use the latest packet's `review_context` or accepted intake, tasks and selected designs.
For read-only reviews preserve the diff. Save findings and reproduction evidence before
`fail review --reason "blocker and report path"` when unresolved blockers remain.

Review the complete diff against the recorded base, including staged, unstaged, generated
and untracked files. Use `review_scope` in the packet. Run `review-scope` for required item
details or after edits. Inspect unscanned paths. For MR, instrumentation or compatibility
risks follow [scope and CI checks](../../references/review-scope.md). Check previous failures,
release evidence, counterexamples, metadata drift and affected consumers. For observation
compare with baseline under disabled, failing and timed-out reporting.

For `professional_method.provider=builtin` review directly. Otherwise use
[capability handoff](../../references/capabilities.md). Carry findings covering this revision
and scope into one report. Apply relevant [review criteria](../../references/review-criteria.md)
including correctness, security, concurrency and compatibility. Flag obsolete code and tests
against current requirements. Repair only within scope.

Run `design-check` for the full diff. Explain unsupported files and coverage limits. Unapproved
interface, storage or material flow changes block delivery. Follow [design changes](../../references/design-changes.md)
including review-only decisions. Inspect `review_requirements` and risks the scanner missed.
For changed loops assess partial failure. For dependency calls trace outcomes to actual
producers, including unchanged repositories read-only. Record applicable
[behavior evidence](../../references/behavior-review.md) with production anchors, executed
counterexamples, independent oracle and mock boundary. Critical gaps block completion.

Reassess [engineering budgets](../../references/engineering-budgets.md) against actual changes.
Reuse intake when unchanged. Supply `details.engineering` for corrections or standalone review.
Keep accepted checks. Functional success alone cannot establish cost.

Follow `review_preparation` for authorized remote delivery. Verify final code after fixes.
Reuse eligible evidence and reassess affected findings. A history-only change needs a new
binding after checking effective inputs. Trace each accepted outcome to its final side effect.
Inspect the actual environment, outputs and oracle. Build, partial results or error handling
alone cannot prove success. Keep unexecuted cases pending or explicitly user-waived.

Submit [one review result](../flow/SKILL.md#results) with explicit findings and evidence
anchors only with current passing checks and no unresolved blockers. Fail with the observed
cause when retries are exhausted. Preserve assertions and retry limits.
