# Codex workflow contract

This contract describes the Codex profile. On DeepSeek Harness also use [the host mapping](dsh-host.md). Keep the user's configured model. Do not spend task context
selecting vendor adapters or weakening verification for smaller models. Legacy state/profile
parsing remains so existing projects can finish; it is not a promise of other-host support.
Codex owns the agent loop, chat context/resume, tools and security policy. Harness owns the
project's acceptance/evidence/delivery ledger. Its stage plan is the single project task
source; do not author another plan or recreate Codex session infrastructure around it.

## Three authored phases

1. **Decide and prove** (`intake`): one decision packet combines requirements, non-goals,
   architecture/interfaces, critical assumptions, alternatives, test strategy and implementation
   tasks. Read the relevant current primary documentation when a platform capability is uncertain.
   Distinguish advertised library capability from the measured target behavior. For critical
   algorithm, entitlement, performance or external dependency risks, implement the smallest
   vertical slice and execute it on representative inputs before committing to the architecture.
2. **Build** (`implement`): Codex completes related tasks continuously. The core materializes
   `plan` from the accepted packet; no separately authored plan is needed. Prefer one module;
   stay on the current branch/checkout by default. Separate development branches/worktrees need
   [explicit branch consent](branch-consent.md). No human per-task implementation checkpoints.
3. **Verify and deliver** (`review`): execute the product path, inspect actual outputs, compare
   with an independent expected result, review the diff and fix failures. Use `verify` once per
   selected verification stage. For remote delivery, commit intended changes before final
   verification/reporting; module checks and provider-result normalization are not separate
   full reviews. Report acceptance coverage, excluded cases and the actual endpoint.

`profile=codex`, `assistance=autonomous`, `target=local`, `isolation=checkout` are new-project defaults. Four internal
states remain (`intake`, computed `plan`, `implement`, `review`); three require authored results.
Existing explicitly selected profiles/assistance remain unchanged. `standard`/`release` are
available when the user requires separate design documents. Never silently weaken a live task.
When `design_approval` is enabled on Codex, `next` prepares the concrete intake packet for approval
before creating modules. Record the actual applicable approval; no approval of routine steps.

For material interface, storage or flow changes, [design changes](design-changes.md) requires that
gate even on this compact route. Use server-tech-design to explain the concrete backend change in
the same decision packet. If the design changes during implementation, stop affected work, revise
the packet and obtain approval of the delta before continuing. Autonomy does not waive this rule.

## Decide and prove

Use [the packet example](../docs/codex-packet.example.json). Keep artifacts short and reference
existing evidence instead of copying it into every stage. Required `details`:

- Existing `acceptance`, `modules`, `approach`, `verification` fields.
- `engineering`: six scoped assessments and measured checks per [engineering budgets](engineering-budgets.md).
- `tasks`: module-to-task map used by `plan`, including acceptance IDs and real verification.
- `journey`: user `entry`, `terminal_outcome`, and observable `steps` with `id`, `outcome`,
  `acceptance`, and `proof=artifact|runtime`. Include every required handoff and final side effect,
  such as system startup, background processing and durable save; a file-processing midpoint is
  not the complete journey. A small library change can have one public-entry step.
- `feasibility.assessment`: identify novel technical assumptions or explain why this is low risk.
  `risks`: `{id, assumption, critical, status}`. `unproven` critical risks block intake completion.
  `proven` risks need `experiment`, `expected`, `observed`, `evidence` paths included in artifacts;
  critical ones additionally need actual `checks` receipt IDs executed in the current intake.
  `excluded` needs `authorization` quoting the user's scope decision. Remove the excluded promise
  from acceptance; an exclusion is not a technical success. Empty risks are appropriate for a
  known, low-risk change, not for avoiding an inconvenient experiment.
- `scenarios`: `{id, acceptance, level, executor, environment, procedure, expected}`. Every
  acceptance criterion needs at least one `level=product` scenario. `component` checks supplement
  it. The level labels the tested boundary, not the test framework: CLI/API smoke tests may prove
  product behavior, while successful compilation or a mocked happy path does not.
  Product scenarios additionally declare `steps`, `proof=artifact|runtime` and `oracle` (independent
  expected result and its source). A command's `checks.NAME.proof` must match; build/static/component
  checks cannot masquerade as product evidence. Artifact replay cannot satisfy a runtime step.
  One runtime scenario may also cover output-artifact steps that it actually verifies in the
  same executed path; do not split those observations solely to satisfy proof labels.
  All journey steps need scenarios, including pending device/permission work. Missing authorization
  is not permission to silently remove a requirement or mark its runtime behavior passed.

Run a configured probe during intake with `run-check NAME`. Do not replace a critical full-path
experiment with a library import/build check. Define a go/no-go metric before executing it;
record observed quality, timing and relevant failure modes. For image alignment, include actual
capture conditions and assess the complete output; choose representative failure modes for the
actual component. Evaluate viable native or existing-library alternatives before committing
to a new algorithm. If unavailable real inputs or
hardware prevent proof, state the blocker and narrow the authorized scope; do not promise success.

The core checks structure, receipts and freshness. Codex must assess whether the experiment and
oracle genuinely prove the assumption. It cannot infer semantic quality from exit code zero.

For a known failure, first replay the retained failing input/path against an independent expected
outcome. Confirm the original failure is detected (when the baseline is available), then the fix.
A test that accepts a recoverable error or partial result proves error handling, not completion of
the user's requested operation. Reference parity proves equivalence; assess correctness separately
unless equivalence itself is the accepted goal. A user's confirmed successful use is user evidence,
not an agent-executed test; preserve that distinction without repeating already accepted work.

## Automation first, bounded human work

Classify each scenario once:

- For `executor=command`, bind `check` to a configured review command. Assert the observable
  outcome directly. A build or source string cannot establish an end-user outcome.
  When only a pushed preview can demonstrate the outcome, select a remote target, enable
  integration with `integration_position: after_push` and bind an integration-only check
  without `reuse`. A check listed for both stages remains due at review. `verify` records
  the command result and its receipt automatically.
- `executor=agent`: Codex performs the authorized API/UI workflow and inspects the artifact.
  Follow the user's GUI consent rules before GUI inspection or automation. Record actual evidence
  with `record-case`; command availability never authorizes clicks or photo access.
- `executor=human`: add `reason` explaining why CLI/API/authorized GUI cannot perform it, and a
  stable `batch`. Reserve this for OS consent, physical device actions, subjective judgments or
  genuinely unavailable automation. A phone is not a reason to delegate every assertion to the user.

Reuse already-authorized representative inputs locally. Capture once, replay parameter variants
and inspect logs/output automatically. Do not construct large synthetic/manual batches unless
needed for an uncovered criterion. Prefer emulator/simulator/CLI/API and app instrumentation;
state when they cannot prove physical-device behavior. Separate OS-consent action from automated
readback/assertion. Use one short user request per coherent batch with prerequisites and a clear
stopping condition. Do not ask the user to memorize dimensions, counts, logs or file formats that
Codex can read. Show total/passed/remaining, human batches and blockers *before* requesting work.

If two attempts reproduce the same failure, stop repeating the human steps. Preserve the input,
reproduce offline, inspect the algorithm/entry wiring, revise the hypothesis and prove the fix.
After a user reports a regression, that input/path becomes required evidence before saying fixed.
A tiny synthetic success does not establish general product usability. If the user waives a test,
record it as `waived` and report the limit; do not mark it passed or request it again.

## Acceptance ledger and check reuse

`verify-plan [--module ID]` is read-only: show check order, covered cases, eligible reuse and prior
durations. Its estimate excludes unknown durations and manual/device work; do not invent a deadline.
Declare `checks.NAME.tier=critical|regression|packaging` (default `regression`) to run the smallest
real user-path/known-failure gate first, then regression and packaging. Preserve declared order
within a tier and build-output dependencies. Do not add unrelated broad suites to inflate counts.

`test-progress` is read-only and `status` includes the same counts. `verify [--module ID] [--fresh]`
runs checks in tier order, stops on failure, and automatically records command cases
in final verification. Cases from one command are recorded atomically; eligibility of a shared
check receipt is validated once per query, with no cache carried to the next query. It never executes
human/agent cases or auto-approves a decision.

For observed manual/agent results, write a body and run `record-case --result FILE`:

```json
{
  "case": "permission-denial", "status": "passed",
  "summary": "Observed the denied-permission path and successful share cancellation",
  "actor": "user", "authorization": "Exact applicable user response",
  "artifacts": [".harness/runs/example/artifacts/observed-permission-result.md"]
}
```

Statuses: `passed`, `failed`, `blocked`, `waived`. Human passes and all waivers need actual user
attestation. Command passes need their matching current `check` ID. Results are bound to intake
epoch, code/config and hashed artifacts. Code changes make executed cases stale; waivers persist
for the unchanged scope. `waived` remains separate from `passed`, including in a completed task.

`test-progress` reports each case's `required_by` stage. Review still requires every configured
review check and every case due at review. Only the pushed preview cases may remain open
through push. Integration requires the full ledger and current checks. Reopening integration
requires fresh preview receipts, even for the same commit. A pending, failed, blocked or stale
case prevents closure at its required stage. Reopen intake for an authorized scope change
before leaving the accepted profile or removing failed integration. A configuration sync that
changes a scenario's stage assignment or proof boundary reopens intake automatically.

For deterministic *local* commands only, opt in under `checks.NAME.reuse`:

```json
{
  "context_files": ["toolchain.lock"], "max_age_seconds": 7200,
  "assumptions": "Offline; independent of Git HEAD, HARNESS_STAGE and task/module variables; all ignored inputs declared",
  "across_stages": true
}
```

Then `verify` can reuse a same-checkout receipt, including repeated checks in the same running
module; cross-stage reuse still needs `across_stages`. It rechecks tested bytes,
file modes, executable, environment, configuration, declared ignored inputs, logs, original age,
and newer failures. Reuse retains the original execution timestamp; it is not another run.
Candidate searches compute declared inputs once per check/query. Execution revalidates under
the task lock, and the snapshot is never kept for the next query or execution.
Without `across_stages`, the old review-to-review policy remains. Worktree moves, native bridges,
network/device/live-environment checks run afresh. Do not make signed bundles or archives reusable
unless every ignored output/input and revision dependency is declared. Use `--fresh` when needed.
Keep integration as a separate stage only for a distinct environment/contract; put a local end-to-end
check in review when it shares that environment. Never drop an existing required check to save time.
Do not run the same selected batch through both `run-check` and `verify` without a new input,
failure or explicit freshness reason. Opt in only after reviewing deterministic inputs; device,
network and unsigned/signed archive differences cannot be hidden by cache reuse.
