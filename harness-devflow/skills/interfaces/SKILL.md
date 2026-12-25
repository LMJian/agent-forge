---
name: interfaces
description: "Apply approved schemas and code generation at the selected interfaces stage of an active Harness workflow."
---

# Interface updates

Read [the runtime contract](../flow/references/runtime.md) and [the adapter contract](../../references/adapters.md). Run `next` for the selected `interfaces` stage only when selected and prior selected stages are complete.

Apply [design changes](../../references/design-changes.md) before editing schemas or running a
generator/mutating adapter. Verify that the concrete API/storage contract is explicitly approved;
otherwise prepare the design and select the approval route first. An omitted approval stage,
generation request or successful job is not approval of an undisclosed contract change.

Read the change inventory from design or intake. With no separate contract/generation work, record a specific skip reason; ordinary API implementation can remain in implement. For required separate changes, choose the project's existing generator/toolchain: OpenAPI, Protobuf, GraphQL, SQL migrations or another actual format. Configure an `interfaces` adapter that executes the update and reports evidence. No specific language or upstream repository is assumed.

Prepare the concrete schema changes and run `run-adapter interfaces`; supply existing authorization when the adapter performs external mutations. Verify generated outputs, compatibility and downstream dependency updates. Check the generated files against the exact revision and worktree returned by the adapter. Confirm upstream jobs actually succeeded when the adapter delegates asynchronous work. Record the adapter receipt and schema/dependency artifacts in the stage report.

Do not treat a missing tool, failed job or uncertain remote outcome as 'no changes'. Stop with the specific missing decision or failed evidence. Complete `interfaces` only with the validated result.

Submit with `submit --result FILE` **before** any separate Git commit. The receipt is bound to
the adapter's resulting revision and worktree. If the generator committed its outputs, use that
revision. Otherwise, after submission, commit only intended files when authorized and needed
(for example before planning a separate wave). If evidence is stale, inspect the actual outputs
and remote job before any retry. Never repeat an external write just to refresh a receipt.
Continue with `next`.
