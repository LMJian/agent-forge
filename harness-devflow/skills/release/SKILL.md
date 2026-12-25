---
name: release
description: "Use only for requested release readiness, deployment or verification work in an active Harness task with target=deployed. Skip definitions, explanations and questions that pause the workflow."
---

# Release readiness and deployment

If the user pauses the task or only asks a conceptual question, answer directly without
entering a stage, recording a decision or invoking an adapter.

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
