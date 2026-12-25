---
name: intake
description: "Define acceptance and implementation tasks for the intake stage of an active Harness workflow."
---

# Requirement intake

Use the current `next` packet. Preserve prior decisions and the pre-change baseline. Map the
requested behavior to existing components. For unclear behavior or an explicit recon binding
follow [capability handoff](../../references/capabilities.md). Automatic recon uses the bundled
[brownfield-recon](../brownfield-recon/SKILL.md) when needed. Honor configured providers.

Write one short decision artifact with scope, observable acceptance IDs, module ownership,
existing behavior to keep or change, approach and open decisions. Link available evidence.
Prefer one module. For material or uncertain contracts follow [design changes](../../references/design-changes.md).
Use server-tech-design for the concrete backend proposal and select `design_approval`.
For instrumentation map each field to an existing source and missing behavior
[before coding](../../references/review-scope.md#observation-only-work). For UI include
[platforms and states](../../references/ui-review.md).

For Codex fill `result_template`. The linked IDs are editable. Expand tasks, criteria and
scenarios to cover the actual scope. The template never establishes acceptance.

- Explain feasibility. Set `risks` to `[]` only after a low-risk assessment. For uncertain
  platform behavior consult primary documentation. Prove critical assumptions with the
  smallest representative `run-check` experiment before committing to the architecture.
  Use the [packet contract](../../references/codex-workflow.md#decide-and-prove) for risks,
  alternate executors, previews and complex journeys. Unproven critical risks block intake.
- Cover every criterion and every step through the final observable side effect with product
  scenarios. Set step proof from the requirement (`runtime` or `artifact`). Check that any
  suggested command and proof match that boundary. Supply an independent oracle. Builds,
  mocks and replay cannot establish live behavior. Keep unavailable steps visible.
- Assign every criterion to a module and verifiable task.

Every profile requires `details.engineering`. For each area in `next.engineering.areas` supply
`reason` and `checks`. Include at least one configured final review regression for
`minimal_change`. Other areas can use empty checks only with an inapplicability reason.
Pin [measured bounds](../../references/engineering-budgets.md) for affected resource areas.

For every profile, including Codex, fill `details.approach` when design is off and
`details.verification` when test design is off. These describe the overall approach and
acceptance check in addition to individual task checks. See [intake fields](../flow/references/runtime.md#stage-result-bodies).
Submit with [the shared result contract](../flow/SKILL.md#results).
