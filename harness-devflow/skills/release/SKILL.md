---
name: release
description: "Active Harness release only. Skip Q&A and copywriting. Check readiness or deploy with explicit consent."
---

# Release readiness and deployment

Release approval accepts a readiness plan. Deployment needs explicit execution authorization.
Only verified execution and health evidence establish completion. If asked to pause or explain,
answer only the question without advancing the task, recording a decision or invoking
an adapter.

Proceed only for a requested action in the owning Harness task's `release` or `deploy` stage.
For a status check, inspect existing evidence without starting or repeating a deployment.

Read [the runtime contract](../flow/references/runtime.md), [review criteria](../../references/review-criteria.md), and [adapter contract](../../references/adapters.md) when deploying.

Release and deploy run only for a deployed endpoint. Local/PR/merged endpoints exclude both. At `release`, assemble evidence for verification, rollback, observability and risks. Use `details.checklist` entries with status `pass` or `not_applicable` and a concrete explanation. Apply migrations, capacity, secrets, compatibility and rollout controls where relevant. The selected PR must have been observed merged.

Include exactly `target`, `environment` and `version` in `details.deployment`. Submit the packet and show the user these values, verification results and rollback plan.

1. At `release`, use `approve release --actor <person> --note '<actual readiness decision>' --decision '<JSON>'`.
2. At `deploy`, use `run-adapter deploy --authorization '<actual execution decision>' --decision '<JSON>'`.

For **each** action, start with its current `decision_template` from `status` or `next`. Verify the actor, source reference, action, exact deployment and any expiry against the latest human decision. Record `status` as `approved` only for explicit, applicable authorization. A single message may cover both actions if it explicitly grants both. Readiness alone never grants execution. Never fill missing consent from the template. See [decision fields and examples](../../references/adapters.md#deployment-decisions).

Stop on a denial, unresolved condition, partial scope, withdrawal or ambiguity. Recheck the source before execution. For superseded or legacy approval, inspect any existing deployment and `reopen release`. For changed execution consent alone, `reopen deploy`. Neither operation cancels an existing job.

The adapter must deploy the approved version, wait for the real job outcome and return a deployment identifier. Verify health through actual project checks. A submission ID alone is not proof of success. If the user removes deployment from scope, change the endpoint with `configure-flow`; do not mark a skipped deployment as a deployed deliverable.

Complete `deploy` with its successful receipt and evidence. On failure preserve logs and follow the applicable rollback/repair decision; do not silently redeploy indefinitely. Follow status afterward: capture knowledge only when selected, otherwise finish at the verified deployment.

Submit with [the shared result contract](../flow/SKILL.md#results).
