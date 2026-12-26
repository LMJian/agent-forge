---
name: review
description: "Harness 审查。Check a task diff against saved acceptance. For a read-only question use one brief lookup. Skip general writing."
---

# Review a Harness change

## Answer a bounded question

For an inspection, status question or specific finding, start from the saved goal
and acceptance. Run once if missing, using the script two levels above this Skill's
directory (`../../scripts/harness.py`, relative to `skills/review/`):

`python3 <plugin-root>/scripts/harness.py --repo <checkout> --task <id> status --brief`

If no ID was given, omit `--task <id>` for the unique active task on this branch.
Respect file access limits. If ownership is unclear or evidence is stale, report
the gap. Never infer the requirement from old code.

Check only the relevant diff against `review_context.base_sha` and the saved
agreement, including relevant untracked files. Give the finding, location and
counterexample or evidence limits. Stop when answered. No stage writes, repeated
state reads or reference bundle. Even `design-check` can write an artifact. Use `status --packet` only for a specific missing
input. This answer cannot certify a full review.

## Formal review

For a full audit, verification or a stage decision, follow the
[complete review procedure](references/formal.md). Preserve read-only limits
even for a full audit. Submit, fail or advance only with authorization.
