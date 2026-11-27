# Partial failures and dependency outcomes

Apply only to the relevant changed behavior. `design-check` returns conditional
`review_requirements` for changed production Go functions containing loops or recognized dependency
calls. Test functions in `_test.go` do not trigger production behavior assessments.
It is a conservative syntax hint: a local formatting loop can be inapplicable, and indirect
calls or other languages can escape detection. The reviewer must add applicable areas that
the scan misses. This is not a proof that all business bugs have been found.

## What to verify

| Area | Required counterexamples and source boundary |
| --- | --- |
| `partial_failure` | `mixed_success`: one item denied/failed, another valid; successful independent items remain. Explain an accepted atomic operation as `not_applicable`, with its contract. |
| `dependency_outcomes` | `ready`, `confirmed_unavailable`, `empty_success`, `dependency_error`: trace consumer and actual producer, including error/empty-result conversion. A failed/timeout query is unknown; return an error, retry or keep state instead of treating it as confirmed disabled and pausing/withdrawing/deleting. |

An empty successful lookup may legitimately mean absent, or may be inconclusive: derive its
expected action from the actual contract. Do not prescribe one result for every business.
Follow the relevant unchanged producer repository read-only; no authorization to modify it is
implied. If unavailable, record the critical gap and block review. A mock that hands the consumer
`DISABLED`/`READY` cannot establish that the producer converts database/RPC failures correctly.

Use the accepted requirement/protocol as the independent expected behavior (`oracle`). Existing
code and assertions may contain the same bug. Run a counterexample that fails the faulty behavior
and passes the intended behavior, using the real conversion implementation where it matters.
Report precisely where mocks begin. Local/fault-injection checks do not establish live cross-service
behavior; keep any separately required live acceptance pending.

## Report contract

Add applicable areas to `details.behavior_review` in the existing review report. No new stage or
approval ledger is introduced. Each area has:

- `status`: `verified`, `not_applicable` or `unverified`.
- `reason` and `oracle`: explain applicability and the independent expected behavior.
- `sources`: bounded production anchors `{path, line, symbol, role}`; role is `consumer`,
  `producer` or `contract`. Cover every function flagged for that area. Verified dependency
  outcomes need both consumer and producer; a test/mock file cannot stand in for production.
- For `verified`, `mock_boundary`, `coverage_gaps: []`, and `cases` keyed by the scenarios above.
  Each case has `input`, `expected`, `expected_action`, `observed`, `check`, and
  `test: {path, line, symbol}`. Use the configured check name and include its actual successful
  current review receipt in the report's `checks`. The same real test/check may cover several cases.

For `mixed_success`, `expected_action` is `preserve_successful_items`. For `dependency_error`,
use `retry`, `return_error` or `keep_state`. Other cases use their contract's actual action.
`not_applicable` needs concrete source anchors, reason and oracle but no additional tests;
do not use it to hide a missing producer or a known untested critical path. `unverified` or
nonempty critical `coverage_gaps` blocks review. Tests passing and `findings: []` do not clear it.

Paths are relative to the owning repository. For relevant external producer code, save a bounded
read-only source extract under the task's `.harness/.../artifacts/` and include
`origin: {repository, revision, path}` on its source anchor. Lines refer to the saved extract;
quote the original location in `reason` if useful. Do not include credentials or unrelated data.
For deleted/renamed local functions, use a baseline extract with `origin.repository` equal to
the owning repository's absolute root, `origin.revision` equal to the task's `base_sha`, and
`origin.path` equal to the original relative path. This allows review without a nonexistent
current source file; an external producer extract cannot cover local changed functions.
The runtime snapshots source/test artifacts and checks line bounds, required fields/scenarios,
current command receipts and flagged-function coverage at review completion and the push gate.
It does not authenticate an external extract, prove that a symbol matches a line, or infer that
an arbitrary assertion/oracle is correct; the reviewer remains responsible for those judgments.
