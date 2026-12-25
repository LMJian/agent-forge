# Review the draft before first delivery

Use this for a new design or substantial revision. This is an internal content review, not a user approval
step, fixed document outline, separate report, or mandatory JSON artifact. For a narrow edit, apply only
the affected questions. Keep one primary explanation for each concept.

## Read the opening on its own

Read only the background, overview, and change scope. For a cross-component design with meaningful
dependencies and call order, inspect both diagrams or their documented source fallback. Find where
the reader can answer each applicable question. Put missing answers in the opening before reviewing
the detailed design.

| Reader question | Evidence to find in the opening |
| --- | --- |
| Why does this change exist? | The user scenario, existing capability, specific gap, and intended result. |
| How are the modules connected? | The entry point, responsibilities, state owner, and direction and purpose of the dependencies. |
| How does the main scenario reach its result? | The call order, origins of consequential inputs, important state changes, and what the caller or user observes at each completion point. |
| What will change and why? | Check each code change in its Spec row or paragraph. It names the component, the changed behavior, and the reason together. The Spec separates code work, contract updates, configuration, and reuse or integration. |
| How will the work be completed? | The Plan names the owner, prerequisite, and expected observable result for each relevant phase. |

Compare the diagrams, Spec, and Plan. Check that the same component owns each key action or state
change, the call order follows the dependencies, and the Plan covers the Spec's work. Repair any
mismatch where the reader first encounters it. Use the smallest representation that answers the
questions for the current scope.
Keep the worked example and the evidence for the key checks in working notes, as described in
[the revision gate](revision-gate.md). Do not label a check complete just because the document
contains the corresponding section.

In the detailed design, trace the same scenario through its consequential failure paths. Identify
unresolved decisions and evidence gaps with their consequence, next action, and required milestone.
Keep accepted decisions settled and distinguish candidate work from deployed capability.
Check contract examples against their actual types, serializers and consumers using
[contract representation guidance](section-guide.md#sources-of-truth-and-contracts). A field inventory
alone does not establish nesting, wire encoding, storage lifetime or the deployed consumer mapping.

Do not hand off until these checks pass where applicable:

- The opening and diagrams explain the change without a historical walkthrough or prose that
  repeats the diagram. The reader can tell what is outside this release.
- The [field deltas](section-guide.md#field-deltas) show exactly what changes and what is reused,
  including changes to allowed values and behavior under an unchanged wire schema.
- Each new configuration, state or index fills a demonstrated gap. Existing defaults, proposed
  values and open decisions are distinct. For a filter or classifier, show one hit, one near miss
  and the result when it cannot decide.

## Contract readback

When an existing event gains a new write or read path, derive two small checks from the inputs
before drafting. Use them to build the contract table and sequence, then reopen those exact parts
of the saved or proposed artifact and compare against the inputs:

1. **Before → after at each boundary.** For each moved or newly supported value, identify its
   input boundary and each affected downstream boundary separately. Use one owning table with
   `boundary / field | before | after | delta` or equivalent columns. A value accepted both before
   and after has no input delta, even when it triggers new handling. For example, an input
   `Report.kind` already accepts `updated`; `List.records[].kind` gains `updated`. The first row
   is reuse or unchanged; only the second row has a new supported value. When the same value
   appears in another table or example, check that it is not called new at the input there.
2. **Swap just the write outcome.** Trace the same example record through the diagram twice.
   In one trace the record is saved; in the other it is filtered out or the write fails. Hold
   the later read request fixed. Verify that only the first trace can return that record. Put
   the persistent write inside the eligible branch. For a shared query reply after the branches
   rejoin, draw `Caller → Read service: existing API`, `Read service → Store: query`, and
   `Read service → Caller: matching saved records (possibly empty)`. The caller never queries
   the store directly when the inputs say there is a service API. Describe a new supported `kind` in the
   field table, not in that last arrow; the caller may receive no records of that kind at all.
   If the diagram must name a particular record in the reply, show its presence or absence
   separately. Show skipped actions as notes rather than calls.

Reread the exact field row and the final reply arrow from the actual artifact, not their prose
captions. Replace an unconditional reply naming the new record or its kind with the shared
reply pattern. Correct mismatches in place, then read those locations back again.
Keep this working trace out of the published draft unless it adds information for the reader.

## Apply the writing rules to the whole requested scope

Apply [writing-style.md](writing-style.md) to prose, tables, examples and diagram labels together.
Check understanding and preserved meaning, not word counts or compliance slogans. Keep coherent
paragraphs and remove repeated field explanations. Distinguish accepted, persisted, notified,
applied and completed states; bounded retries do not guarantee eventual delivery. Place unresolved
contracts and evidence gaps beside the behavior they affect without repeating the whole policy.

Do not put this checklist or a language-compliance slogan into the design. Do not claim formal STE
certification. Follow [delivery.md](delivery.md) after content review; publication/readback and semantic
review establish different things.

## Rechecks and stopping

For “check and fix” requests, review all requested dimensions in the current revision and repair each
observed issue in one cohesive pass. Do not limit a whole-document review to last time's sample sentences.
Then check affected connections and the delivered content. If a later recheck has unchanged content,
reuse the prior substantive review after verifying applicability. Report no new findings when justified;
do not create another version merely to show activity. A later business decision may still require an
update without making the current, explicitly bounded draft defective.
