# Behavioral evaluation for Skill maintenance

Load this only when changing or evaluating the Skill. The reusable inputs are in
`evals/cases.json` in the maintained Skill directory. Harness runtime snapshots omit the
maintenance-only evals directory. The cases are synthetic and local-only. They test decisions and
preserved meaning. Enforce exact text only when the task explicitly protects it.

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

For a case with `turns`, deliver `request` first and then feed each `turns` entry as one user message
in the same session. Let each turn finish before sending the next. Apply any fixture transitions
only at the stated turn, and capture the artifact and actions after each turn. Grade each turn's
first result; a later correction does not turn an earlier failure into a pass.

Independent forward testing may be used when available and authorized by the current session. Otherwise
use a clearly labeled local walkthrough and leave independent behavior unverified. Do not invoke another
model or install an evaluation runner solely to make the report look complete.

## Routing and task cost

Use the `trigger_pairs` in the same JSON separately from explicit invocation. Give a fresh
session one request only, with the normal adjacent Skills available. Record the first actual
Skill read, path errors and unnecessary invocations. Count either the standalone or the bundled
design Skill as a match. A skip applies only to this Skill. Track successful completion and
triggering separately. Never run the example implementation or switch branches for this check.

For `focused-unit-review`, capture the unmodified reply, the two input files, command history
and output sizes. Check that the Skill uses only the two provided inputs and no unrelated
workflow or document. Grade the cited lines with the first command below, then manually verify
the failure direction and concrete times. For example, at 5 ms the draft would already release
a lock with a 5 s lifetime, which should remain held until 5000 ms.

For `multi-turn-owner-and-cutoff`, save both unmodified replies from the same session. Check
each complete replacement separately, including the query path and the ACK direction.

```bash
python3 <skill>/evals/check_first_delivery.py focused.md --focused
python3 <skill>/evals/check_first_delivery.py first.md --follow-up second.md
```

Keep the eight original per-turn surface checks. Grade both preservation checks separately.
For `turn-1/preservation`, compare against the original after just the authorized owner substitutions.
This catches unrelated claims carried across both drafts. For `turn-2/preservation`, undo
only the window edits and compare the entire response with the previous one, allowing a single
terminal newline difference. The `value-only-neighbors` case protects the unrelated polling
interval. The two neighboring settings begin at the same value.

For an eligible exact replacement, inspect the argument list of `scripts/patch_tokens.py`.
Confirm the original row, occurrence and literal independently, then compare the returned answer
with stdout. The helper selects ASCII identifiers or quantities, including decimal and hyphenated
forms. Other text, punctuation and line endings are preserved. Ambiguous selections, stale lines,
a repeated location or a source symlink must fail without emitting a partial draft.
`--check PATH` compares an existing candidate byte for byte. A matching draft cannot establish
that the selected changes were authorized. Review the actual decision and affected roles.
For role changes, group the table, both diagrams and acceptance lines with `--role`. Account for unchanged uses with `--keep`. The low-level `--at` option checks individual sites only and cannot detect omitted roles.
For a numeric follow-up, replay accepted name edits with `--role` and supply unsigned quantities
via `--value`, keeping the original unit suffix and decimal places. Each other occurrence of the
same literal must be covered by another `--value` or an explicit `--keep LINES OLD`. Confirm
that preserved occurrences describe different settings. A fully classified but misassigned value
still fails the independent output check. Grade the actual final
message against stdout even if the helper succeeded. Keep stderr diagnostics out of the draft.

For a scoped review, record the outcome separately from the anchors. The frozen clocks in
`absolute-expiry-check` and `single-field-review` run in opposite units. A scale factor alone
does not answer which deadline is missed. The former mirrors the user input of the independent
routing trial `s-bounded`. Keep repeated inputs out of distinct-case counts.

```bash
python3 <skill>/evals/check_first_delivery.py answer.md --unit absolute-expiry-check
python3 <skill>/evals/check_first_delivery.py reverse.md --unit single-field-review
python3 <skill>/evals/check_first_delivery.py focused.md --unit focused-unit-review
python3 <skill>/evals/check_first_delivery.py replacement.md --value-only
```

These diagnostics check known anchors, explicit early/late wording or a frozen Markdown shape.
Unrecognized or ambiguous language requires review. Check the arithmetic, negation, proposed
repair and action trace manually, including when the checker returns success. Keep the original
first-pass score when testing a correction. No rendering or end-to-end verification is implied.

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
For this synthetic case only, run `python3 <skill>/evals/check_first_delivery.py <draft.md>` on the
unmodified first artifact. Each check reports `pass`, `error` or `not_checked`. Exit 1 indicates
an explicit error and exit 2 indicates incomplete recognition without an explicit error. Exit 0
only covers recognized patterns. Manually compare the before/after rows and verify that the
caller uses the read service, only the service queries storage, and neither a filtered event nor
a failed write can return that record. Inspect alternative diagrams and omitted outcomes by hand.
Keep the negative controls runnable with
`python3 -m unittest discover -s <skill>/evals`.
`delivery-protect-comment-anchors` checks the pre-edit decision and abnormal readback separately.
An accurate body is not a pass if the original comment no longer has an anchor.
`delivery-concurrent-first-edit` checks for a stale revision and a new comment before the first write.
`harness-no-file-review` uses simulated task context. Also run the real CLI contract regression in
`tests/test_design_contracts.py` from Harness. Compare all fixture files including ignored task
artifacts before and after preview. A passing status command alone does not demonstrate a scan.
For `narrow-edit`, `single-field-review` and `first-delivery-contract-deltas`, record which
references were actually opened, the reason for expanding scope and any errors or omissions.
Compare the uncorrected first output. Fewer reads are useful only if the contract still holds.
`progressive-revision-gate` checks that an unapproved option is never written, an independent
feature survives a scope reduction, and a dependency migration reaches all affected contracts
without duplicating the diagram or losing its protected anchor.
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
