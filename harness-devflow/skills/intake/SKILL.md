---
name: intake
description: "Active Harness intake only. 需求与验收条件. For setup or an unknown stage use flow first."
---

# Requirement intake

Use the saved decisions and baseline. Inspect affected code directly for a well-specified
local change. When `professional_method.required` is true or the baseline is unclear,
follow [handoff](../../references/capabilities.md). Prepare `use-skill recon --reason ...`
before collection. Use the request's readiness phase and its own receipts only.
Automatic recon uses [brownfield-recon](../brownfield-recon/SKILL.md).

Write one short artifact with scope, acceptance IDs, modules, retained and changed behavior,
approach, open decisions and evidence. Prefer one module. For material or uncertain contracts
follow [design changes](../../references/design-changes.md). For a concrete backend proposal
use server-tech-design and select `design_approval`. Map instrumentation fields to sources
and missing behavior [before coding](../../references/review-scope.md#observation-only-work).
For UI include [platforms and states](../../references/ui-review.md).

Every profile needs `details.approach` when design is off and `details.verification` when
test design is off. Include `details.engineering` with `reason` and `checks` per listed area.
For `minimal_change.checks` choose actual names from `engineering.eligible_regressions`.
For other areas, check bindings need matching `measured_areas`. Give reasons for inapplicable
areas and pin [measured bounds](../../references/engineering-budgets.md) for affected resources.
Findings require severity `blocker`, `warning` or `suggestion`. Use `[]` when clear.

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
