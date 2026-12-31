---
name: flow
description: "启动、恢复或查询具体 Harness 任务，含未给 ID 的续接。Resume saved work. Skip explanations, comparisons and unrelated questions."
---

# Harness Devflow

## Start or resume

Use when selected, the project default or already owning this task. Respect
[other owners](../../references/routing.md). Skip unrelated edits, writing and questions.

Resolve `<root>` two levels above this Skill's directory (`skills/flow/`).
The script is `../../scripts/harness.py` relative to that directory. Use
`python3 <root>/scripts/harness.py --repo <checkout> [--task <id>] COMMAND`.
Keep the model, permissions, current branch, edits and agreed endpoint. Follow project
instructions and user limits on reads, GUI, delegation and external actions.

## Inspect only

- New project → `doctor` without a task ID. Report missing setup and stop.
- Existing task → read `--task <id> status --brief` once. Without a named ID use
  `status --brief` for the unique active task on this branch. Never guess an owner.
- Start from the saved goal and acceptance, even when old code disagrees. For a
  bounded question check only relevant code or changes against the saved base.
  Report stale or missing evidence. Answer and stop without loading formal references
  or rereading state. Use `status --packet` only for a specific missing input.
- Even on resume, `next` writes state. Never execute preview actions.

## Authorized work

- Resume with `next`. For a new project with an initial commit, `init` if needed,
  configure actual checks/adapters, then `doctor`. DeepSeek users see [DSH](../../references/dsh-host.md).
- New task → `start --goal ... --next`. For small local Codex fixes use one module.
  `submit --result FILE --prepare` records intake and prepares an eligible checkout.
  Use `action.verify_and_finish` after edits. Keep separate review and all required
  stages. [Short path](references/runtime.md#short-local-path). Push only → `--target pushed`.
- Existing diff → `start-review --goal ... --base REF --acceptance ...`. For an MR use
  `--mr URL` or offline `--target-ref REF` and disclose missing CI. For an authorized MR push,
  use `--review-plan FILE --target pushed` and the linked Git adapter. Use `--task-config FILE`
  if the current task needs different checks or adapters. For observation-only
  changes add `--observation` on either entry. Separate mixed goals. See [scope](../../references/review-scope.md).
- Branch creation, switching, naming a detached checkout or using another worktree requires
  [explicit consent](../../references/branch-consent.md). Bind it with `authorize-branch`.

Read the current packet's `skill` and required or changed inputs and references. Use
`context --all` for missing history. Run `design-check` against the pinned baseline
before planning and as work evolves. Follow [design changes](../../references/design-changes.md)
for uncertain or material changes to interfaces, storage or consequential flows.
Get explicit approval for each concrete material delta. Reuse decisions in scope.

## Results

Codex materializes the accepted plan. Manual plan → `plan --tasks FILE` once, then
`next`. Other stages → `action.completion` or `submit --result FILE --next`.
Include status, summary, artifacts, findings and [stage details](references/runtime.md#stage-result-bodies).
The CLI binds receipts. See [module submission](../implement/SKILL.md).

Run focused checks first, then `verification_command` once per batch. Use `verify-plan`
for costs or failures. Reuse only as declared. Use `--fresh` when uncertain. Inspect
`test_progress` before delivery. Distinguish automated, agent, human and waived cases.
For approvals show scope and record actual consent. Reconcile unknown effects before
retrying. Follow [recovery](references/runtime.md#recovery-approval-and-delivery).
Verify [linked repositories](../../references/repository-groups.md) as applicable.
Continue to completion or a real blocker. Report the verified endpoint and limits.
