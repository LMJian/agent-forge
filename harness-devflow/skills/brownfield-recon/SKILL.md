---
name: brownfield-recon
description: Trace existing code paths, failures and compatibility across modules or repos. 查清老逻辑、请求到哪断了、改动会影响谁、哪些能复用。Use for unclear behavior before a fix, refactor or migration. Skip standalone syntax questions, supplied single facts, routine edits and design-only reviews.
---

# Brownfield Recon

Use the installed Skill directory for its scripts and references. Keep the investigation within
the user's repositories, paths, revisions and permitted actions. Recon is read-only apart from
authorized local reports. It grants no permission to edit code, knowledge pages or remote systems.
A scoped collector request takes precedence over preliminary direct reads.

## Choose the smallest useful first step

- **A fact already in the prompt** — answer from that evidence. No commands, inventory, saved
  report, advice on approval or readiness assessment. If a key fact is missing and commands are
  prohibited, state the narrow gap.
- **One caller, condition or failure** — read the allowed declaration and the relevant caller,
  branch or test. Stop once the answer and its limit are clear. Skip knowledge discovery, Git
  history and reference guides unless a specific uncertainty requires them.
- **Scoped collector request** — the following command is the first project action. Pass only the
  supplied paths (repeat `--scope` for several). No preliminary `ls`, `find`, global globs or file
  previews. This skips repository-wide Git, knowledge and task metadata.

```bash
python3 -B <absolute-skill-dir>/scripts/collect_evidence.py --repo-root . --source-only --scope <path> --keyword '<term>' --output -
```

For a coverage question, report what matched, what was excluded and any incomplete results, then
stop. A matching name in an ignore rule does not authorize reading its target. Never bypass
exclusions with a manual read, glob override or individual file argument. Only use an explicitly
selected file if the user authorized that file. Exclude likely credential files (`.env*`, keys,
credential stores, package-manager and secret configuration, token dumps) before searching.
Do not follow symlinks. Common assignment redaction cannot make arbitrary output safe to share.

## Establish behavior for the requested decision

Read applicable instructions. Honor a user-specified knowledge location or earlier report first.
Use relevant project docs and supplied knowledge hits as leads. Check current behavior in the
requested source revision or runtime. Missing documentation does not imply missing code.
Keep accepted target decisions separate from current facts. A historical question needs no
design decision. Preserve existing edits, authorizations and requested endpoint.

Trace a representative input through entry, configuration, mapping, implementation, response and
a consequential failure. Show the first divergence that answers the question. Check generic
handlers, not just matching names. A test read is not a test executed. Distinguish implementation,
enabled configuration, observed execution and downstream application. Expand only the boundaries
that change the answer.

For **multiple modules, repos or environments**, start by grouping the actual observations by
the **entire literal ID**. A suffix, a retry and a similar timestamp do not establish identity.
Show one short row per requested ID with its last matching observation, caller version, region
and next unverified hop. Call out misleading near-matches separately. Treat a log from another
ID as unrelated unless a recorded mapping links the two. An ACK alone proves acceptance only.
Then trace the pinned SDK and routing per row. Label predictions explicitly. Verify a missing
hop with an exact-ID read before recommending a replay or configuration change.

Compare additions **and retained behavior** in candidate
and pinned contracts. Check relevant available refs before declaring a capability missing.
Do not assume that a newer branch contains older methods or is deployed. Read-only inspection
does not require switching branches. When a dependency is unavailable, explain which decisions
remain possible and what evidence the affected step still needs.

Consult only the applicable section as needed:

- [Path tracing](references/search-playbook.md#trace-the-affected-path) for shared state, async work, fan-out and retry costs.
- [History](references/search-playbook.md#history-and-revision-identity) or [available candidates](references/search-playbook.md#capability-availability) for revision and compatibility disputes.
- [Collector](references/search-playbook.md#collector-usage-and-limits) for larger inventories, workflow metadata and search gaps. Inspect
  `inventory.coverage`, `searches`, warnings and skipped inputs. Partial or failed queries cannot establish
  absence. Report unconfirmed process cleanup separately. A complete search covers only eligible files.

## Answer, hand off or continue

Lead with the conclusion, decisive source locations and consequential uncertainty. Refresh prior
findings only when scope, relevant inputs, configuration or runtime observations changed. Preserve
earlier evidence and point to the effective conclusion when new facts supersede a plan.

For authorized development, capture a compact baseline before editing. Record source identity,
retained/replaced/removed behavior, why it changes and the checks needed. Preserve required
safety and compatibility. Do not invent compatibility for an explicitly unreleased interface.
Use [the report contract](references/report-contract.md) for a durable handoff. Prefer a single
`report.md` in the consumer project's designated artifact directory. Include the latest goal,
affected dependencies, local changes and remaining evidence gaps. Inventory JSON alone cannot
establish readiness. Assess only the requested phase as READY, READY_WITH_GAPS or BLOCKED.
Ask only about consequential missing information. Continue the authorized work when safe.

**Harness invocation** — use `request.json`, supplied input reports and artifacts. For inventory
use the wrapper's `collect-recon --scope ... --keyword ...` when permitted. Respect stricter
read-only or path restrictions and report any resulting gate gap. Collection scopes accumulate.
Include directly inspected callers, configuration and contracts in `details.evidence_paths`.
Preserve directory coverage for additions and deletions. Write the requested report in
`output_directory` and return its path in `artifacts` to the intake wrapper. Recon does not
authorize edits, approve gates or advance workflow state by itself.

Maintainers can [evaluate investigation decisions](references/evaluation.md) separately.
