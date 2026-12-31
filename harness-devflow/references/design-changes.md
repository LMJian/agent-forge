# Explain and approve material design changes

Apply this contract before implementation and whenever the proposed solution changes. It applies
to every profile, autonomous work, generated code, adapters and review fixes. An optional workflow
stage does not make the user's approval optional for the changes below.

Check [compatibility provenance](review-scope.md) before requesting a design decision.
A temporary API introduced only in related unpublished changes does not establish a
previously supported contract. Keep undecided items out of accepted requirements.

## What needs approval

Compare the proposal with the latest **explicitly accepted** scope and design, not only with HEAD
or a document rewritten to match the code. Obtain approval before introducing or changing:

- An externally used HTTP/RPC/tool/callback interface: addition, removal, route, parameters,
  response, errors, authentication, authorization or observable semantics. Keeping the same
  signature does not make a changed contract internal.
- Product persistence or shared request state: tables, columns, stored JSON fields, indexes, ABase/Redis keys,
  key composition, environment sharing, TTL, encoding/encryption, or read/write ownership and
  lifecycle. A new field in an existing value is still a storage change; so is an ephemeral
  cache/receipt when other requests depend on it.
- A consequential flow or responsibility change: cross-service dependencies, new state machines,
  retries, deduplication, recovery, compatibility or rollout mechanisms that change accepted
  behavior, operational work or material read/write/fanout cost.

Only the unapproved delta needs a new decision. An actual prior approval covering the concrete
design remains valid. "Implement it", "fix the bugs", "tests passed, push", autonomy, a reviewer's
suggestion and silence do not approve an undisclosed design expansion. If scope is unclear,
prepare the proposal and ask; do not infer consent from an implementation request.

Internal helper extraction, renaming and tests that preserve contracts, storage and accepted
behavior may proceed. Do not create approval requests for routine steps or repeat settled choices.

## Give the user a reviewable proposal

For backend changes, use the bundled [server-tech-design](../skills/server-tech-design/SKILL.md)
method, including its writing, contract and diagram guidance. The Codex decision packet can carry
this design; no duplicate document is required. Follow the user's chosen destination and preserve
an existing document's chapter order. Prepare the concrete content before requesting approval.

Keep the explanation short and understandable, with enough detail to decide:

1. **Why:** the concrete failure or requirement; why an existing capability cannot satisfy it.
   Recheck reuse and necessity before proposing new state, interfaces or recovery machinery.
2. **Scope:** affected repositories/services, what changes and what is reused. Identify interface
   and storage changes explicitly, including deletions. State "接口无变更" or "存储无变更" when
   applicable, rather than leaving the reader to guess.
3. **Contracts:** name each affected endpoint and show changed inputs/outputs and behavior;
   name storage keys/tables and show changed fields/types, lifetime and reader/writer. Use an
   annotated struct or a small before/after example for nested data. A filename list or "add a
   field" is insufficient; neither is a full unrelated schema dump.
4. **Flow and impact:** explain the order of calls/state changes and relevant failure paths.
   Update affected flow/sequence diagrams when responsibilities, ordering or recovery change;
   a simple field change need not create a new diagram. Cover existing data/callers, cost and
   deployment/rollback consequences where applicable. Do not add compatibility speculatively.
5. **Verification and decision:** state observable tests and any unresolved trade-off; name the
   exact proposed change the user is being asked to approve. Distinguish planned from passed tests.

An approval message can summarize and link the prepared design, but cannot replace it with one
or two vague progress sentences. Use plain Chinese, concrete subjects and actions; scale detail
to the actual change. Keep old/new comparisons in a short approval note; the final technical
design describes the chosen solution coherently, without retaining superseded paths as active.

For example: "目前停用后 Gateway 会关订阅，但 Task 仍显示有效。建议由 Task 收到事件时复用
GetConnectorAccess 检查，拦截后沿用暂停和退订；Gateway 只保留设备授权校验。改动涉及 Task 和
Gateway，接口和存储结构均不变。下方时序说明检查、暂停、退订的顺序；验证停用、卸载和设备撤权。"
If the proposal actually needs a new field or API, describe its concrete contract too.

## Stop before the affected implementation

The following gate sequence applies to development tasks. For `start-review`, use the
review-only procedure below; that entry intentionally excludes development stages.

1. Read the accepted design and inspect the relevant current code. Prepare a local revision and
   concise decision note. While awaiting a decision, continue only independent work and read-only
   investigation. Do not first implement/generate the affected API, write a migration, run a mutating
   adapter or change business data/configuration. Isolated disposable probes may establish feasibility
   without introducing the proposed contract into product code or affecting shared systems.
2. Reuse the existing `design_approval` gate; do not add a parallel approval ledger. For Codex, enable
   it with `configure-flow --enable design_approval --reason '...'`. For other profiles, select both
   `design` and `design_approval` when needed. Do not weaken other selected stages or change branches.
   In an existing task, inspect `status` after configuration: selecting an earlier stage invalidates
   downstream results. If a command is in flight, reconcile it before changing the workflow.
3. For a changed Codex decision packet, `reopen intake --reason '...'`, revise its artifacts, scope,
   tasks and tests, then submit it and run `next`. For a separate design route, reopen `design` (or
   `intake` if acceptance/module scope changes), revise the owning sections and complete selected
   downstream design stages. Submit the concrete design approval result when requested. The runtime
   must reach `waiting_human` before affected implementation continues. Preserve prior artifacts
   as history; do not edit an accepted report in place or copy an old approval to a new revision.
4. Present the proposal and wait for an explicit decision. Record `approve design_approval --actor user
   --note '<actual applicable decision>'` only after receiving it. Quote the real decision and name
   the approved artifact/revision or bounded change. Never self-approve. Reuse approval already given
   for this exact proposal without asking again. Submission to an external approval system grants
   no right to approve or publish there.
5. Continue via `next`, preserving unrelated edits and the authorized checkout. Replan only affected
   work and refresh evidence invalidated by the change. Update the design's text, schemas, examples
   and affected diagrams together; do not wait until implementation or deployment is complete.

## Review and existing diffs

Before completing review or delivery, compare the actual diff (including generated files and stored
value definitions) with the accepted proposal. Report interface/storage changes and their approval
evidence explicitly, even when tests pass. An unapproved material delta blocks completion/push/deploy;
prepare the missing design and ask for a decision, preserving the existing code for review. Do not
silently roll it back, backdate approval, or rewrite the design to imply prior consent.

`start-review` deliberately has no development-stage history. Keep it that way: provide the concrete
proposal as a review artifact and record the real user decision in that report before clearing the
blocker. Missing design/approval is an unknown, not evidence that there were no contract changes.
Do not enable `design`/`design_approval` or manufacture historical implementation/approval records
for an existing diff. Keep the finding unresolved until the actual applicable user decision arrives;
record its scope and evidence with the resolved finding. Review fixes still wait for approval of any
new material contract before editing product code.

## Automatic contract check

Run `design-check` before declaring the scope unchanged and after related code or generated files
change. It compares the pinned task `base_sha` with HEAD, staged, unstaged and untracked files.
Rewriting the design document never replaces that baseline. Development and existing-diff reviews
use the same scanner; review-only tasks still do not create development-stage history.

The first version parses Go syntax with the local standard library, without loading modules or
executing consumer code. It detects tagged/model struct fields, interface declarations, supported
RPC signatures, HTTP registrations, storage calls, key/TTL definitions, and changes to functions
containing authorization/retry/recovery markers. Generated Go files are included; `_test.go` is
excluded. Proto/Thrift and SQL files are compared as comment/whitespace-normalized contracts, not
semantically type-checked. Ambiguous tagged structs or storage calls need an explanation, not silent
classification as harmless. Parser/tool failures block completion and delivery.

For indirect persistence, configuration files or another language, declare additional paths in the
consumer's existing `.harness/project.json`, for example:

```json
"contract_paths": {"storage": ["config/storage.json", "infra/persistence/**"], "flow": ["worker/policy.yaml"]}
```

These paths add coverage; they cannot exclude built-in Go/IDL/SQL checks. A declared file is
compared as a whole contract. Only SQL and IDL use token normalization. Other declared files
retain significant whitespace and URL text. A known standard-library operation such as
`http.Header.Get` on a typed parameter is not route registration. Unknown receivers still
need review. The report lists other changed files as `not_analyzed`. Review unsupported languages,
indirect keys, read/write ownership and cost separately. Do not call a scan a complete design review.

### Approve a proposal before editing product code

1. Prepare local JSON under the task artifacts directory. Its `files` map contains repository-relative
   names and proposed full file contents, or `null` for deletion. Paths such as `./api//event.proto`
   normalize to `api/event.proto`. Listing both in one proposal is an error. Preparing this input
   does not modify the product checkout or require a new branch/worktree.
2. Run `design-check --proposal PROPOSAL.json --output .harness/runs/TASK/artifacts/SCAN.json`.
   Exit 2 means detected unapproved changes or unknown coverage; retain the JSON report. Do not
   relax the check to obtain exit 0. Plain `design-check` scans the actual checkout.
3. Include proposal and scan in the existing approval report's `artifacts`. Add
   `details.design_changes` with `scan`, `reason`, `interfaces`, `storage`, `impact` and `verification`.
   `scan` is the report path; other fields explain the concrete design using the method above.
   Explicitly state unchanged interfaces/storage when applicable.
   In the compact Codex route, put these fields and both artifacts on intake. The automatic
   approval packet forwards them for the same validation as a separately submitted design.
   Attached proposals and scans with contract changes require these fields even on a clean checkout.
4. Submit through existing `design_approval`, wait for the actual user decision, then use existing
   `approve`. Approval binds to the exact detected changes and evidence, without a second ledger.
   An unrelated helper edit needs no new approval. Another field, key, TTL or route needs a decision.
   A replacement packet supplies the complete intended contents for each affected file, including
   any unchanged approved fields. It replaces older approvals for those files. To withdraw a proposed
   addition include that file with `null`, or supply baseline contents to withdraw an edit. Unaffected
   files retain their valid approvals. Superseded decisions remain available only as history.

For `start-review` with a review plan, attach the actual scan and assign individual diff IDs
with `details.design_changes.decision_changes` (accepted decision ID → list of diff IDs). Add
only IDs covered by that decision. Previously recorded IDs remain applicable while their exact
change and accepted decision match. A superseded or edited decision invalidates its bindings.
A scanner `flow_review` hint may instead use `internal_changes` (diff ID → `{reason, case}`)
when the comparison and passed review case establish that the external behavior is preserved.
Protocol and storage changes still need a decision. An unassigned, unapproved ID blocks delivery.

For a local review using plain acceptance, record
`approval: {"actor": "user", "note": "actual applicable decision", "change_ids": ["diff-id"]}`.
The runtime rechecks the scan against actual code before closing review. Never fill this object
from silence, a reviewer suggestion or a general implementation/push request.

Implementation completion, review/integration completion, delivery stages, external adapters and the
existing push gate re-scan actual code. Unapproved detected changes and parser failures block them
even when tests pass or `findings` is empty. New scans cannot overwrite prior evidence; changing an
approved artifact invalidates its use. After an implementation fix, recheck the affected scope.

This is a Harness delivery guard, not an OS sandbox: it cannot stop direct edits or Git commands
outside Harness. The optional pre-push hook can enforce the push gate when explicitly installed;
never overwrite an existing hook or install one into a business repository without consent.
Before-write enforcement needs a supported host tool hook and is not installed by this plugin.
Local `actor`/`note` fields do not authenticate a human; actual conversation remains the approval
source. Existing rules still govern raw tools; never manufacture user consent.
