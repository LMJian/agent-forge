"""Execute configured commands and record real, code-bound receipts."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import time
import uuid

from . import git as vcs
from . import executors
from .hosts import module_path, resolve
from .consent import check_expiry, decision_template, decision_time, release_decision
from .engine import Workflow, current
from .model import HarnessError, digest, nonempty, now, require
from .storage import atomic_json, file_lock, inside, snapshots, verify_snapshots


MAX_RESPONSE_BYTES = 1024 * 1024
PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def command_arguments(workflow, arguments):
    replacements = {"{plugin_root}": str(PLUGIN_ROOT), "{repo}": str(workflow.root),
                    "{artifact_dir}": str(workflow.directory / "artifacts"), "{task}": workflow.task}
    return [re.sub(r"\{(?:plugin_root|repo|artifact_dir|task)\}", lambda m: replacements[m[0]], arg)
            for arg in arguments]


def check_script(workflow, spec, cwd, label):
    argv = command_arguments(workflow, spec["argv"])
    if len(argv) > 1 and re.fullmatch(r"python(?:3(?:\.\d+)?)?|bash|sh|node", Path(argv[0]).name):
        script = argv[1]
        if not script.startswith("-"):
            require((cwd / script).is_file(), f"{label} script does not exist: {script}; update the task configuration")


def check_mr_push(workflow, state, spec):
    from .mr_checks import identity
    argv = command_arguments(workflow, spec["argv"])
    require(len(argv) == 4 and re.fullmatch(r"python(?:3(?:\.\d+)?)?", Path(argv[0]).name)
            and (workflow.root / argv[1]).resolve() == PLUGIN_ROOT / "adapters/git_push.py"
            and argv[2:] == ["--remote", "origin"] and spec["effect"] == "external",
            "MR push needs the bundled Git adapter with --remote origin; check the task configuration")
    urls = vcs.git(workflow.root, "remote", "get-url", "--push", "--all", "origin").splitlines()
    for url in urls:
        identity(workflow.root, state["mr"]["url"], origin=url)


def preflight(workflow, state):
    config = state["config"]
    route = state["workflow"]
    if route["entry"] == "review":
        for stage in ("review", "integration"):
            if route["enabled"][stage]:
                for name in config["stage_checks"].get(stage, []):
                    check_script(workflow, config["checks"][name], workflow.root, f"Check {name}")
    spec = config["adapters"].get("push")
    if route["enabled"]["push"] and route["entry"] == "review" and state.get("mr"):
        require(state["review_context"].get("plan"), "MR delivery needs explicit acceptance evidence; set a review plan first")
        require(spec, "MR delivery needs the bundled Git push adapter; configure it for this task")
    if route["enabled"]["push"] and spec:
        if state.get("mr"):
            check_mr_push(workflow, state, spec)
        check_script(workflow, spec, workflow.root, "Push adapter")


def validate_response(response: object, stage: str) -> dict:
    require(isinstance(response, dict) and response.get("schema_version") == 1,
            "Adapter stdout must be one JSON object with schema_version=1")
    require(response.get("status") in ("pass", "pending", "fail", "unknown"), "Invalid adapter status")
    nonempty(response.get("summary"), "adapter.summary")
    if response["status"] == "pass":
        if stage == "pr":
            nonempty(response.get("url"), "adapter.url")
            nonempty(response.get("external_id"), "adapter.external_id")
        if stage == "monitor":
            require(response.get("state") in ("open", "merged", "closed"), "Invalid PR state")
        if stage == "deploy":
            nonempty(response.get("deployment_id"), "adapter.deployment_id")
    return response


def run(workflow: Workflow, kind: str, name: str, *, authorization: str | None = None,
        module: str | None = None, scopes: list[str] | None = None, keywords: list[str] | None = None,
        deployment_scope: dict | None = None, decision: dict | None = None) -> dict:
    require(kind in {"check", "adapter", "capability"}, "Unknown command kind")
    require((deployment_scope is None and decision is None) or (kind == "adapter" and name == "deploy"),
            "--deployment-scope and --decision apply only to the deploy adapter")
    with file_lock(workflow.lock_path):
        state = workflow.load()
        workflow.consistent(state, recover_checks=kind == "check" and module is None)
        require(not any(r["status"] == "unresolved" for r in state["runs"]),
                "An execution outcome is unresolved; reconcile it before starting another command")
        stage = current(state)
        require(stage and state["stages"][stage]["status"] == "running", "Enter a stage before running commands")
        capability_use = None
        if kind == "capability":
            require(name == "recon" and module is None, "Only the recon collector is a capability tool")
            from .capabilities import collector_spec
            spec, capability_use = collector_spec(workflow, state, scopes or [], keywords or [])
        else:
            config_key = "checks" if kind == "check" else "adapters"
            require(name in state["config"][config_key], f"No configured {kind}: {name}")
            spec = state["config"][config_key][name]
        if kind == "adapter":
            require(name == stage and module is None, "Adapters run only in their matching stage")
            if stage == "push":
                from .gates import gate
                gate(workflow, for_push=True)
                if state.get("mr"):
                    require(state["branch"] == state["mr"]["source"],
                            "The push adapter must be on the reviewed MR source branch")
                    check_mr_push(workflow, state, spec)
            elif spec["effect"] == "external":
                from .design_guard import enforce
                enforce(workflow, state)
            if spec["effect"] == "external":
                nonempty(authorization, "authorization (quote the user's existing authorization)")
        elif kind == "check":
            probe = stage == "intake" and state["workflow"]["profile"] == "codex"
            require(probe or stage in {"implement", "review", "integration"}, "Checks cannot run in this stage")
            if stage != "implement" and not probe:
                require(module is None and name in state["config"]["stage_checks"].get(stage, []),
                        "Check is not assigned to this stage")
        cwd = workflow.root
        if module is not None:
            require(stage == "implement" and module in state["modules"], "Unknown implementation module")
            item = state["modules"][module]
            require(item["status"] == "running" and item.get("worktree"), "Prepare the module first")
            cwd = module_path(workflow, item)
            require(vcs.branch(cwd) == item["branch"], "Module worktree branch changed")
        elif stage == "implement":
            raise HarnessError("Implementation checks need --module to bind them to the prepared checkout/worktree")
        check_script(workflow, spec, cwd, f"{kind} {name}")
        running = [r for r in state["runs"] if r["status"] in {"running", "unresolved"} and
                   (r.get("module") == module or kind == "adapter")]
        require(not running, "A command is already in flight; inspect/recover it instead of duplicating effects")
        if module is not None:
            require(sum(r["status"] == "running" and r.get("module") is not None
                        for r in state["runs"]) < state["config"]["parallel_max"],
                    "Module command concurrency limit reached; wait for a running check")
        epoch = state["stages"][stage]["epoch"]
        failures = [r for r in state["runs"] if r["name"] == name and r["kind"] == kind and
                    r.get("module") == module and r["epoch"] == epoch and r["status"] == "failed"]
        require(len(failures) < state["config"]["max_attempts"],
                "Command retry budget exhausted; inspect evidence and explicitly reopen the stage")
        execution = resolve(state["config"]["host"], state["workflow"]["assistance"])
        run_id = uuid.uuid4().hex
        code = vcs.fingerprint(cwd)
        scope = None
        if kind == "check" and "scope" in spec:
            from .check_scope import select
            scope = select(cwd, state["base_sha"], spec["scope"])
        from .reuse import check_environment, inputs as reuse_inputs
        reusable = (reuse_inputs(workflow, state, spec, cwd, scope=scope)
                    if kind == "check" and execution["command"] == "builtin" else None)
        run_inputs = {"task": workflow.task, "stage": stage, "epoch": epoch,
                      "name": name, "module": module, "code": code, "config": state["execution_hash"],
                      "capability": capability_use["source_digest"] if capability_use else None,
                      "argv": spec["argv"]}
        if scope is not None:
            run_inputs["scope"] = scope
        token = digest(run_inputs)
        directory = inside(workflow.root, workflow.directory / "commands" / run_id)
        started_at = decision_time() if stage == "deploy" else now()
        if stage == "deploy":
            require(not any(r["kind"] == "adapter" and r["stage"] == stage and r["epoch"] == epoch and
                            r["status"] == "passed" for r in state["runs"]),
                    "Deployment already passed; submit its receipt or inspect it before reopening deploy")
            release = workflow.approved_release(state, at=started_at)
            require(deployment_scope is None or deployment_scope == release["deployment"],
                    "--deployment-scope must match the approved target, environment and version")
            release_decision(authorization, decision=decision, execute=True, at=started_at,
                             expected=decision_template(state, stage, release["deployment"]))
        directory.mkdir(parents=True)
        budget_inputs = snapshots(cwd, spec["budget"]["inputs"]) if kind == "check" and "budget" in spec else []
        receipt = {"id": run_id, "kind": kind, "name": name, "stage": stage, "epoch": epoch,
                   "module": module, "status": "running", "fingerprint": code,
                   "provider": execution["command"], "host": execution["host"],
                   "config_hash": state["execution_hash"], "started_at": started_at, "owner_pid": os.getpid(),
                   "authorization": authorization, "idempotency_key": token,
                   "argv": spec["argv"], "cwd": str(cwd),
                   "stdout": str(directory / "stdout.log"), "stderr": str(directory / "stderr.log")}
        if capability_use:
            receipt["capability_id"] = capability_use["id"]
        if kind == "check" and state.get("review_context", {}).get("plan"):
            receipt["plan_revision"] = state["review_context"]["plan_revision"]
        if reusable:
            receipt["reuse_inputs"] = reusable
        if "budget" in spec and kind == "check":
            receipt["budget_inputs"] = budget_inputs
        state["runs"].append(receipt)
        request = {"schema_version": 1, "task": workflow.task, "goal": state["goal"],
                   "stage": stage, "repository": str(workflow.root), "branch": state["branch"],
                   "head": state["stages"]["review"]["head"] if stage == "push" else vcs.head(cwd),
                   "base_ref": state["base_ref"], "base_sha": state["base_sha"],
                   "artifact_directory": str(workflow.directory / "artifacts"),
                   "idempotency_key": token,
                   "prior_results": [r.get("response") for r in state["runs"]
                                     if r["kind"] == "adapter" and r["status"] == "passed"]}
        if stage == "push" and state.get("mr"):
            request["expected_remote_head"] = state["mr"]["head"]
        if stage == "deploy":
            request["release"] = receipt["release"] = release
            receipt["decision"] = decision
            receipt["deployment_scope"] = decision["deployment"]
        if scope is not None:
            request["check_scope"] = receipt["scope"] = scope
        atomic_json(directory / "request.json", request)
        workflow.save(state, "command_started", run_id=run_id, stage=stage)
    # Do not hold a state lock over external I/O. Parallel module checks remain independent.
    environment = check_environment(os.environ) if reusable else os.environ.copy()
    environment.update(HARNESS_REQUEST=str(directory / "request.json"),
                       HARNESS_TASK=workflow.task, HARNESS_STAGE=stage,
                       HARNESS_IDEMPOTENCY_KEY=token)
    if stage == "push" and execution["command"] == "builtin":
        from .gates import PUSH_VARS
        environment["HARNESS_PUSH_ENV"] = json.dumps({k: environment[k] for k in PUSH_VARS if k in environment})
    if kind == "check" and "budget" in spec:
        environment["HARNESS_METRICS_FILE"] = str(directory / "metrics.json")
    if kind == "check" and spec.get("findings"):
        environment["HARNESS_FINDINGS_FILE"] = str(directory / "findings.json")
    result = {"exit_code": None, "timed_out": False, "response": None, "error": None, "outcome": "unknown"}
    began = time.monotonic()
    def on_spawn(pid):
        with file_lock(workflow.lock_path):
            latest = workflow.load()
            next(r for r in latest["runs"] if r["id"] == run_id)["child_pid"] = pid
            workflow.save(latest, "command_spawned", run_id=run_id)

    try:
        if stage == "deploy":
            # Writing the request and the durable receipt may have crossed a deadline.
            result["outcome"] = "denied"
            result["dispatch_checked_at"] = decision_time()
            check_expiry(state["stages"]["release"]["approval"]["decision"], result["dispatch_checked_at"])
            check_expiry(decision, result["dispatch_checked_at"])
            result["outcome"] = "unknown"
        result.update(executors.execute(provider=execution["command"], host=state["config"]["host"],
                      run_id=run_id, argv=command_arguments(workflow, spec["argv"]), cwd=cwd, environment=environment,
                      timeout=spec.get("timeout_seconds", state["config"]["check_timeout_seconds"]),
                      directory=directory, on_spawn=on_spawn,
                      expand=lambda arguments: command_arguments(workflow, arguments)))
        if result["timed_out"]:
            # The bridge may have finished while the command it launched timed out.
            result["outcome"] = "unknown"
            result["error"] = "Command timed out; inspect external effects before retrying"
        if result["exit_code"] != 0 and not result["error"]:
            result["error"] = f"Command exited with code {result['exit_code']}"
        if kind == "check" and "budget" in spec and result["exit_code"] == 0 and not result["error"]:
            from .engineering import evaluate
            result["budget"] = evaluate(spec["budget"], directory / "metrics.json")
            if result["budget"]["status"] != "passed":
                failed = [m["metric"] for m in result["budget"]["metrics"] if m["status"] == "failed"]
                result["error"] = "Engineering budget exceeded: " + ", ".join(failed)
        if kind == "check" and spec.get("findings"):
            from .review_findings import read_check_report
            try:
                analysis = read_check_report(directory / "findings.json")
            except (HarnessError, OSError) as error:
                analysis = {"coverage": {"status": "unavailable", "reason": str(error)[:240]}, "findings": []}
            result["analysis"] = analysis
            if analysis["coverage"]["status"] != "complete":
                result["error"] = result["error"] or analysis["coverage"]["reason"]
            elif any(f["severity"] == "blocker" for f in analysis["findings"]):
                result["error"] = result["error"] or "Static findings contain unresolved blockers"
        if kind == "adapter" and not result["timed_out"] and (not result["error"] or spec["effect"] == "external"):
            # Process completion alone cannot establish the outcome of an external write.
            if spec["effect"] == "external":
                result["outcome"] = "unknown"
            require((directory / "stdout.log").stat().st_size <= MAX_RESPONSE_BYTES,
                    "Adapter response exceeds 1 MiB; put diagnostics on stderr")
            response = validate_response(json.loads((directory / "stdout.log").read_text()), stage)
            result["response"] = response
            if response["status"] in ("unknown", "fail"):
                result["error"] = response["summary"]
                result["outcome"] = "unknown" if response["status"] == "unknown" else "completed"
            elif not result["error"]:
                if stage == "deploy" and response["status"] == "pass":
                    require(response.get("deployment") == request["release"]["deployment"],
                            "Deployment result does not match the approved target, environment and version")
                result["outcome"] = "completed"
        if kind == "capability" and not result["error"]:
            require((directory / "stdout.log").stat().st_size <= MAX_RESPONSE_BYTES, "Collector output exceeds 1 MiB; narrow its scope")
            result["response"] = json.loads((directory / "stdout.log").read_text())
            require(isinstance(result["response"], dict) and result["response"].get("schema_version") == "brownfield-recon-evidence-v1",
                    "Collector did not return the expected evidence schema")
    except (OSError, ValueError, RecursionError, HarnessError) as error:
        result["error"] = str(error)
    except KeyboardInterrupt:
        result["error"] = "Interrupted; inspect command logs and external state before retrying"
    if kind == "check" and spec.get("findings") and "analysis" not in result:
        reason = result["error"] or "Analyzer did not complete"
        result["analysis"] = {"coverage": {"status": "unavailable", "reason": reason[:240]}, "findings": []}
    with file_lock(workflow.lock_path):
        latest = workflow.load(active=False, config_check=False)
        receipt = next(r for r in latest["runs"] if r["id"] == run_id)
        receipt.update(result, finished_at=decision_time() if stage == "deploy" else now(),
                       duration_seconds=round(time.monotonic() - began, 3))
        receipt["status"] = "failed" if result["error"] else (
            "pending" if kind == "adapter" and result["response"]["status"] == "pending" else "passed")
        # A check cannot validate bytes that it mutated. An interface adapter may deliberately
        # generate/commit code; bind its successful receipt to the resulting checkout instead.
        after = vcs.fingerprint(cwd)
        if after != code and not (kind == "adapter" and stage == "interfaces"):
            receipt.update(status="failed", error="Code changed during command execution; commit and rerun")
        receipt["fingerprint"] = after
        if scope is not None and not reusable and select(cwd, latest["base_sha"], spec["scope"]) != scope:
            receipt.update(status="failed", error="Check scope changed during execution")
        if reusable:
            try:
                require(reusable == reuse_inputs(workflow, latest, spec, cwd),
                        "Reusable check context changed during execution")
            except (OSError, HarnessError) as error:
                receipt.update(status="failed", error=str(error))
        if budget_inputs:
            try:
                verify_snapshots(cwd, budget_inputs)
            except HarnessError as error:
                receipt.update(status="failed", error=str(error))
        if latest["config_hash"] != digest(workflow.task_configuration(latest.get("task_config"))):
            receipt.update(status="failed", error="Configuration changed during command execution")
        if result["outcome"] == "unknown" and (kind == "adapter" or execution["command"] == "native"):
            receipt["status"] = "unresolved"
        receipt["evidence"] = snapshots(workflow.root, [str(p) for p in directory.iterdir()
                                                         if not p.is_symlink() and p.is_file() and p.stat().st_size])
        workflow.save(latest, "command_finished", run_id=run_id, status=receipt["status"])
        return receipt


def live_process(receipt: dict) -> int | None:
    if receipt["status"] != "running":
        return None
    for pid in (receipt.get("owner_pid"), receipt.get("child_pid")):
        if not pid:
            continue
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            continue
        except PermissionError:
            pass
        return pid
    return None


def needs_reconciliation(receipt: dict) -> bool:
    # A signal-zero process probe is non-signaling on POSIX.
    return receipt["status"] == "unresolved" or (os.name == "posix" and live_process(receipt) is None)


def reconcile(workflow: Workflow, run_id: str, reason: str) -> dict:
    nonempty(reason, "reason (include external reconciliation when applicable)")
    with file_lock(workflow.lock_path):
        state = workflow.load(config_check=False)
        receipt = next((r for r in state["runs"] if r["id"] == run_id), None)
        require(receipt and receipt["status"] in {"running", "unresolved"}, "No interrupted or unresolved command")
        pid = live_process(receipt)
        require(pid is None, f"Process {pid} is still alive or cannot be inspected; do not abandon live commands")
        receipt.update(status="failed", error=reason, finished_at=now())
        workflow.save(state, "command_reconciled", run_id=run_id, reason=reason)
        return receipt
