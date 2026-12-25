---
name: monitor
description: "Observe PR/MR and CI for an active Harness monitor stage; schedule follow-up only when explicitly requested."
---

# Review request monitoring

Use the current `next` packet and [adapter contract](../../references/adapters.md). Monitor only merged or deployed endpoints with a real PR/MR receipt.

Run the read adapter once. It must return observed state and any available CI/review signals for the recorded request and commit. Open or closed-unmerged requests cannot complete this stage. A merged request can complete it using its adapter receipt and a summary artifact.

Classify feedback: reproducible code/test defect, environment failure, design/product decision, non-actionable suggestion. Fix authorized bounded defects, commit and reopen review; rerun the normal downstream sequence. Draft a response only when useful, and send comments/messages only with explicit user authorization. Never auto-merge or force-push.

On resume check `status` or `next` for `monitor`. Verify its provider, handle, task and target
against the host. Reuse a live matching schedule. If replacement is authorized, reconcile
the old job first and record the new one with `--replace-handle OLD`. If the scheduler is
unreachable, report uncertainty and avoid creating a duplicate.

If the user requests ongoing monitoring, use the host's real scheduler if available and record its returned handle with `record-monitor --provider ... --handle ...`. Keep the same owning checkout/task. The saved prompt invokes this skill, inspects actual state and stays quiet unless there is meaningful change, completion, failure or required user action. Choose an appropriate interval (15 minutes is a reasonable default). CLI-only hosts can use an explicitly configured CI/webhook scheduler or manual one-shot runs; never claim a scheduler exists when it was not created.

When merged, closed, aborted, no longer selected or blocked, cancel the actual job only with applicable authorization. Otherwise disclose the active schedule. Recording/deleting a state handle alone does not cancel a scheduler. On merge follow status: a merged endpoint needs no release approval; deployed continues to release. On closure report the outcome and let the user choose the next action.

Submit with [the shared result contract](../flow/SKILL.md#results).
