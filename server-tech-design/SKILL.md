---
name: server-tech-design
description: >-
  写、改、评审服务端技术方案，核对接口表、时序图、存储和回滚。Draft or review backend designs,
  RFCs and contract changes, including focused spec checks and follow-up revisions.
  Skip code-only review, existing-code tracing, test-driven development and plain translation.
---

# Server-side technical design

Resolve links from this Skill directory. Identify the requested deliverable and apply the user's
latest constraints first. A review or feasibility question alone authorizes no edits, publication,
implementation or workflow changes. Standalone tasks do not require Harness.

## Take the shortest applicable path

For a small local request, use the supplied evidence first. Read the affected lines with their
numbers in one pass if needed. Skip repository discovery, templates, unrelated references and
full-draft checks. Stop when the requested judgment or edit and its direct effects are clear.

- **One field or contract question.** Start the answer with both verified locations
  (`design-file:line` and `contract-file:line`, or exact document anchors). State the mismatch,
  triggering input, impact and smallest correction. For units or thresholds, substitute a concrete
  value into the existing comparison and the corrected one. Show when each fires. If a location
  cannot be established, say which evidence is missing. Check other references to the field only
  if its meaning changes, and flag impacts beyond the requested scope.
- **Wording only.** Preserve terms, actors, numbers, conditions, negation and technical meaning.
  Return the requested edit. Expand only for an ambiguity or requested language standard.
- **Full review.** Use [review output](references/review-output.md) for severity and evidence.
  Lead with consequential findings. Verify affected assumptions, contracts, diagrams and failure
  cases. For a clean review, state coverage and remaining gaps. Only edit when asked.
- **Draft or revise behavior.** Continue below. On a follow-up, start from the latest accepted
  draft and apply just the changed decision. Keep the user's ordering and protected content.
  For a format-preserving edit, change only the affected tokens, even inside a changed line.
  If a new value keeps the same boundary semantics, retain the original wording. Compare the
  result to the previous draft for any incidental rewording before returning it.

**Scope applies to every path.** With no file writes, respond in chat. Skip caches, saved
fallbacks, stage transitions, publication and ignored artifacts. For an existing Harness task,
`status --packet` with Python `-B` and `GIT_OPTIONAL_LOCKS=0` previews context only. Do not run
`design-check` in that mode, as it writes a scan. Reuse a scan only if base, inputs and scope
match. Otherwise inspect the relevant diff in memory, state the missing coverage and keep the
gate pending. A prohibition on product edits still permits authorized review artifacts.

For any online edit or edit plan, including the first patch, apply
[annotation protection](references/delivery.md#protect-review-annotations). Immediately recheck
the revision, affected blocks and threads. Rebase content on drift and preserve all comment anchors.
Bind the revision when supported. Otherwise reread just before writing, disclose the remaining race
and avoid any replacement that could lose concurrent edits.

## Establish the effective design

1. Identify the business goal, audience, existing capability, gap, agreed limits and one
   representative scenario. Use accepted changes and dated follow-ups over stale summaries.
   Separate observed behavior, proposed changes, estimates and actual verification. A later
   question, candidate dependency or example number is not an accepted decision.
2. For repository-backed drafts or proposed behavior changes, use [baseline discovery](references/recon-inputs.md).
   Prefer supplied reports and Harness inputs, then the consumer project's declared locations,
   `.artifacts/` and `.harness/runs/*/artifacts/`, including hidden or ignored paths within scope.
   Match repository, task, branch and source version. Check relevant linked evidence and uncommitted
   changes. Carry forward retain/replace/remove decisions, validation scenarios and unresolved gaps.
   Verify only missing or changed facts directly. Preserve the baseline and anchor claims to exact sources.
3. Resolve key terms, ownership, routing, defaults, failure and recovery before choosing headings.
   Reuse an existing mechanism when it meets the requirement. Justify new state, configuration,
   indexes or retries against a concrete gap. For an unresolved choice, offer a recommendation
   and trade-off, defer dependent questions and continue independent work. Reuse settled decisions.

## Keep the draft consistent

Use the [revision gate](references/revision-gate.md) before drafting and before delivering a
cross-component design or behavior change. Reapply the affected checks when scope or dependencies
change. Keep the working checks out of the deliverable.

- **When responsibility moves, replace the endpoint of the existing action.** If X sends to
  Y and Y replies to X, moving that action and reply to Z gives X → Z and Z → X. Preserve the
  original action labels. Never insert a new hop back to Y or infer a storage role from its name
  without evidence. Keep Y's other roles unchanged. Verify sender, receiver and direction in
  each actual dependency arrow and sequence message against the owning table row. Recheck examples,
  failures, rollback, acceptance boundaries and old aliases. Name the new owner and evidence
  location in the handoff when permitted.
- Teach an engineer with about two years of backend experience and no domain background unless
  the user specifies another audience. Follow [writing guidance](references/writing-style.md)
  for drafting and readability work. Apply its Chinese ASD-STE100 core principles to prose,
  findings and diagram labels. Put the problem, solution, scope and main flow first.
- Select relevant [sections](references/section-guide.md). For a cross-component change that
  needs both views, place the dependency diagram, core sequence and change scope (Spec and Plan)
  together near the front. Share component names and one scenario across them. Show recovery in
  the sequence when it matters. For a small change, a single flow may suffice. Use a required
  template when supplied, otherwise [this template](references/template.md) is optional.
- Give each changed contract its own [field-delta table](references/section-guide.md#field-deltas).
  Distinguish additions from reused fields with new values, mappings or behavior. Explain
  callers, lifecycle and changes to wire schemas, keys, tables and value shapes. For a new
  history read path, check [saved and filtered outcomes](references/first-delivery-review.md#contract-readback)
  before drawing. Keep constraints near the affected decision. Avoid duplicating the diagram in prose.
- Consolidate edits in the owning sections. Repair references and preserve open decisions with
  their consequences. Before handing off a new or substantially revised draft, check its actual
  contents against the [first-delivery review](references/first-delivery-review.md) and applicable
  [engineering checks](references/review-checklist.md). Check [diagrams](references/diagram-checks.md)
  separately for source, syntax and visual inspection. Report unverified steps. Missing tooling
  does not authorize installs, GUI access or publication.

## Delivery and approval

Honor explicit output and write limits. For new documents or conversions, resolve the
[destination](references/delivery.md) early. Default to Lark/Feishu where authorized and available,
otherwise save a Markdown fallback when allowed. Preserve existing locations. Read back affected
content and resources. Report the actual endpoint, meaningful gaps and next decision.

Obtain explicit user approval before implementing a material API, storage or core-flow change,
including a newly discovered deviation during coding or review. Describe reason, scope, affected
contracts, impact and validation. Continue independent work. Reuse existing approval for unchanged
scope. An implementation request alone cannot approve an undisclosed expansion.

When invoked by Harness, follow the supplied operation, input artifacts and output directory.
Return the design or findings to the owning stage, without advancing workflow state or implying
approval. Keep a separate review invocation. When artifact writes are allowed, use `design-check`
for code changes, inspect unsupported files and semantic limits, and include the scan with the
actual decision in existing stage evidence. It cannot authorize an edit. A shared draft may
cover multiple modules. Load [evaluation cases](references/evaluation.md) only for Skill maintenance.
