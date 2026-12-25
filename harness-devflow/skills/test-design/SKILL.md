---
name: test-design
description: "Define acceptance-mapped scenarios for the selected test_design stage of an active Harness workflow."
---

# Test scenario design

Use the current `next` packet. Read requirements and selected design or audit artifacts.

Start from recon validation scenarios and the design's verification section. Reuse or reference those scenarios, assign stable IDs, and add only missing boundaries, errors and regressions. Each scenario needs preconditions, action, expected outcome and acceptance IDs. Choose unit, contract, integration or end-to-end checks according to the project, without requiring a runner/platform or recreating the same scenarios in several documents.

The report's `details.scenarios` contains unique `id` values and nonempty `acceptance` arrays. Together these must cover every acceptance criterion. The detailed scenario artifact also records data/environment needs and expected verification commands where known. Ensure planned checks assert behavior instead of mirroring implementation structure.

Reuse [engineering budgets](../../references/engineering-budgets.md) and add only applicable
counterexamples: growing unrelated data, stacked retries, stalled scans, oversized roots or
lost existing behavior. Assert measured bounds and outcomes, not source strings or test counts.

Complete `test_design`, then follow the next selected stage in status. Executable tests are implemented with the code and exercised during verification; this stage does not submit cases to an external service.

Submit with [the shared result contract](../flow/SKILL.md#results).

## Host verification contract

Follow [the host contract](../../references/codex-workflow.md). Prefer command/API/replay checks;
use authorized GUI actions when appropriate. Reserve human cases for stated limitations and group
them into a batch. `verify` runs selected checks and records command cases; `test-progress` reports
remaining cases. Product-level outcome evidence is required in `profile=codex` mode, independently of passing
unit/build checks. A user waiver remains an exclusion. Do not repeat manual work after the same
failure: preserve inputs, diagnose and verify the changed product path before requesting another run.
