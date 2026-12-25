---
name: intake
description: "Active Harness 需求分析与验收条件. Define acceptance criteria, scope, feasibility and tasks."
---

# Requirement intake

Use the current packet. Preserve prior decisions and the baseline. Map the behavior to
existing components. For unclear behavior or bound recon follow [handoff](../../references/capabilities.md).
Honor configured providers. Automatic recon uses [brownfield-recon](../brownfield-recon/SKILL.md).

Write one short artifact with scope, acceptance IDs, modules, retained and changed behavior,
approach, open decisions and evidence. Prefer one module. For material or uncertain contracts
follow [design changes](../../references/design-changes.md). For a concrete backend proposal
use server-tech-design and select `design_approval`. Map instrumentation fields to sources
and missing behavior [before coding](../../references/review-scope.md#observation-only-work).
For UI include [platforms and states](../../references/ui-review.md).

Every profile needs `details.approach` when design is off and `details.verification` when
test design is off. Include `details.engineering` with `reason` and `checks` per listed area.
`minimal_change` requires a configured review regression. Empty checks need an inapplicability
reason. Pin [measured bounds](../../references/engineering-budgets.md) for affected resources.

For Codex fill the complete `result_template`. Adapt linked IDs and expand tasks as needed.
The template cannot establish acceptance.

- Assess feasibility. Use `risks: []` only for low risk. Check uncertain platform behavior
  against primary documentation. Prove critical assumptions with a small representative
  `run-check` before choosing the architecture. Unproven critical risks block intake.
- Assign every criterion to a module and verifiable task. Cover all criteria and journey
  steps through the final side effect with product scenarios. Select step proof (`runtime`
  or `artifact`) from the requirement. Confirm each proposed check measures that outcome
  against an independent oracle. Builds, mocks and replay cannot prove live behavior.
  Keep unavailable steps visible. See [complex cases](../../references/codex-workflow.md#decide-and-prove).

For a small local fix use `submit --result FILE --prepare`. Otherwise follow
[intake fields](../flow/references/runtime.md#stage-result-bodies) and [submission](../flow/SKILL.md#results).
