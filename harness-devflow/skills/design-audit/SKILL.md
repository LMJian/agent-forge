---
name: design-audit
description: "Audit acceptance coverage and module contracts at the selected design_audit stage of an active Harness workflow."
---

# Design audit

Use the current `next` packet. Read intake and each design artifact against the [review criteria](../../references/review-criteria.md).

Check [design changes](../../references/design-changes.md): the proposal must expose actual
interface/storage changes, their necessity and affected flows. Audit approval coverage separately
from technical correctness; an agent's clean design audit is not the user's approval to implement.

Read `professional_method` from `next`. For `builtin`, use the checks below directly; no
extra capability preparation/result is needed. For a professional provider, follow
[capability handoff](../../references/capabilities.md): `use-skill design_audit --reason ...`,
read its request and pinned skill, then normalize its actual findings with `record-skill`.
Backend auto uses bundled server-tech-design in **review** mode. When this separate audit
stage is selected, a draft's self-check does not replace it.

Use provider findings plus focused correctness/robustness checks. Concentrate the Harness audit on acceptance coverage, cross-module field/contract agreement, dependencies and unresolved blockers. Reuse the baseline and design's evidence, tracing only unsupported or changed assumptions. Use independent reviewers only when available and authorized; otherwise review inline. Do not repeat the provider's complete checklist as another public document.

Write actionable findings with severity `blocker`, `warning` or `suggestion`, evidence anchors, the affected module and a proposed correction. A blocker means the design cannot meet an acceptance criterion or creates a concrete unacceptable failure. Avoid elevating stylistic preferences.

For accepted bounded corrections, reopen design, amend the affected artifacts, and rerun downstream audit. Ask only for unresolved product/architecture decisions or authority beyond the task. Stop after the configured attempt budget if the findings do not converge. Complete with an explicit findings array, including `[]` for a clean audit. Unresolved blockers cannot pass.

Submit with [the shared result contract](../flow/SKILL.md#results).
