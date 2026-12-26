---
name: server-tech-design
description: >-
  起草、评审或修订服务端技术方案。已有后端方案的完整替换稿、按原格式迁移职责、
  修改时序图与验收、追问只调数值也适用。Draft or revise backend designs, RFCs and focused contract checks.
  Skip code-only review, code tracing, implementation, translation and plain rewording.
---

# Server-side technical design

Resolve links from this Skill directory. Identify the requested deliverable and apply the user's
latest constraints first. A review or feasibility question alone authorizes no edits, publication,
implementation or workflow changes. Standalone tasks do not require Harness.

## Exact replacements / 整稿保留格式，只替换角色名或数值

用户要求按原格式给完整替换稿，仅迁移已有职责或调整数值时（含后续追问），执行本节即结束。职责交接直接替换原动作的端点，不得自行把原组件接到新组件下游。
**每轮都用[只读脚本](scripts/patch_tokens.py)生成正文**。它只读取原稿、打印结果，禁止写文件时仍可用。
直接使用下列命令，无需浏览源码、列目录或读模板。

1. **首次读稿只用这一条**。用本 Skill 的绝对目录运行
   `python3 -B <目录>/scripts/patch_tokens.py 原稿路径 --lines --index`。
   末尾是重复词位置。原样复制行号，冒号只区分同一行的同一个词。清单有截断时从带行号原稿补齐。
2. **按职责分组，一次生成**。把上条命令的 `--lines --index` 换成修改与保留参数。
   写入迁移，读取不动，要分别覆盖表格、依赖箭头、请求、应答、验收。
   如 `--role 4,11,17,18,25 Sender Relay --keep 6,13,19 Sender`。
   若报错，按提示核对整组后再改，不能猜行号或只为过检查标成保留。
3. **追问只改值，必须再次运行上轮成功命令**。在原命令追加 `--value` 改同一设置的所有位置，
   只有不同设置才用 `--keep`。如 `--value 4,25:1 8s 3s --keep 25:2 8s`。
   已改过同一数值时直接从原稿换到最新值。同一条件的解释不授权改写句子。
   **逐字复制结果直到末尾标点**，禁止再用 `--at`、管道或手写润色。若原稿为“超过 8s 后拒绝。”，
   用户说“只调到 3s，超时就不接收”，结果是“超过 3s 后拒绝。”
   不要附加诊断信息。

原稿改变或比较条件本身有变时重新核对。只有会话原文、工具不可用或禁止命令时，在内存中替换，
反向还原本轮替换后应与上轮稿逐字相同。遵守写入与交付限制。

## Take the shortest applicable path

For a local review use supplied evidence first. When citing lines, number each needed input
before filtering. Count blank lines and table headers. Skip repository
discovery, templates, unrelated references and full-draft checks. Stop when the requested judgment or edit and its direct effects are clear.

- **One field or contract question.** Give both verified anchors (`design-file:line` and
  `contract-file:line`, or precise document locations), the failing input, observable impact
  and smallest correction. Flag missing evidence. Check related uses only for a semantic change.
  **时间单位核对**。先固定数据流。契约决定传入的值，设计决定拿什么时钟和它比较。
  只分析题中给出的这条路径，避免把双方对调后列出相反结论。第一句指出实际会提前还是延后过期。
  用同一个具体数值对照原比较与修正后的比较。
  时钟 ≥ 截止值时触发，毫秒时钟直接比秒值会提前，反过来会延后。给出实际与应有触发点。
  保留协议，换算到同一单位。若比较方式或时间基准未知，说明缺口，避免猜方向。
- **Wording only.** Preserve terms, actors, numbers, conditions, negation and technical meaning.
  Return the requested edit. Expand only for an ambiguity or requested language standard.
- **Full review.** Use [review output](references/review-output.md) for severity and evidence.
  Lead with consequential findings. Verify affected assumptions, contracts, diagrams and failure
  cases. For a clean review, state coverage and remaining gaps. Only edit when asked.
- **Draft or revise behavior.** When retaining wire fields, quote the caller's exact declaration,
  including its type, name, field number and optionality where provided. Never invent a missing tag.
  Continue below. On a follow-up, start from the latest accepted
  draft and apply just the changed decision. Keep the user's ordering and protected content.
  For a format-preserving edit replace only the affected tokens, even within a changed line.

**Scope applies to every path.** With no file writes, respond in chat. Skip caches, saved
fallbacks, stage transitions, publication and ignored artifacts. For an existing Harness task,
`status --packet` with Python `-B` and `GIT_OPTIONAL_LOCKS=0` previews context only. Do not run
`design-check` in that mode, as it writes a scan. Reuse a scan only if base, inputs and scope
match. Otherwise inspect the relevant diff in memory, state the missing coverage and keep the
gate pending. A prohibition on product edits still permits authorized review artifacts.

For any online edit or edit plan, including the first patch, apply
[annotation protection](references/delivery.md#protect-review-annotations). Immediately recheck
the revision, affected blocks and threads. Rebase content on drift and preserve all comment anchors.
Bind the revision when supported. Otherwise reread just before writing, disclose the remaining race
and avoid any replacement that could lose concurrent edits.

## Establish the effective design

1. Identify the business goal, audience, existing capability, gap, agreed limits and one
   representative scenario. Use accepted changes and dated follow-ups over stale summaries.
   Separate observed behavior, proposed changes, estimates and actual verification. A later
   question, candidate dependency or example number is not an accepted decision.
2. For repository-backed drafts or proposed behavior changes, use [baseline discovery](references/recon-inputs.md).
   Prefer supplied reports and Harness inputs, then the consumer project's declared locations,
   `.artifacts/` and `.harness/runs/*/artifacts/`, including hidden or ignored paths within scope.
   Match repository, task, branch and source version. Check relevant linked evidence and uncommitted
   changes. Carry forward retain/replace/remove decisions, validation scenarios and unresolved gaps.
   Verify only missing or changed facts directly. Preserve the baseline and anchor claims to exact sources.
3. Resolve key terms, ownership, routing, defaults, failure and recovery before choosing headings.
   Reuse an existing mechanism when it meets the requirement. Justify new state, configuration,
   indexes or retries against a concrete gap. For an unresolved choice, offer a recommendation
   and trade-off, defer dependent questions and continue independent work. Reuse settled decisions.

## Keep the draft consistent

Use the [revision gate](references/revision-gate.md) before drafting and before delivering a
cross-component design or behavior change. Reapply the affected checks when scope or dependencies
change. Keep the working checks out of the deliverable.

- **When responsibility moves, replace the endpoint of the existing action.** If X sends to
  Y and Y replies to X, moving that action and reply to Z gives X → Z and Z → X. Preserve the
  original action labels. Never insert a new hop back to Y or infer a storage role from its name
  without evidence. Keep Y's other roles unchanged. Verify sender, receiver and direction in
  each actual dependency arrow and sequence message against the owning table row. Recheck examples,
  failures, rollback, acceptance boundaries and old aliases. Name the new owner and evidence
  location in the handoff when permitted.
- Teach an engineer with about two years of backend experience and no domain background unless
  the user specifies another audience. Follow [writing guidance](references/writing-style.md)
  for drafting and readability work. Apply its Chinese ASD-STE100 core principles to prose,
  findings and diagram labels. Put the problem, solution, scope and main flow first.
- Select relevant [sections](references/section-guide.md). For a cross-component change that
  needs both views, place the dependency diagram, core sequence and change scope (Spec and Plan)
  together near the front. Share component names and one scenario across them. Show recovery in
  the sequence when it matters. For a small change, a single flow may suffice. Use a required
  template when supplied, otherwise [this template](references/template.md) is optional.
- Give each changed contract its own [field-delta table](references/section-guide.md#field-deltas).
  Distinguish additions from reused fields with new values, mappings or behavior. Explain
  callers, lifecycle and changes to wire schemas, keys, tables and value shapes. For a new
  history read path, check [saved and filtered outcomes](references/first-delivery-review.md#contract-readback)
  before drawing. Keep constraints near the affected decision. Avoid duplicating the diagram in prose.
- Consolidate edits in the owning sections. Repair references and preserve open decisions with
  their consequences. Before handing off a new or substantially revised draft, check its actual
  contents against the [first-delivery review](references/first-delivery-review.md) and applicable
  [engineering checks](references/review-checklist.md). Check [diagrams](references/diagram-checks.md)
  separately for source, syntax and visual inspection. Report unverified steps. Missing tooling
  does not authorize installs, GUI access or publication.

## Delivery and approval

Honor explicit output and write limits. For new documents or conversions, resolve the
[destination](references/delivery.md) early. Default to Lark/Feishu where authorized and available,
otherwise save a Markdown fallback when allowed. Preserve existing locations. Read back affected
content and resources. Report the actual endpoint, meaningful gaps and next decision.

Obtain explicit user approval before implementing a material API, storage or core-flow change,
including a newly discovered deviation during coding or review. Describe reason, scope, affected
contracts, impact and validation. Continue independent work. Reuse existing approval for unchanged
scope. An implementation request alone cannot approve an undisclosed expansion.

When invoked by Harness, follow the supplied operation, input artifacts and output directory.
Return the design or findings to the owning stage, without advancing workflow state or implying
approval. Keep a separate review invocation. When artifact writes are allowed, use `design-check`
for code changes, inspect unsupported files and semantic limits, and include the scan with the
actual decision in existing stage evidence. It cannot authorize an edit. A shared draft may
cover multiple modules. Load [evaluation cases](references/evaluation.md) only for Skill maintenance.
