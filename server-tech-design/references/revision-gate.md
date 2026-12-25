# Decision and revision gate

Use this for cross-component first drafts and behavior-changing revisions. For a wording-only fix,
check the affected claim and its references; do not restart discovery or create process artifacts.

## Before drafting

Record the consequential decisions in working notes, with one line per decision:
`decision | accepted / discussion only / open / out of scope | evidence | affected contract`.
Keep the accepted target separate from the observed implementation and from a deployment or live
observation. Compare pinned dependency commits, not branch names alone. A newer implementation can
invalidate a reuse claim; it does not approve a change to the product contract.
If an input says a dependency is a candidate or applies only after confirmation, keep it out of the
effective baseline until that condition is met, even if the candidate's implementation is verified.

Apply only the requested delta. A question about feasibility, a proposed alternative, an example
number, and an open review comment are not decisions. A later explicit clarification supersedes
the affected decision only. “Review and fix” authorizes repairs against settled scope, not introducing
new product behavior or turning an open choice into an approved one.

## When a follow-up changes only part of the design

Use the last accepted draft as the base. If the only prior draft was returned in chat, use that
version rather than reopening the original file and losing an earlier change. Reconcile any newer
external edits before changing an online copy. Keep the earlier deliverable and write limits
unless the user changed them.

Check the smallest path through the affected views. For example, if one service writes and reads
a record and only the write moves, compare the write row, producer arrow, message recipient,
acknowledging actor and failure cases. Check the recipient of the acknowledgement as well.
Replace the moved endpoints directly and keep the original counterpart. A second write or
relay through the prior actor needs separate evidence. The read path still points to the
original service.

For a duration change, test just before and at the cutoff in the declared units. Compare the table,
examples and acceptance text. When preserving wording, identify the value by its owner, even if
a nearby timeout has the same value. Undo just those substitutions mentally. The rest should
match the last accepted draft, including punctuation and spacing. If the comparison itself changed,
update the affected boundary language as well. A field's name can stay unchanged while its meaning
or owner changes. Verify the edited draft rather than relying on an edit summary.

## Before delivery

For each changed or relied-on contract, write down where it is defined, what will be updated, and
which dependent surfaces were checked. Follow ownership and data flow, not just search terms.
For a moved consumer, check topic/tag/group and caller, payload and identity, RPC and ACL, feature
switches, ACK and retry, diagrams, and acceptance. For a removed read path, check which other entry
points, schemas, permissions, and diagrams stay unchanged. Mark an unaffected surface as such
only after checking it. Prefer one authoritative explanation and links from the other surfaces.
For moved responsibilities, extract an old-to-new map of actors, destinations, and route labels
from the evidence. Include display names in diagram labels as well as machine identifiers. Walk the
proposed diagram and each assertion against it: the broker queues, the consumer decodes and
acknowledges, the RPC caller calls, and the handler writes. Confirm these are the actual actors
from the baseline, not generic roles filled in from the old draft. Before writing, check the
entire replacement call chain, not just the changed route names. Before delivery, search the
actual draft for obsolete names from the map, including the diagram source. For every remaining hit,
distinguish historical evidence from a live assertion. “Shared consumer” is not sufficient when ownership moved:
name the component that hosts the consumer. Apply the same test to completion and rollback.

Walk one realistic example through the opening and diagrams, then through the owning interface,
storage, and validation sections. If recovery is the point of the design, show interruption and
resumption in the core sequence itself, not only in prose after the diagram. The first screen must let the reader
say what changes, what stays unchanged, and what the release excludes. For each reuse claim, name
the reused layer and the adaptation: for example, reusing a shard writer does not reuse its key
format or parser. Classify consequential fields and values using the existing field-delta guidance.
A value may already be accepted by the producer's interface and only become newly recognized by
a downstream reader or handler. Classify the delta at each boundary against that boundary's
baseline. If a field table says a value is new while the prose says it already works at the same
boundary, resolve the contradiction before delivery.

For a focused change, read the opening and each later section once for repetition. Merge sections
that repeat the same gap, scope, compatibility rule or conclusion. A table or diagram can own a
fact; later prose should add a decision, exception or verification step rather than restating it.

Close gaps at the stage where they matter:

- **Retry:** separate in-call attempts, RPC failure, business outcomes, message redelivery and
  republishing. Name the counter, what its limit includes, the terminal ACK/failure behavior, and
  any unaffected retry path. Do not infer a live limit from an SDK default.
- **Capacity:** a transport limit does not prove a downstream batch fits. Identify the owner of the
  input bound, the complete payload/token budget and overflow outcome. If measurement is missing,
  state what must be measured and what cannot be enabled until it passes. Do not quietly add
  trimming, fallback, splitting, or a limit to close the gap.
- **Recovery:** if a retry resumes after partial success, show what durable evidence identifies the
  committed version, how the pending action is derived, and what happens after retry exhaustion.
  If evidence or success semantics are not established, label the affected release path blocked
  rather than promising recovery. A proposed mechanism remains a proposal, not verified reuse.

Finish with two distinct checks:

1. **Semantic check before writing:** identify the current evidence and artifact locations for the
   changed behavior and the example outcome. Resolve contradictions or mark explicit blockers.
2. **Delivery check after writing:** read back the actual revision and check the changed contract
   surfaces, rendered diagram where available, and comment anchors independently. Keep one
   canonical current diagram. Prefer editing its existing resource or the affected nodes while
   retaining anchors; do not add a second active diagram just to avoid checking anchor safety.
   If there is no safe edit, follow [delivery.md](delivery.md#protect-review-annotations).

Keep a compact check record in working notes or the caller's existing evidence artifact. Record
the checked version, location and pass/fail/not checked. Checkboxes, successful write receipts,
and identical package bytes are not proof of semantic review.
