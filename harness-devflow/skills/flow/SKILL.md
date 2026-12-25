---
name: flow
description: "Start or resume a Harness project workflow when explicitly selected, already active, or configured as the repository default."
---

# Development workflow

Use Harness when explicitly selected, already active or configured as the project default.
Installation alone does not select a workflow. Answer questions directly. Resume the owning
task. For ambiguity see [routing](../../references/routing.md).

## Start or resume

Resolve the plugin root from this file. Run commands as
`python3 <plugin-root>/scripts/harness.py --repo <owning-checkout> --task <id> COMMAND`.
Keep the user's model and host permissions. Use authorized CLI/API first. On DeepSeek Harness
see [DSH](../../references/dsh-host.md). GUI access, delegation, scheduling and delivery need
their applicable authorization.

- Read project instructions. Preserve the user's goal, acceptance, endpoint and edits. Stay on
  the current branch by default. Creating or switching a development branch, naming a detached
  checkout or using another worktree requires [explicit consent](../../references/branch-consent.md).
- Existing task → `next`. Reuse its profile and decisions. New project → `init` if needed,
  configure real checks/adapters and run `doctor` for the intended route. Git needs an initial
  commit. A dirty or detached checkout is supported.
- New development → `start --goal ...`. New defaults are Codex, autonomous, local and checkout.
  A bounded fix can use one module, one intake packet, a computed plan and focused regression.
  Keep any required design, integration and delivery stages. For push only use `--target pushed`.
- Existing diff → `start-review --goal ... --base REF --acceptance ...` without inventing prior
  stages. For an MR use `--mr URL` or offline `--target-ref REF` and disclose missing CI.
  For observation-only changes add `--observation` on either entry, even for one field. Separate
  mixed objectives. See [scope](../../references/review-scope.md) for these cases.

## Work packet

Use the latest packet from `next` or `submit --next`. Follow its `action`, read the current
`skill` and only needed or changed `inputs` and `references`. Reuse existing context. Use
`context --all` for missing history. `status` is read-only, `ack-context` optional.
Codex computes the plan from accepted intake tasks and stops at any selected approval.

Check for material interface, storage and flow changes before planning and as work evolves.
Run `design-check` on the pinned baseline. For affected or uncertain contracts follow
[design changes](../../references/design-changes.md) before editing. Require a concrete
proposal and explicit approval of each material delta, even on a short route. Reuse prior
decisions within scope. Continue independent authorized work.

## Results

For a manual `plan` stage, run `plan --tasks FILE` once and continue with `next`. This already
submits the plan. For other `execute_skill` or `submit_stage` actions, save a JSON result with
`status`, `summary`, `artifacts`, explicit `findings` and stage `details`. Follow
`action.completion` or run `submit --result FILE --next`. The runtime adds the envelope and
current receipts. A plain `submit` returns a summary. Use [result fields](references/runtime.md#stage-result-bodies)
when needed. For module actions follow [implementation](../implement/SKILL.md).

Run focused checks before broad ones. Use the packet's `verification_command` once per required
batch. Inspect `verify-plan` for cost, reuse or failure diagnosis when useful. Reuse only under
declared conditions, use `--fresh` for uncertainty and keep live checks fresh. Read current
`test_progress` or refresh with `test-progress` before human work or delivery. Show remaining
cases and human batches. Keep automated, agent, human and waived evidence distinct.

For `approval`, present the concrete scope and record actual consent. For branch requests follow
`authorize-branch`. For `inspect_execution`, reconcile uncertain effects before retrying. For
`diagnose` or `repair_evidence`, follow [recovery](references/runtime.md#recovery-approval-and-delivery).
Never skip failures, missing credentials or required checks. Continue until `finished` or a real
blocker. Report the observed endpoint, evidence and limitations. For linked repositories verify
[shared integration](../../references/repository-groups.md) before claiming overall success.
