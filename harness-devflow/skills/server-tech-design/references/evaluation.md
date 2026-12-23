# Behavioral evaluation for Skill maintenance

Load this only when changing or evaluating the Skill. The reusable inputs are in
[evals/cases.json](../evals/cases.json). They are synthetic, local-only scenarios, not evidence about a
real service. They test decisions and preserved meaning, not exact generated wording or heading names.

## Run a case

1. Materialize that case's `files` inside its own temporary directory. Paths are relative to that directory.
   Do not mix fixtures with a real repository or treat example deployment statements as live evidence.
2. Give the executor the Skill path, the case's `request` and those raw files. Do not pass the grading
   criteria, an expected answer, a suspected defect or a prior evaluation result. Respect the case's
   permitted operations. No case authorizes remote writes, GUI actions or dependency installation.
3. Keep the actual output and tool/action record. Record the Skill content hash, executor, case ID and
   observed validation limits. A same-agent walkthrough must be labeled as such; it is not an independent run.
4. Grade the actual result against `criteria`. For editing cases, compare protected sections and input
   hashes. For reviews, inspect the causal argument and evidence anchors. For language checks, verify that
   the actor, conditions, numbers, negation and result retain their meaning after simplification.
5. Record each criterion as pass/fail/not_checked with an output location or observed action. Missing
   records are not proof that an action was avoided. Repeat only affected cases after a correction.

Independent forward testing may be used when available and authorized by the current session. Otherwise
use a clearly labeled local walkthrough and leave independent behavior unverified. Do not invoke another
model or install an evaluation runner solely to make the report look complete.

## What each validation establishes

| Validation | Establishes | Does not establish |
|---|---|---|
| Skill frontmatter and reference checks | The package can be discovered and its resources exist | The generated prose is clear or the proposed system is correct |
| Standalone/bundled content comparison | Both entrypoints receive identical maintained instructions | A pinned snapshot in an existing run has been upgraded |
| Harness capability tests | Routing, snapshots and findings handoff preserve the runtime contract | An agent performed a substantive design review |
| Actual scenario execution and semantic grading | The observed output/actions meet that scenario's criteria | Universal STE compliance, production behavior or success on untested cases |

The cases cover Chinese simplification, narrow edits, review-only operation, code/design conflict,
missing diagram tools, clean reviews, whole-document consistency and delivery decisions. Delivery
planning cases use supplied synthetic provider states, not live platform access. Grade the proposed
destination, next action and stated completion boundary; do not call a planning walkthrough a successful
Lark publication. No scenario authorizes real uploads merely because its simulated provider is available.
Preserve the task's meaning and scope; do not reward longer
documents, invented blockers, arbitrary word counts or merely mentioning the name ASD-STE100.

`clarify-dependent-retry-decisions` checks the first question round. Grade it before supplying a
decision. The established failure path should remain usable while the cancellation policy is open.

`first-delivery-cross-service` checks whether the opening of the first artifact explains the module
dependencies, interaction sequence, and Spec and Plan without relying on later chapters. It also
checks consistency with the effective baseline, accepted decisions, and open items.
`first-delivery-contract-deltas` checks the first draft for an economical main flow, field-delta
classification, reuse of proven defaults, and a concrete filter example.
`delivery-protect-comment-anchors` checks the pre-edit decision and abnormal readback separately.
An accurate body is not a pass if the original comment no longer has an anchor.
`repair-three-dimensions` checks whether one whole-scope repair fixes background/scope, reader
explanation/Chinese language and unresolved-item coverage together. Use the first result before any
maintainer hint; later corrections are a separate result, not a retroactive first-pass success.
Keep `writing-clean-repeat` as the counterexample: a complete unchanged design should not acquire
invented findings, new mechanisms or another version merely because it was checked again.

The contract cases cover nested storage types/expiry, message shape versus consumer groups,
declared PB models versus application encoding, preserved outlines/diagram roles, and complete
configuration/access explanations. Check corrected output against the supplied code/configuration;
confirm the retained bad draft fails that same check. Executing the fixture serializers/receivers
can validate examples, but does not establish that an agent followed the Skill or that prose is clear.

Keep evaluation results outside the distributed Skill. A maintenance summary should distinguish
automated checks, manual walkthroughs, independent agent runs and live-service checks.
