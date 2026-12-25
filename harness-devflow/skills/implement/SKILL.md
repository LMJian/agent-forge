---
name: implement
description: "Execute module tasks and record verification for the implementation stage of an active Harness workflow."
---

# Module implementation

Use the latest packet's task IDs, acceptance and working directory. Run Harness commands
against the owning checkout. For `prepare_module` run the returned command once. Edit the
returned checkout. For `host_worktree`, verify [consent](../../references/branch-consent.md)
and the requested base, reuse or create the authorized checkout and `attach-worktree`.

Before editing compare the intended behavior with the accepted design. For new or changed
interfaces, storage or consequential flows follow [design changes](../../references/design-changes.md).
Run `design-check --proposal FILE` on proposed full contents and obtain explicit approval
before the affected edit. Rerun `design-check` after generation or edits. Resolve scan gaps.
Reopen intake for changed semantics or plan for changed tasks.

Preserve existing work and established error handling. Add state, retries, fallbacks or
abstractions only for a concrete requirement or failure. For a known regression or critical
new behavior test the public path against an independent expectation. Where possible first
confirm the test detects the failure on the baseline, then prove the smallest fix.

- Autonomous → implement related tasks together. Delegate independent modules only with host
  support and authorization. Give each worker repository, task, module, checkout, task details
  and references. Wait for actual worker results. Otherwise work serially.
- Guided → work serially. Run a focused module check and record an ordered
  `checkpoint --module ID --step TASK --summary TEXT --check RECEIPT --artifact PATH` per task.
  Use `next` after each. Checkpoints need evidence, no additional human consent.

Verify the final module once with `verify --module ID`. Local checkout changes can stay
uncommitted. For remote targets or worktree integration commit only authorized intended
changes before final verification. Submit `submit-module ID --result FILE` with `status`,
`summary`, `completed_tasks`, `acceptance`, `artifacts` and actual `checks` receipt IDs.
If existing behavior already satisfies acceptance, keep the checkout unchanged and add
`outcome: no_changes` with a concrete `reason` and the same evidence.

Checkout completion integrates the single module directly. For worktrees use `merge-wave`
after verification, resolve and commit conflicts before retrying, then continue with `next`.
Cleanup is separate. After all integrations submit the [overall result](../flow/SKILL.md#results)
citing module evidence. Module verification requires no second semantic review.
