---
name: server-tech-design
description: >-
  Draft, review, structure, and improve server-side technical designs (服务端技术方案 / TDD / RFC).
  Use for backend design decisions, design reviews, and making technical proposals clearer and
  more focused. Covers the core flow, contracts, relevant risks, monitoring, and rollout without
  imposing a fixed chapter inventory. New documents default to Lark/Feishu with a Markdown fallback.
  Prefer this skill over generic document writing for backend designs.
---

# Server-Side Technical Design

Help a reviewer understand **what changes, how it works, why the important decisions are sound,
and how to verify and recover it**. Allocate detail according to the decisions the reader must make.

Resolve references relative to this SKILL.md. The same method applies standalone or inside a Harness
capability invocation. When a Harness request is supplied, follow its operation (draft or review),
input artifacts and local output directory; a shared design may cover several modules. Return
documents/findings to the stage wrapper; do not change workflow state or imply user approval.
Standalone design work does not require starting Harness.

**Check write scope first.** If no file writes are allowed, keep the review or draft in the
conversation. Skip saved fallbacks, publication, workflow transitions and artifact creation,
including ignored files under `.harness`. For an existing Harness task, use `status --packet`
only if context is needed (use Python `-B` and `GIT_OPTIONAL_LOCKS=0`). This previews task
context only. Do not run `design-check`, which always writes a scan. Reuse a scan only after
matching the base, current inputs and scope. Otherwise inspect the relevant diff in memory,
report the missing scan and its coverage limits, and leave the gate pending. A restriction on
product code alone still allows an authorized local review artifact.

## Operating principles

- **Write as an experienced backend engineer who can teach.** Unless the user specifies another audience,
  assume about two years of business-backend development experience and no knowledge of this business domain.
  Follow the [reader and explanation guidance](references/writing-style.md#reader-and-explanation-guidance):
  explain what the subject is, why it matters and which problem it solves before moving from intuition to mechanisms.
- **Establish the core solution before choosing headings.** A polished outline cannot repair an
  incomplete flow or an unresolved source of configuration, identity, or routing.
- **Review dimensions are not mandatory chapters.** Check the relevant engineering concerns internally;
  organize the document around the change. When updating an existing document, keep its chapter order
  and organization unless the requested scope includes restructuring. Correct the owning sections
  and their connections; do not override an explicit instruction to preserve the outline.
- **Keep consequential constraints visible.** Correctness, security, compatibility, and rollout constraints
  belong beside the decision or flow they constrain. Move exhaustive implementation detail to a reference
  or appendix when it would interrupt understanding.
- **Separate evidence from intent.** Distinguish existing behavior, proposed changes, estimates, and verified
  results. Do not turn an illustrative number, example configuration, or planned test into a confirmed fact.
- **Respect the requested operation.** A review or explanation does not automatically call for editing a
  document, changing code, publishing configuration, or starting a larger development workflow.
- **Write Chinese prose with controlled language.** Apply the ASD-STE100 core-principle requirement in
  [writing-style.md](references/writing-style.md#chinese-controlled-language) to drafts, revisions,
  review findings and diagram labels. Check each affected paragraph before delivery; preserve technical meaning.

## Workflow

### Choose the smallest useful scope

Use this page as the starting point. Open linked sections only for the applicable work below.
For a narrow local task, apply the writing principles above and stop after the affected check.

| Task | Start with | Expand only when needed |
|---|---|---|
| Wording only | Requested paragraph and protected terms, numbers and conditions | Nearby definitions for ambiguity or the relevant writing-style section for a style requirement |
| One field or focused review | Affected row plus the authoritative declaration, requirement or call site | Related examples and diagrams if the meaning changes. Report location, trigger, impact, evidence and correction inline |
| New design or substantive revision | Requirements, accepted decisions and affected baseline | Follow the workflow below for changed dependencies, contracts, diagrams and first delivery |

For a unit mismatch, cite the exact row and work one boundary value through the actual
comparison with each operand in its declared unit. Derive early or late behavior from the result.

For any online edit or edit plan, including the first patch, use
[annotation protection](references/delivery.md#protect-review-annotations). Recheck the affected
blocks and thread anchors against the latest revision. On drift, rebase the content and preserve
all threads. Use a revision precondition when available. Without it, reread immediately before
writing, disclose the race and avoid any replacement that could lose edits.

Reuse existing evidence and skip
unrelated templates, reports and full-draft checklists. A narrow review that uncovers a wider
contract conflict should flag its impact without expanding the authorized edit.

For a new document or a requested conversion, resolve the destination early using
[delivery.md](references/delivery.md). Default to Lark/Feishu when available; honor explicit output
formats and local-only constraints. Keep drafting useful content when remote delivery is unavailable.

### 1. Establish the problem and the core solution

For a repository-backed draft or a change to the proposed behavior, first discover the relevant
existing baseline using [recon inputs](references/recon-inputs.md). Prefer explicitly supplied
reports (including a Harness request's `input_reports`/`input_artifacts`), then project-declared
artifact locations and the consumer repository's `.artifacts/` and `.harness/runs/*/artifacts/`,
including ignored/hidden files. This applies in a fresh session even when the user does not mention
`brownfield-recon`; do not rely on conversation memory. Resolve paths from the consumer repository,
not this Skill's installation directory.

Select reports by repository, task/scope, branch and source evidence, not modification time alone.
Read the selected entry report and its relevant linked artifacts; check changes since its baseline,
including uncommitted changes, before reusing consequential claims. Carry forward retain/replace/remove
decisions, validation scenarios and phase-specific gaps. Investigate only missing or changed facts.
If no applicable report exists, inspect the necessary code directly; neither recon nor Harness is a
mandatory prerequisite. A wording-only edit can reuse the existing document's established inputs.

Use the supplied material and relevant repository or document evidence to identify:
- The current problem, intended outcome, audience, and scope of change.
- A one-sentence proposed solution and the few decisions that determine its behavior.
- One concrete example that traverses the main flow, including the relevant changes and failures.

For a design handoff, establish the effective inputs before drafting: business goal, current capability
and gap, latest accepted boundaries, affected components, and remaining decisions. Read relevant dated
addenda and linked follow-ups; an old report's opening conclusion may have been superseded. Missing
background in a recon report is a gap to repair from the supplied requirements, not permission to start
the design with implementation details. Do not ask the user to decide again what the conversation settled.

For a new cross-component design or any revision that changes behavior, follow the
[decision and revision gate](references/revision-gate.md) before drafting and before writing to the
delivery target. Capture only consequential decisions and the proof of the applicable checks; this
record is working material, not another chapter.
On each later turn that changes scope or a dependency, reread the revision gate against the
current draft. If an actor changes, extract the old and new responsible components from the
evidence before editing. After editing, reread the actual draft and search for the old component,
role labels, and route literals; fix references that still assign the moved action to the old
owner. In the handoff, name the new owner of the moved action and where it was checked.

Trace where the inputs come from, who owns the state, how the target or version is selected, and what
happens when a step fails. For a configuration-driven service, discovery, loading, use, updates, and
withdrawal may be useful checkpoints; use only those relevant to the change.

Resolve consequential gaps before treating the solution as settled. Check the code and available
evidence for facts, and reuse decisions the user already made. If a design decision needs the user,
ask only the questions that can be answered now. For each, give a recommendation and the trade-off
that affects the design. Wait for that decision before asking questions that depend on it. Continue
independent work, and skip the interview when scope and contracts are already clear.

Check ambiguous business terms against the code and project vocabulary. Record confirmed meanings
and choices where they apply in the current design or in an applicable existing decision record.
Mark unanswered questions and the behavior they affect as open. In a review-only task, report those
gaps as findings when relevant and follow the requested review scope.

Before adding configuration, state, an index, or retry/recovery logic, trace the existing mechanism
and defaults. Reuse what meets the requirement. Include a new mechanism only when you can name the
gap it fills. Label proposed values and keep unresolved or later requirements out of the agreed scope.

For changed interface or storage contracts, give an explicit [field-delta table](references/section-guide.md#field-deltas)
per affected contract. Distinguish field additions from new values, mappings or behavior on reused
fields. State whether wire schemas, tables, keys or value shapes change. Keep the caller, lifecycle
and affected flow explicit; say when interfaces or storage are unchanged.

Obtain explicit user approval of material API, storage or core-flow changes before their implementation,
including deviations discovered during coding or review fixes. Reuse prior approval for unchanged scope;
a general implementation or push request does not approve an undisclosed expansion. Prepare a concise
proposal naming the reason, scope, contracts, impact and verification, then wait for the actual decision.
Preserve the user's chapter organization and update the owning sections together. An after-the-fact
document update is not prior approval. Routine wording edits and internal refactors preserving accepted
contracts do not need another decision. Standalone design/review still does not start Harness or authorize
product edits. When invoked by Harness, return the proposal to the owning stage: development uses
its existing design approval gate; a review-only task records the real decision in its review report.
When Harness owns the task and artifact writes are allowed, run `design-check` on proposed or
actual code and include the scan in existing approval evidence. Inspect unsupported files and
semantic limits. A scan cannot authorize code edits or replace the actual user decision.

### 2. Draft the overview and change scope first

For a cross-component design where both dependencies and call order matter, draft the module dependency
diagram, core interaction sequence, and change scope (Spec and Plan) together. Use the same scenario and
component names across them. Put these near the front after the problem statement, before interface and
implementation details. Use [section-guide.md](references/section-guide.md#build-the-reading-path)
for the contents of each view.
Deliver both views when each answers a different question. Show restart and resumption in the
sequence when recovery is the purpose; distinguish acceptance from the final commit and result.
For a new history path, read the [contract readback procedure](references/first-delivery-review.md#contract-readback)
before drawing. Use its saved-record reply pattern for shared query replies.

Use the simplest representation that answers the reader's questions for a small change.
[template.md](references/template.md) is an optional starting point. Follow any required template.
When the change is focused and no outline is required, start with a short problem-and-scope summary
followed immediately by the core flow. A single flow is enough for a simple fan-out that has no
separate dependency changes to explain. Do not put a field/scope recap before the core flow.
Then give each changed contract one owning section. Combine applicable
release checks and open items where they can be understood together. Do not add separate background,
goals, or decision-recap sections that repeat the opening. Apply the engineering checklist to the
content, not to the number of headings.
While drafting, assign each fact its home: scope in the opening, call order in the diagram,
changed fields in their owning contract, and exception/outcome in the failure or acceptance
section. Once a diagram shows the main path, do not add a step-by-step “normal path” in prose.
Do not mention unrelated historical details even to say they are unrelated. Before delivering a
focused draft, remove these duplicates from the actual artifact, not just from the chat summary.

### 3. Draft at the right depth

Read [writing-style.md](references/writing-style.md) for drafting or readability work. Lead with the
conclusion and the main flow. Keep the baseline to what exists, what is missing, and what stays
unchanged; leave historical tracing in recon unless it changes a decision. Let the diagram carry
the call order. Explain decisions and exceptions in prose rather than repeating the diagram.

Use one primary explanation for a concept, contract, or failure rule. Annotated schema, field tables,
and examples have different purposes. Follow the [contract representation guidance](references/section-guide.md#sources-of-truth-and-contracts)
for nested structures, wire formats and integration dependencies; avoid repeating full field references.

Cite the baseline entry path, relevant source version and any newly verified differences near the
decisions they support or in a short source note. Preserve the original recon files; place the design
in a separate document at the requested destination. Keep inherited assumptions and pending checks
visible without copying the full recon report or treating its readiness as design approval.
For consequential claims, use the compact evidence anchors in
[recon inputs](references/recon-inputs.md#claim-level-anchors): identify the exact code symbol/configuration
or document section and distinguish inherited evidence, current checks and proposed behavior.

### 4. Revise by replacing and consolidating

After a change, follow its dependencies through definitions, examples, diagrams, affected sections, and
references. Replace obsolete explanations, merge duplicates, and repair numbering and links. Do not
turn each conversation answer into a new paragraph or chapter. A local edit needs an affected-area check;
a changed core design needs a broader consistency pass.

Keep unresolved decisions separate from the explanation of the chosen design. Retain only open items
that affect implementation, compatibility, validation, or release; mark their consequence and next step.

### 5. Review comprehension and deliver

For a new draft or a substantial revision, perform the [first-delivery review](references/first-delivery-review.md)
on the actual local draft before publishing or handing it off. If an existing event gains a
write or read path, use its [contract readback procedure](references/first-delivery-review.md#contract-readback)
before handoff; check the table and diagram source, not the chat summary.
A narrow edit checks the affected explanation and its dependencies.
Use [review-checklist.md](references/review-checklist.md) for the applicable engineering checks, without
adding sections solely to tick boxes.

Review the whole requested scope, including terms, conditions, examples and figure labels. Correct
observed defects when corrections are requested; do not invent new findings or repeatedly rewrite a
clean document to demonstrate effort. Stop when the requested checks and authorized corrections are complete.

Deliver new design documents as Lark/Feishu documents by default. Follow
[delivery.md](references/delivery.md) for capability checks, publication boundaries, content readback,
and a saved local `.md` fallback. Explicit user destinations and required Harness artifact contracts
take precedence. Preserve existing documents' locations. Before editing an existing online document,
guard the first write and later repairs against concurrent revisions and changed anchors. Follow
[Protect review annotations](references/delivery.md#protect-review-annotations).
Check diagrams using [diagram-checks.md](references/diagram-checks.md): report source generation,
syntax checking and visual inspection separately. An unavailable renderer leaves an explicit verification
gap; it does not authorize installation, GUI use or unrelated publication. Read back final affected content.
For a full review, follow [review-output.md](references/review-output.md) for evidence-backed findings,
severity and scope. Return findings instead of rewriting or publishing the document by default.

Report what changed and any material unresolved issue. Keep the internal checklist and discarded outline
out of the deliverable unless the user requests them.

When maintaining this Skill, use the behavioral cases in [evaluation.md](references/evaluation.md).
Routine design tasks do not need to load those cases. Format checks and Harness routing tests do not
establish the quality of a generated design or review.
