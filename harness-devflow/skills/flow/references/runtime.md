# Runtime contract

Resolve the plugin root from the loaded Skill. All command examples are suffixes of:

```text
python3 <plugin-root>/scripts/harness.py --repo <owning-checkout> --task <task-id> COMMAND
```

Use absolute paths for actual invocations. The CLI executes deterministic operations; the host's
Agent performs investigation, design, coding and semantic review. No separate model service is required.
Codex retains conversation continuity and execution permissions. The optional `handoff`
command exports Harness project references, not Codex chat state; read-only resumes use `status --packet`. Use `next` only to advance.
Read receipts via `ack-context` are optional and are not a second context-management loop.

All stages obey [design changes](../../../references/design-changes.md) before a material
interface/storage/flow mutation, including implementation and verification fixes. Development
tasks select the existing design approval gate; `start-review` records the concrete proposal and
actual decision in its review report without adding development stages. A stage being
optional, checks passing or a delivery request does not authorize an undisclosed design change.

## State and paths

```text
.harness/project.json                         # Project commands, host capabilities and policy
.harness/runs/<task>/state.json               # Core-owned project state and receipts
.harness/runs/<task>/artifacts/               # Documents and generated reports
.harness/runs/<task>/capabilities/<id>/        # Pinned professional method and request
.harness/runs/<task>/commands/<run-id>/        # Actual command/host requests and logs
.harness/worktrees/<task>/<epoch>/<module>/   # Builtin worktrees when selected
.harness/knowledge/<task>/<snapshot>/         # Optional reusable knowledge
```

A task belongs to its owning checkout and Git repository; branch may be null for detached HEAD.
Report/artifact paths stay inside the owning checkout. Native module worktrees can be elsewhere,
but the core verifies that they share the same Git repository and required base. State uses an
OS lock and atomic writes. Do not edit receipts, checkpoints, approval or stage status directly.

Current contracts: project config schema **2**, task state schema **3**, generated stage/module/
professional result schema **2**. Only current contracts are accepted. External command bridge
and delivery adapter protocols each use their separately documented schema **1**.

## Daily commands

```text
next
status [--brief | --packet]
submit --result <stage-result-body.json> [--next]
plan --tasks <module-to-tasks.json>
checkpoint --module MODULE --step TASK --summary TEXT --check RUN_ID --artifact PATH
submit-module MODULE --result <module-result-body.json>
submit-batch --results <ordered-result-paths.json>
handoff --output <new-context-packet.json>
```

For a quick read use `status --brief` to inspect the goal, action kind, blockers and
the first few pending task summaries. If `tasks_omitted` is present, request the full packet
for remaining tasks. Use the complete packet before execution or approval.

`status --packet` previews the current stage, inputs, references and action without entering it.
Commands in the preview describe future work. Stop after reporting on a read-only request.
`next` starts a pending current stage and returns a work packet. Use `skill` for the stage
rules and `references` for extra material selected by action and configuration. Read changed
inputs once. For a single Codex module the intake tasks can also serve as the computed plan
when identical. Revised tasks remain visible. `context --all` retains the full history.

`submit --result FILE --next` validates and records the result, then returns the same packet as
a separate `next`. Reuse it directly. If only the follow-up fails, inspect `status` and resume
with `next`. Do not repeat an accepted submission. Omit the flag for the usual summary.

`next` never advances an
approval or marks a failed operation successful. Guided mode returns the next implementation
task; autonomous mode returns the module tasks and may submit several stage results in order.
`submit-batch` takes `{"results": ["path1.json", "path2.json"]}` and is autonomous-only. Each result
is independently validated and persisted; it stops at an approval. If a later result fails, inspect
`status`: the successful prefix remains completed. Batch submission never bypasses dependencies.

For Codex, `next` computes `plan` from the accepted intake `details.tasks`. For other profiles, `plan` takes a map from every module ID to tasks with `id`, `summary`, `acceptance` IDs and a
concrete `verification` method. It computes dependency waves and writes the plan report. It does
not create worktrees or choose an LLM. Missing/duplicate IDs, unknown dependencies and cycles fail.

## Stage result bodies

Write actual artifacts, then a JSON result body without `schema_version` or `stage`:

```json
{
  "status": "pass",
  "summary": "Describe the actual work and observed result",
  "artifacts": [".harness/runs/example/artifacts/design-audit.md"],
  "findings": [],
  "details": {}
}
```

`submit` fills the stage envelope and selects current successful check/adapter receipts. It does
not invent findings, acceptance coverage or successful verification. Every artifact is a nonempty
file and is hashed. Codex intake, review and design audit require explicit `findings` (use `[]` when clear). Findings contain
`severity: blocker | warning | suggestion` and `message`; a blocker needs actual resolution and
`resolved: true` before completion.

| Stage | Required result details |
| --- | --- |
| intake | All profiles require `details.engineering` for the six listed areas. `minimal_change.checks` requires a final review regression. Include `details.acceptance` IDs and `details.modules` with `id`, `depends_on`, `acceptance`, covering all criteria; `approach` if design is off; `verification` if test design is off |
| design | `details.designs` maps every module ID to a file also in `artifacts` |
| test_design | `details.scenarios` with unique `id` and `acceptance` mapping; expected outcomes belong in the artifact |
| plan | Generated by `plan --tasks`; concrete tasks and computed dependency waves |
| implement | Every module verified and integrated; cite the implementation results |
| review, integration | Actual successful configured checks for the current code; receipts may be explicitly supplied as `checks` |
| interfaces, push, pr, monitor, deploy | Matching real adapter result; `adapter_run` may be explicit; monitor requires observed `merged` |
| release | Approval requires `details.deployment` with nonempty `target`, `environment`, `version`, plus `details.checklist` for `verification`, `rollback`, `observability`, `risks`, each with `status: pass | not_applicable` and actual `evidence` |
| knowledge | `details.outcome: draft | no_changes` and the actual notes or rationale |

Modules use a result body without `schema_version` or `module`:

```json
{
  "status": "pass",
  "summary": "Implemented the observed behavior",
  "completed_tasks": ["persist"],
  "acceptance": ["AC-1"],
  "artifacts": [".harness/runs/example/artifacts/storage-results.md"],
  "checks": ["actual-current-module-receipt"]
}
```

Guided modules require ordered checkpoints for every planned task. Each checkpoint requires at
least one real passed module check and a result artifact. Final module completion requires all
configured review checks against the final bytes, even if earlier task checks passed. Historical
checkpoints describe previous increments; final checks validate their combined result.
Checkpoint, module completion and final review use the same check-freshness rules. A newer
failed execution of the same stage/module check in the same checkout supersedes an old pass.
Explicit `across_stages` policy extends that rule across stages. Declared inputs and expiry
are rechecked at completion; another checkout's failure does not supersede an independent result.
If an active verification stage caused the cross-stage failure, `verify --fresh` can run real
checks while its upstream evidence waits for recovery. A fresh passing check in the same stage
with identical declared inputs restores the finalized upstream evidence. Older receipts still
cannot be reused across the intervening failure, and completion or delivery still requires valid evidence.
Module completion waits for that module's in-flight checks; an old pass cannot bypass them.

Review also validates `details.behavior_review` for the conditional areas emitted in
`design-check.review_requirements`, plus any applicable areas the reviewer adds. Concrete
source/test anchors, an independent oracle, scenario outcomes, actual configured check receipts
and mock boundaries are required for verified areas. Critical unknowns block review and the
push gate even with empty findings. Source/test artifacts are snapshotted for freshness.
See [behavior review](../../../references/behavior-review.md) for field names, inapplicability,
external producer extracts and the limits of syntax hints and evidence validation.

When existing behavior already satisfies acceptance, a module may submit `outcome: no_changes`
with a concrete `reason`. Its checkout must equal the prepared baseline, and all normal task,
acceptance and check requirements still apply. Otherwise `outcome` defaults to `implemented`
and requires an actual change. A no-change result does not waive product acceptance.

## Execution evidence

```text
run-check unit
run-check unit --module storage
run-adapter push --authorization <existing-user-authorization>
run-adapter deploy --authorization '<actual execution decision>' --decision '<verified deployment decision JSON>'
authorize-branch --module storage --actor user --note '<actual prior user approval>'
prepare-module storage
attach-worktree storage --path <actual-host-worktree>
merge-wave
```

Read [host integration](../../../references/hosts.md) for provider selection. Both builtin and
native command execution return measured results bound to task, stage epoch, module, code
fingerprint, command configuration and logs. No command accepts a model-supplied exit code.
Checks that change tested bytes fail. Native bridge transport logs are retained separately.
Default development stays on the current branch/checkout. Read [branch consent](../../../references/branch-consent.md)
before any separate development branch/worktree; record real authorization before `prepare-module`
or external Git/host creation, never after the mutation. Checkout mode does not need branch consent.

Single-module checkout execution supports dirty working trees. Isolated worktrees require a
clean wave base and committed implementation for merging. Final local review/integration may
verify uncommitted bytes. Any subsequent commit or byte change invalidates code-bound evidence.
For remote targets, commit intended changes before final module/review verification. Inspect
and fix first, then verify/report against that commit, avoiding an immediate review restart.
Opt-in deterministic local review checks may be explicitly reused across commits with identical inputs using `reuse-check`; the final review must still be reopened and bound to current HEAD. See [focused tasks](../../../references/focused-tasks.md). Remote delivery requires clean reviewed code. After naming a verified detached checkout with Git or the host, use `bind-branch --reason ...` to record the branch without changing its verified fingerprint. Review's configured age limit applies at push.

## Recovery, approval and delivery

```text
approve STAGE --actor <actual-person> --note <actual-decision> [--decision '<required for release>']
reconcile-run RUN_ID --reason <observed-process-and-external-state>
reopen STAGE --reason <actual-change>
sync-config --reason <intentional-project-config-change>
configure-flow --target pr --reason <requested-deliverable>
skip STAGE --reason <actual-inapplicability>
fail STAGE --reason <observed-failure>
abort --reason <why-work-stops>
```

`submit` automatically prepares approval for a selected human gate. Present its concrete artifact
and record the actual applicable decision. Existing authorization is respected. Guided checkpoints
are automatic. For `release` and `deploy`, verify the current human decision and fill the separate
`decision_template` from `next` or `status` for each action. Read [deployment decisions](../../../references/adapters.md#deployment-decisions)
for required fields, scope checks, expiry and how to reopen older approvals.

A command can be passed, pending, failed, running or unresolved. An uncertain native execution or
external timeout blocks further mutations until reconciled. For interrupted running processes,
confirm both recorded processes have exited. `reconcile-run` records an inspected failure; it
cannot turn uncertainty into passed evidence. No executor fallback occurs after execution begins.

Use `export` for a progress report. `abort` stops the task. Cancel a real scheduler separately
when authorized. Neither operation removes worktrees. Use host-native chat resume and handoff.

Stage/config changes preserve history and invalidate the affected suffix; they do not undo Git or
external effects. Assistance cannot change after module planning. A failed check or missing required
capability cannot be skipped as inapplicable. Only selected interfaces, integration and knowledge
support an actual applicability skip. Do not weaken the endpoint to evade its requirements.

`gate` checks review readiness. `gate --for-push`, `check-push` and the push adapter additionally
check push eligibility and required pre-push integration. For Harness delivery use the adapter
after those stages close. Optional `install-git-hook` refuses existing hooks. When authorized to
compose a hook, pass its second Git argument as `check-push --remote-url="$2"`.
Organizational enforcement belongs
in CI and the hosting platform. Native host permissions remain authoritative.

## Professional methods

```text
use-skill recon --reason <why-investigation-is-needed>
collect-recon --scope src --keyword contract
record-skill recon --result <professional-result-body.json>
```

Read the returned pinned Skill and request. Professional result bodies omit envelope fields;
`record-skill` binds them to the actual prepared invocation. The parent stage cites the resulting
artifacts and findings and uses `submit`. Preparation alone is not completion. Builtin methods
complete with their stage result. See [professional handoff](../../../references/capabilities.md).

CLI codes: success/pending observation 0; failed/unresolved execution or incomplete doctor 1;
invalid input, missing prerequisites or blocked state 2. Retry budgets are bounded. A native
scheduler/worker handle is accepted only after actual creation and does not prove completion.

## Focused entry and repository groups

`start-review --goal ... --mr URL --review-plan FILE --task-config FILE --target pushed`
uses the [task's decisions and acceptance evidence](../../../references/review-scope.md#pin-the-effective-decisions-and-verification).
For a focused local review, use `--acceptance` and an MR or offline baseline.
`context [--all] [--module ID]` reads artifact references. `ack-context CONTENT_ID` records actual reading only.

Group commands do not require `--task`: `link-repositories --manifest FILE`, `repositories-status GROUP`, `record-group-check GROUP --repository ID --run RUN_ID`. They keep each repository task independent and validate shared integration evidence; see [repository groups](../../../references/repository-groups.md).

## Codex default route

The `codex` profile adds a compact decision/feasibility/test/task packet, `verify`, `record-case`,
and `test-progress`. Use the [intake template](../../intake/SKILL.md) and consult only relevant
sections of [the Codex contract](../../../references/codex-workflow.md). `next` computes the plan from accepted intake tasks and prepares a selected design approval
from that same packet. New projects default to autonomous execution; existing task settings persist.
Current state schemas remain readable. Codex intake probes may run configured checks before planning.
Deterministic checks with explicit `reuse.across_stages=true` may be reused across same-checkout
implementation/review/integration; actual execution timestamps and all input/failure guards remain.

## Short local path

For an autonomous local Codex fix with one module in the owning checkout, the five commands
below cover normal state transitions. Configure real checks first. Inspect the actual code and
contracts and run required design checks and focused regressions as usual.

1. `start --goal "..." --next` returns the first work packet. Fill its intake template, including
   the overall approach and verification when no dedicated stages own them.
2. `submit --result intake.json --prepare` returns the next packet. It prepares only an eligible
   single checkout, never a worktree. Stop for any selected stage or approval and follow its action.
3. After editing, use `submit-module core --result module.json --verify-and-finish` only when
   offered. Substitute the actual module ID. Provide the normal module body without `checks`.
   The command runs the module checks, binds their real IDs and records the same report for the
   module and implementation. A failed check stops submission. For already verified work, use
   ordinary `submit-module` with the receipts instead.
4. Read the review packet, audit the changes and run `verify`. Inspect returned results and
   acceptance progress. Deterministic checks are reusable only under their declared policy.
5. `submit --result review.json --next` requires an authored review, findings and evidence.
   Follow any remaining stage. Verify the final status before claiming completion.

Use `next` after interruption. If the module was recorded but the implementation stage was
blocked, repair the reported issue before submitting only the outstanding stage. For parallel
work, inspect the blocker’s module, preserve successful siblings and check the whole wave before
merging. Finish a conflicted merge with the authorized resolution commit before resuming.
