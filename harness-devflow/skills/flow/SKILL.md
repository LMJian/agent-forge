---
name: flow
description: "Start Harness when explicitly selected or the project default. Resume its active task. Skip Q&A."
---

# Development workflow

Use Harness when selected, already owning the task or set as project default. Preserve
other owners. Answer unrelated questions directly. See [routing](../../references/routing.md).

## Start or resume

`python3 <plugin-root>/scripts/harness.py --repo <owning-checkout> --task <id> COMMAND`

Resolve the plugin root from this file. Preserve the user’s model and permissions. Prefer
authorized CLI/API. Respect GUI, delegation, scheduling and delivery authorization.
DeepSeek users see [DSH](../../references/dsh-host.md).

- Read project instructions. Preserve the goal, acceptance, endpoint and existing edits.
  Stay on the current branch. Creating or switching a development branch, naming a detached
  checkout or using another worktree needs [explicit consent](../../references/branch-consent.md).
- Inspect only, including read-only resume → `doctor` for setup or `status --packet` for a task.
  Read `.harness/runs/<id>/state.json` directly if needed. Report and stop. Never run `next` here.
- Authorized to advance → `next` writes state. Reuse decisions. New project → `init` if needed,
  configure actual checks/adapters, then `doctor`. Git needs an initial commit.
- New development → `start --goal ... --next`. For a small local Codex fix use one module.
  `submit --result FILE --prepare` files intake and prepares the checkout when eligible.
  After editing use `action.verify_and_finish` if offered. Review remains separate.
  [Short path](references/runtime.md#short-local-path). Keep all required stages.
  Push only → `--target pushed`.
- Existing diff → `start-review --goal ... --base REF --acceptance ...`. For an MR use
  `--mr URL` or offline `--target-ref REF` and disclose missing CI. For observation-only
  changes add `--observation` on either entry, even for one field. Separate mixed goals.
  See [scope](../../references/review-scope.md).

## Work packet

Follow the latest `action`. Read the current `skill` and needed or changed `inputs` and
`references`. Use `context --all` for missing history.
Codex computes the plan from accepted intake tasks and stops at selected approvals.

Run `design-check` against the pinned baseline before planning and as work evolves.
For changed or uncertain interfaces, storage or consequential flows follow
[design changes](../../references/design-changes.md) before editing. Require a concrete
proposal and explicit approval for each material delta. Reuse in-scope decisions and
continue independent authorized work.

## Results

Manual plan → `plan --tasks FILE` once, then `next`. For other `execute_skill` or
`submit_stage` actions supply JSON with `status`, `summary`, `artifacts`, explicit `findings`
and stage `details`. Follow `action.completion` or `submit --result FILE --next`. The runtime
adds envelope and receipts. See [fields](references/runtime.md#stage-result-bodies) and
[module submission](../implement/SKILL.md).

Run focused checks first. Use `verification_command` once per required batch. Inspect
`verify-plan` for costs or failures. Reuse only as declared. Use `--fresh` when uncertain
and keep live checks fresh. Before human work or delivery inspect `test_progress` or run
`test-progress`. Report remaining cases and human batches. Distinguish automated, agent,
human and waived evidence.

For `approval` show scope and record actual consent. Use `authorize-branch` for branches.
For `inspect_execution` reconcile effects before retrying. For `diagnose` or `repair_evidence`
follow [recovery](references/runtime.md#recovery-approval-and-delivery). Never skip failures,
missing credentials or required checks. Continue to `finished` or a real blocker. Report the
observed endpoint, evidence and limits. Verify [shared integration](../../references/repository-groups.md)
for linked repositories.
