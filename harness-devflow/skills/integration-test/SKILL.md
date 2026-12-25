---
name: integration-test
description: "Run the selected integration stage and acceptance scenarios of an active Harness workflow."
---

# Integration verification

Use the current `next` packet. Local suites run before push by default. Select `integration_position: after_push` only for a pushed revision or preview with a remote endpoint.

Map selected scenarios, or intake acceptance and planned verification when no test-design stage exists, to executable integration tests using the project's runner. The target may be local processes, containers, a preview environment or a specified test system. Keep setup within scope and secrets in existing stores.

Run `verify` for the configured integration checks. It also records matching Codex command cases.
For a focused `run-check <name>`, record the associated cases with `record-case` and the actual
receipt. Read the logs and distinguish product failures, test defects, environment or data issues
and unknown causes. Preserve the assertions while fixing the cause.

For an accepted pushed preview, inspect `test-progress` for cases due at integration. Verify
the pushed revision in the target environment. A reopened integration needs fresh receipts.
Keep delivery pending until the full ledger and all current integration checks are satisfied.
Entering a retry cannot erase a failure. For an authorized change removing failed integration,
reopen intake (review for review-only tasks) and record the scope decision before disabling it.
If a configured command loses its required proof or moves stages, revalidate the intake packet.

Product or test code fixes require `reopen review` and fresh checks and the task's selected downstream sequence again. A changed design or acceptance criterion reopens the corresponding earlier stage. Environment-only failures may be retried after actual repair. Stop at the configured retry budget or a decision outside the task.

Complete with test artifacts and actual receipt IDs. For objective inapplicability within
the accepted scope, record the concrete reason and skip without another approval. Removing
an explicitly required check or accepted coverage needs the user's scope decision. Missing
infrastructure/credentials and failed checks are blockers, not inapplicability.

Submit with [the shared result contract](../flow/SKILL.md#results).
