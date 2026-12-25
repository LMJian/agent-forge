---
name: implement
description: "Active Harness implementation. Skip standalone edits. Follow assigned module work from the saved packet."
---

# Module implementation

Require the owning Harness task’s `implement` packet. Handle unrelated fixes directly.
For selected Harness work with no known stage use [flow](../flow/SKILL.md).

Run commands against the owning checkout. Use the packet’s task IDs, acceptance and working
directory. Run `prepare_module` once when requested. For `host_worktree` verify
[consent](../../references/branch-consent.md) and base before creating or reusing a checkout,
then `attach-worktree`. Edit only the assigned checkout.

Compare the plan and accepted design. For interface, storage or material flow changes follow
[design changes](../../references/design-changes.md). Run `design-check --proposal FILE` on full
proposed contents and obtain explicit approval before editing. Rerun `design-check` after edits
or generation. Resolve gaps. Reopen intake for changed semantics or plan for changed tasks.

Preserve existing work and error handling. Add mechanisms only for concrete requirements
or failures. For a regression or critical behavior test the public path against an independent
expectation. Reproduce on the baseline where possible and prove the smallest fix.

- Autonomous → group related tasks. Delegate independent modules only when authorized and
  supported. Send each worker its repo, task, module, checkout, steps and references. Wait
  for actual results. Otherwise work serially.
- Guided → run a focused check per task in order. Record
  `checkpoint --module ID --step TASK --summary TEXT --check RECEIPT --artifact PATH`,
  then `next`. No extra human decision is needed.

Local checkout edits may stay uncommitted. For remote delivery or worktrees commit only
authorized changes before verification. In the module JSON supply `status`, `summary`,
`completed_tasks`, `acceptance`, `artifacts` and any `findings`. For unchanged code include
`outcome: no_changes`, a concrete `reason` and the same evidence.

- If offered, use `action.verify_and_finish` after editing. Omit `checks`. This verifies and
  files both implementation reports. Read the returned review packet. On failure inspect
  `next` before retrying. Never resubmit a recorded module.
- Otherwise run `verify --module ID` once, add the actual receipt IDs as `checks` and run
  `submit-module ID --result FILE`. Checkout mode integrates directly. For worktrees use
  `merge-wave` after verification, resolve and commit conflicts before resuming with `next`.
  Cleanup is separate. After integration submit the [overall result](../flow/SKILL.md#results)
  citing module evidence.
