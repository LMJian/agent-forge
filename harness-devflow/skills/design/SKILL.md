---
name: design
description: "Write module designs for the selected design stage of an active Harness workflow."
---

# Technical design

Use the current `next` packet and recon baseline. Resolve only missing, changed or consequential assumptions in code. Optional local knowledge can supplement those facts.

Apply [design changes](../../references/design-changes.md). Make interface/storage additions,
modifications and removals explicit, with concrete contracts and affected flows. A material
revision needs a new decision for its unapproved scope before implementation; updating a document
to match code does not establish approval. Preserve approved choices and the user's document style.

Read `professional_method` from `next`. For `builtin`, continue below directly without
preparing or recording another capability invocation. For a professional provider, use
[capability handoff](../../references/capabilities.md): `use-skill design --reason ...`,
read its request and pinned skill, draft the design, then `record-skill design --result ...`.
Backend auto selects bundled [server-tech-design](../server-tech-design/SKILL.md).

Design modules in dependency order. Cover interface contracts, persistence and invariants, data lifecycle, main/error paths, idempotency and concurrency when relevant, compatibility, alternatives and their tradeoffs. Tie decisions to acceptance IDs. Document rollout, observability and rollback proportionally to the actual change. Include capacity assessment when new fanout or downstream load makes it material.

Reuse intake's [engineering budgets](../../references/engineering-budgets.md): quantify relevant
chain cost, retry ownership, bounded maintenance/data size and preserved behavior; do not
add duplicate mechanisms or compatibility without an actual requirement.

Use a cohesive shared design with module sections, or separate module documents when that helps review. `details.designs` maps every module ID to a listed artifact; several modules may point to the same document. Include interface changes when applicable. Preserve the professional design's structure instead of wrapping it in another duplicate technical proposal. Resolve material decisions while preserving prior approvals.

Complete `design` and follow status. A design correction uses `reopen design --reason ...` to invalidate selected downstream work. Worktree creation and implementation belong to implement; detailed task planning belongs to plan.

Submit with [the shared result contract](../flow/SKILL.md#results).
