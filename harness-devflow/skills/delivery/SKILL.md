---
name: delivery
description: "Deliver an active Harness task to its selected pushed or PR/MR endpoint using project adapters."
---

# Code delivery

Use the current `next` packet and [adapter contract](../../references/adapters.md) for `push` or `pr`.

Confirm review covered the actual interface/storage changes and their approval under
[design changes](../../references/design-changes.md). An unapproved material delta blocks delivery;
a push request and passing tests do not approve an undisclosed design expansion.

These stages are selected by the task's pushed/PR/merged/deployed endpoint; a local endpoint excludes them automatically. Prepare the concrete destination and content before an action that still needs authorization. Reuse existing authorization; configuration alone does not authorize external mutation. If the user changes the endpoint, use `configure-flow --target ... --reason ...`; selected delivery stages cannot be silently skipped.

For an existing MR follow [remote CI readback](../../references/review-scope.md).
After push use mr-status for the exact SHA. Report outstanding checks and stale
metadata separately. Refresh status without repeating the write.

At `push`, run `gate`, then the configured push adapter. The built-in Git adapter requires an explicit remote and never force-pushes. Verify the remote branch SHA and report the actual remote and reviewed commit. A `pushed` endpoint finishes here once any other selected checks/knowledge stages complete; it does not create a PR.

At `pr`, prepare a reviewer-facing title and body describing the problem, final behavior and validation. Use files for multiline content. Run the configured PR/MR adapter and require a real identifier/URL. Adapters must reconcile existing requests before retrying uncertain creation; do not create duplicate PRs after a timeout.

The report includes `adapter_run` and local delivery artifacts. Complete the current stage and return to the router. A PR endpoint finishes after PR creation plus any selected knowledge capture; it does not wait for merge or release approval. Creating a PR does not imply permission to merge it, publish comments, deploy production or send messages.

Submit with [the shared result contract](../flow/SKILL.md#results).
