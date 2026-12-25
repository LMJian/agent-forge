# Platform adapters

The core depends on Python 3.10+ and Git. A project can use any language, documentation
format, test runner, code host or deployment target. Checks consume an exit code; adapters
add a small JSON response. Nothing contacts an external platform until its configured
command is actually invoked.

## Project configuration

`checks` and `adapters` are maps in `.harness/project.json`. A check has `argv` and optional
`timeout_seconds`; an adapter also declares `effect: read | local | external`. The effect is
an operator-authored declaration, not a sandbox. Treat project command configuration as
executable code. The runtime records existing authorization for external adapters; it does
not grant new permission or replace the host's sandbox.

Available adapter slots: `interfaces`, `push`, `pr`, `monitor`, `deploy`.
The core doesn't require a document-publishing adapter: local artifacts are the review packet,
and a user-authorized connector can publish them and add a URL to the packet.

```json
{
  "push": {
    "argv": ["python3", "{plugin_root}/adapters/git_push.py", "--remote", "origin"],
    "effect": "external",
    "timeout_seconds": 240
  },
  "pr": {
    "argv": ["python3", "{plugin_root}/adapters/github.py", "--repo", "OWNER/REPOSITORY", "--base", "main",
             "--title-file", "{artifact_dir}/pr-title.txt", "--body-file", "{artifact_dir}/pr-body.md"],
    "effect": "external",
    "timeout_seconds": 300
  },
  "monitor": {
    "argv": ["python3", "{plugin_root}/adapters/github.py", "--repo", "OWNER/REPOSITORY"],
    "effect": "read",
    "timeout_seconds": 120
  }
}
```

This is an example `adapters` value, not a usable configuration until the repository and
base branch are replaced with verified values. `origin` is an example; select the intended
remote. GitHub CLI is optional and must already be installed/authenticated if selected.
The GitHub adapter reconciles an existing open request on the same head/base, checks its
head SHA, creates a request using explicit title/body files, or observes the recorded PR.
The receipt pins the repository, source branch, target branch and reviewed commit. Monitor
rechecks all four plus the PR URL and number. For an older receipt missing those pins,
inspect the existing PR and refresh the PR stage against the authorized target before
monitoring. Do not create a second request or accept a retargeted merge.
It never merges or posts comments. Closed-unmerged requests stay non-complete.

GitHub flags/fields were checked against the primary CLI manuals:
[create](https://cli.github.com/manual/gh_pr_create),
[list](https://cli.github.com/manual/gh_pr_list),
[view](https://cli.github.com/manual/gh_pr_view).
Provider tests use a fake executable for contract/error cases; live GitHub authorization is
not part of the core test suite.

## Request

The subprocess receives `HARNESS_REQUEST`, an absolute path to a JSON file, plus
`HARNESS_TASK`, `HARNESS_STAGE`, `HARNESS_IDEMPOTENCY_KEY`. It inherits the existing process
environment; no tokens are written into project configuration by the plugin.

The request contains:

- `schema_version`, `task`, `goal`, `stage`;
- `repository`, `branch`, reviewed `head`, `base_ref`, `base_sha`;
- `artifact_directory`, `idempotency_key`;
- `prior_results`: successful adapter responses, useful for locating an already-created PR.
- For deploy, `release` carries the approved `head`, `approval_digest` and `deployment`.
  Approval requires `details.deployment` with nonempty `target`, `environment` and
  `version` strings. Verify the authorized scope against the configured destination
  before writing. Return the same three fields in `deployment` from the actual
  service response. A missing or mismatched observation requires reconciliation.
  Reopen release for older packets or approvals missing this binding. Inspect any
  prior deployment before retrying. The approval stores the actor and decision,
  while the execution receipt stores its own authorization, scope and approval digest.

For example, after a user explicitly authorizes deploying billing v1 to staging, use

```sh
run-adapter deploy --authorization 'Deploy billing v1 to staging' \
  --deployment-scope '{"target":"billing","environment":"staging","version":"v1"}'
```

Supply the original execution decision and derive the three fields independently from
that decision and its context. A direct confirmation may refer to the scope just shown.
The host verifies that the decision covers this exact execution. The runtime requires
the fields to match the approved release before launching the adapter. It cannot infer
all scope constraints from prose. Never substitute the approved scope for a missing,
pending or conflicting execution decision.

Relative command paths and arguments resolve from the consumer working directory. Placeholder
substitution is limited to documented tokens in argv. Do not interpolate a shell string.
The timeout covers the subprocess; on POSIX its process group is terminated on timeout.
Diagnostics belong on stderr; adapter stdout is limited to one JSON response of at most 1 MiB.

## Response

```json
{
  "schema_version": 1,
  "status": "pass",
  "summary": "Describe the observed successful operation"
}
```

Use `pass` for observed success, `pending` for a known pending operation, `fail`
for a known failure and `unknown` when a write may have occurred but its result
cannot be confirmed. External writes with malformed or missing receipts also need
reconciliation. Inspect the destination before `reconcile-run` and never repeat a
write just to obtain evidence. Only the latest attempt in the same stage epoch
can complete that stage. Both automatic and explicit selection require a successful
command exit and `pass`.

Additional required result fields appear below.

| Adapter | Successful result |
| --- | --- |
| interfaces | Summary of generated contracts and dependency updates; artifacts in stage report |
| push | Summary of actual push; recommended remote and head fields |
| pr | Nonempty `external_id` and `url` |
| monitor | `state: open | merged | closed`; only `merged` allows stage completion |
| deploy | Nonempty `deployment_id` and observed `deployment` matching the approved target, environment and version after actual completion and health verification |

The core checks the response contract, not the external service itself. A custom adapter must
implement honest observation, version pinning, timeout handling and reconciliation. Returning
`pass` after merely scheduling a deployment is incorrect.

The bundled Git adapter checks the current branch and HEAD before pushing the reviewed
commit to the same branch name. It disables automatic tag following and verifies each
push URL before setting the upstream. If verification fails, inspect every destination
before retrying because a remote may already have accepted the commit. If only the
local upstream setup fails, the adapter reports a successful push with a warning.
Check the local tracking configuration without repeating the push.

## Implement a new adapter

Use a small project-owned script. Read the request, use the project's authenticated API/CLI,
reconcile previous outcomes using the idempotency key, and return the JSON contract. A GitLab,
Azure DevOps or self-hosted service uses the same `pr`/`monitor` contract; no changes to core
state transitions are necessary. A container, CI or cloud deployment uses the `deploy` slot.

For uncertain results, inspect the remote object before retrying. Failed or timed-out processes
can already have produced an external effect. Global uniqueness cannot be guaranteed by a local
lock across separate machines; the provider adapter must supply any required server-side
idempotency. Cross-repository schema updates should wait for real generation/publishing results
and record both upstream and consumer dependency evidence.

## Scheduler boundary

The runtime records a real scheduler's provider/handle via `record-monitor`; it does not run a
persistent daemon. The monitor skill uses an available host automation or explicitly configured
CI/webhook scheduler only when monitoring has been requested. A handle is bookkeeping, not a
scheduler implementation. Aborting/closing a task requires cancelling the actual job too.
