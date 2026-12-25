---
name: flow
description: "Start or resume a Harness project workflow when explicitly selected, already active, or configured as the repository default."
---

# Development workflow

Use when Harness is explicitly selected, owns an existing task, or is the configured project
default. Installation alone does not select Harness for ordinary planning, coding or
review. Workflow questions need no task. Resolve the plugin root from this file and use the
user's target checkout as the consumer repository. Resume the existing owner. For ambiguous
ownership see [routing](../../references/routing.md). Never start a duplicate workflow.

## Routine Codex path

For a bounded internal fix, stay on the current branch. Use one module, one intake packet,
the computed plan, a focused regression and final review. Use `next` for the current action
and inputs. Read the relevant [runtime sections](references/runtime.md) as needed. Reuse
unchanged context, decisions and reports. Do not repeat full reviews for individual checks.

Check for new or changed interfaces, storage and consequential mechanisms before planning
and as work evolves. Run `design-check` against the pinned baseline. For affected or uncertain
contracts, follow [design changes](../../references/design-changes.md) before editing. Require
a concrete design and explicit approval of material changes even when the profile omits
approval. Reuse applicable prior decisions. For `start-review` use the review-only procedure.
Runtime gates recheck detected changes. Assess unknown coverage explicitly.

## Start or continue

1. Read applicable project instructions. Establish the actual goal, acceptance scope, repository
   and task ID. Keep the selected model and host permissions. Default to development on the
   current branch (`isolation=checkout`). Creating/switching a development branch, naming a
   detached checkout, or using a separate worktree requires the user's explicit request or consent.
   Dirty files, a branch prefix, autonomy or a workflow profile are not authorization. Do not use
   raw Git or host tools to bypass this rule; see [branch consent](../../references/branch-consent.md).
2. Default new projects to `profile=codex`, `assistance=autonomous`, `target=local`.
   Follow [the host contract](../../references/codex-workflow.md): one decision packet, continuous
   implementation, product verification. Read it before intake. Existing task choices and explicit
   user requirements persist; `standard`/`release` remain for separately requested design stages.
3. Run the smallest representative feasibility probe before committing to a risky architecture.
   Do not defer proof of the primary product outcome until human acceptance. Prefer one module.
4. Prefer builtin CLI/API execution and authorized host tools. On DeepSeek Harness follow
   [the DSH host mapping](../../references/dsh-host.md) for tool names and approvals; on Codex use
   its native tools. Do not inspect generic host adapters or model vendors unless an existing
   project actually uses them.
   GUI, delegation, external delivery and scheduling still require their applicable authorization.
5. If needed, run `init` and configure real project checks and selected delivery adapters.
   Inspect project scripts rather than inventing a passing check. Run `doctor` with the intended
   profile and endpoint. A Git repository with an initial commit is required. Detached HEAD
   and existing uncommitted changes are supported; preserve user changes.
6. Start with `start --goal ... --profile ... --assistance ... --target ... --domain ...`.
   Classify by the user-visible outcome. Add `--observation` to `start` or `start-review`
   when only measuring existing behavior, even for one extra field. Business-critical
   delivery (e.g. billing) follows its own contract. Separate mixed objectives.
   For an existing MR, use --mr URL with start-review or start. For offline inspection
   pin --target-ref and disclose missing CI. Follow [complete-change review](../../references/review-scope.md).

   For an existing diff, use `start-review --goal ... --base <verified-baseline> --acceptance ...`
   instead of inventing intake/plan/implementation history. Use `--target pushed` when the
   user requests only a push; it does not create a PR. See [focused tasks](../../references/focused-tasks.md).
   For a started task, run `next`. Read its action, inputs and returned Skill path. That command
   starts a pending stage and produces a concrete work packet. `status` is read-only.
   Read only needed or changed `inputs`. Use the host's existing conversation/context to avoid
   repeated reads; do not run `ack-context` as a routine extra bookkeeping step. It remains
   available for explicitly requested read receipts. Use `context --all` only for missing history.
7. Execute the returned action and submit the actual result. Repeat `next` while authorized
   work remains. Finish at the selected endpoint. An internal routing message is not delivery. In `profile=codex` mode, `next` computes the plan from
   the accepted intake packet and stops at any selected approval; do not author a duplicate plan.

## Action handling

- `execute_skill`: read the returned Skill and cited upstream artifacts. Do the work and use
  `submit --result <body.json>`. The runtime creates the envelope and links actual check receipts.
- `prepare_module`: run its command and use the returned checkout or host request.
- `host_worktree`: verify branch consent and inspect the host request. Reuse the matching
  checkout or create the authorized worktree, then `attach-worktree`. Avoid duplicate creation.
- `submit_stage`: after all waves are integrated, submit the overall implementation result
  with `submit --result FILE`. Module receipts alone do not finish this stage.
- `implement_task`: default autonomous execution completes related tasks together. If explicitly
  guided, complete the next planned task, run a real check and
  record `checkpoint`. Verify the finished module.
- `submit_module` / `merge_wave`: follow [implementation](../implement/SKILL.md).
- `inspect_execution`: inspect process state, logs and external effects. Reconcile an uncertain
  operation before retrying. Do not switch providers to evade a refusal or duplicate a side effect.
- `repair_evidence`: reopen the identified affected stage, or synchronize an intentional config
  change. Preserve prior artifacts. Never edit state fields to declare them fresh.
- `approval`: use the existing decision or request the missing consent. For `scope=branch`
  follow the returned `authorize-branch` command with the approved scope. For a stage
  decision, present the concrete artifact and record actual consent with `approve`.
- `diagnose`: inspect failures and retry budget; revise the plan or reopen with a specific reason.
- `finished`: report delivered artifacts, verification and material remaining limitations.

The returned Skill may be loaded by the host or read as Markdown directly. The plugin bundles
`brownfield-recon` and `server-tech-design`; resolve those through package-relative paths and
[professional handoff](../../references/capabilities.md). Do not require personal skill paths.

## Verification efficiency

Use `verify-plan` to inspect order, cost and safe reuse, then `verify` for the selected check batch.
Run the smallest real critical-path/regression check before expensive broad checks. Use `test-progress` before asking for any human
operation or reporting completion. Keep automation, authorized agent actions and unavoidable human
work distinct. Report remaining cases and human batches, not just how many unit tests passed.
See the [host contract](../../references/codex-workflow.md) for evidence reuse and failure recovery.

## Approval and recovery

For selected design approval or release, assemble a concrete packet and `submit` it. Runtime
returns `waiting_human`; it does not invent an approval. `approve STAGE --actor ... --note ...`
records an applicable real decision. Routine guided checkpoints never request human approval.

`reopen` preserves history and invalidates downstream evidence without reverting code or remote
actions. `sync-config` accepts an intentional project change and invalidates affected work.
`configure-flow` changes actual scope/endpoint, not a failed check's outcome. Choose assistance
before planning; an active implementation cannot weaken its checkpoint requirements.

Use the host's native resume, compaction and chat/worktree handoff for conversation continuity.
Harness stores project acceptance and evidence. Optional `handoff --output <new-file>` exports
those references; it does not move a chat or replace host memory. `export` produces a progress report. `abort`
stops the task; separately cancel any real scheduler when authorized. Neither action deletes worktrees.

For multiple Git repositories, keep one task per repository. At the committed integration
baseline, use `link-repositories --manifest FILE`, run the selected shared integration check,
and `record-group-check`. Inspect `repositories-status` before declaring the whole change
verified. A version-string match alone is not behavioral integration evidence; see
[repository groups](../../references/repository-groups.md).

Only interfaces, integration and knowledge may be skipped with an actual applicability reason.
Missing credentials, failed checks or unavailable required infrastructure are blockers. Native
capabilities and builtin fallbacks obey the same completion rules.
