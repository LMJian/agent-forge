"""Machine-readable CLI for skills, humans and CI."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
import uuid

from . import __version__, gates, knowledge, runner, worktrees, capabilities, guidance, hosts
from . import git as vcs
from .engine import Workflow, current, init_project, stage_order
from .model import GATES, STAGES, PROFILES, TARGETS, SELECTABLE, CAPABILITY_STAGES, DOMAINS, ASSISTANCE, REPORT_SCHEMA, HarnessError, require
from .storage import atomic_json, file_lock, inside, read_json


PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def add_workflow_flags(command):
    command.add_argument("--domain", choices=DOMAINS)
    command.add_argument("--capability", action="append", default=[], metavar="SLOT=PROVIDER")
    command.add_argument("--profile", choices=PROFILES)
    command.add_argument("--assistance", choices=ASSISTANCE)
    command.add_argument("--target", choices=TARGETS)
    command.add_argument("--isolation", choices=("auto", "checkout", "worktree"))
    command.add_argument("--integration-position", choices=("before_push", "after_push"))
    command.add_argument("--enable", action="append", choices=sorted(SELECTABLE), default=[])
    command.add_argument("--disable", action="append", choices=sorted(SELECTABLE), default=[])
    command.add_argument("--knowledge-approval", action=argparse.BooleanOptionalAction, default=None)


def selected_options(args):
    require(not (set(args.enable) & set(args.disable)), "A stage cannot be both enabled and disabled")
    result = {key: getattr(args, key) for key in
              ("profile", "target", "isolation", "integration_position", "knowledge_approval", "domain", "assistance")
              if getattr(args, key) is not None}
    if args.enable or args.disable:
        result["stages"] = {**dict.fromkeys(args.enable, True), **dict.fromkeys(args.disable, False)}
    if args.capability:
        bindings = {}
        for value in args.capability:
            slot, separator, provider = value.partition("=")
            require(separator and slot in CAPABILITY_STAGES and provider, "Use --capability SLOT=PROVIDER")
            require(slot not in bindings, "Duplicate capability binding")
            bindings[slot] = provider
        result["capabilities"] = bindings
    return result


def decision_object(value, flag):
    def unique(pairs):
        fields = dict(pairs)
        require(len(fields) == len(pairs), f"Duplicate {flag} field")
        return fields
    if value is None:
        return None
    result = json.loads(value, object_pairs_hook=unique)
    require(isinstance(result, dict), f"{flag} must be a JSON object")
    return result


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Codex development harness")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--repo", type=Path, default=Path.cwd(), help="Owning consumer Git checkout")
    p.add_argument("--task", help="Stable task ID (lowercase letters, numbers, hyphens)")
    commands = p.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Create project config without installing dependencies or hooks")
    init.add_argument("--base", help="Default integration branch/ref, e.g. main")
    doctor = commands.add_parser("doctor", help="Read-only diagnostics for the selected workflow")
    add_workflow_flags(doctor)
    commands.add_parser("stages", help="Print ordered stages and approval gates")
    start = commands.add_parser("start")
    start.add_argument("--goal", required=True)
    start.add_argument("--base")
    start.add_argument("--next", action="store_true", help="Enter the first stage and return its work packet")
    start.add_argument("--task-config", type=Path, help="Snapshot task-local checks and adapters from JSON")
    add_workflow_flags(start)
    review = commands.add_parser("start-review", help="Review existing changes without manufacturing development history")
    review.add_argument("--goal", required=True)
    review.add_argument("--base", help="Explicit review baseline; must be an ancestor")
    acceptance = review.add_mutually_exclusive_group(required=True)
    acceptance.add_argument("--acceptance", action="append")
    acceptance.add_argument("--review-plan", type=Path, help="JSON decisions and executable acceptance plan")
    review.add_argument("--task-config", type=Path, help="Snapshot task-local checks and adapters from JSON")
    review.add_argument("--target", choices=TARGETS, default="local")
    review.add_argument("--integration-position", choices=("before_push", "after_push"))
    for entry in (start, review):
        entry.add_argument("--observation", action="store_true",
                           help="Verify instrumentation preserves business behavior and I/O")
        entry.add_argument("--target-ref", help="Offline review target ref; use its merge base for the whole diff")
        entry.add_argument("--mr", help="Existing Codebase MR or GitHub PR URL. Read target, description and CI")
    commands.add_parser("review-scope", help="Inspect risks and required evidence across the full diff")
    trace = commands.add_parser("review-origin", help="Trace a production symbol against the pinned review base")
    trace.add_argument("--path", required=True)
    trace.add_argument("--symbol", required=True)
    trace.add_argument("--owner", help="Required IDL request, message or service name")
    commands.add_parser("mr-status", help="Read back checks at the current remote MR commit, without pushing")
    context = commands.add_parser("context", help="Read stage-specific references without advancing state")
    context.add_argument("--all", action="store_true", dest="all_inputs")
    context.add_argument("--module")
    seen = commands.add_parser("ack-context", help="Record that the current content ID was read; does not approve evidence")
    seen.add_argument("content_id")
    reuse = commands.add_parser("reuse-check", help="Explicitly reuse a deterministic local review check for identical inputs")
    reuse.add_argument("name")
    reuse.add_argument("--from", required=True, dest="source_id")
    verify = commands.add_parser("verify", help="Run the selected checks once; reuse only explicit deterministic evidence")
    verify.add_argument("--module")
    verify.add_argument("--fresh", action="store_true", help="Execute all commands without evidence reuse")
    preview = commands.add_parser("verify-plan", help="Read check order, prior timings and eligible reuse without running checks")
    preview.add_argument("--module")
    commands.add_parser("test-progress", help="Read remaining cases, human batches and exclusions")
    case = commands.add_parser("record-case", help="Record actual acceptance evidence or an explicit user waiver")
    case.add_argument("--result", required=True)
    group = commands.add_parser("link-repositories", help="Pin independent repository tasks without modifying them")
    group.add_argument("--manifest", required=True)
    group_status = commands.add_parser("repositories-status")
    group_status.add_argument("group")
    group_check = commands.add_parser("record-group-check")
    group_check.add_argument("group")
    group_check.add_argument("--repository", required=True)
    group_check.add_argument("--run", required=True)
    configure = commands.add_parser("configure-flow", help="Change task scope with recorded evidence invalidation")
    configure.add_argument("--reason", required=True)
    add_workflow_flags(configure)
    review_config = commands.add_parser("configure-review", help="Replace confirmed review decisions and invalidate their previous evidence")
    review_config.add_argument("--review-plan", required=True, type=Path)
    review_config.add_argument("--task-config", type=Path, help="Update the plan and its checks together")
    review_config.add_argument("--reason", required=True)
    plan = commands.add_parser("plan")
    plan.add_argument("--tasks", required=True, help="JSON mapping module IDs to concrete task lists")
    prepare_cap = commands.add_parser("use-skill", help="Select and snapshot a skill; the agent executes its method")
    prepare_cap.add_argument("slot", choices=sorted(CAPABILITY_STAGES))
    prepare_cap.add_argument("--reason", required=True)
    complete_cap = commands.add_parser("record-skill", help="Record the professional skill's actual artifacts")
    complete_cap.add_argument("slot", choices=sorted(CAPABILITY_STAGES))
    complete_cap.add_argument("--result", required=True)
    collect = commands.add_parser("collect-recon", help="Run the bundled read-only collector and preserve its stdout")
    collect.add_argument("--scope", action="append", default=[])
    collect.add_argument("--keyword", action="append", default=[])
    status = commands.add_parser("status", help="Inspect a task without advancing it")
    previews = status.add_mutually_exclusive_group()
    previews.add_argument("--brief", action="store_true", help="Read a named task or the unique active task on this branch without advancing")
    previews.add_argument("--packet", action="store_true", help="Preview the full current work packet without writing")
    commands.add_parser("next", help="Advance the task and return a packet (writes state)")
    commands.add_parser("merge-wave")
    gate = commands.add_parser("gate", help="Verify review readiness or check the full push prerequisites")
    gate.add_argument("--for-push", action="store_true")
    submit = commands.add_parser("submit", help="Validate the current stage result and build its evidence envelope")
    submit.add_argument("--result", required=True)
    submit.add_argument("--next", action="store_true", help="Return the next work packet after a successful submission")
    submit.add_argument("--prepare", action="store_true",
                        help="Return the next packet and prepare an eligible single local checkout")
    batch = commands.add_parser("submit-batch", help="Autonomous ordered submission with identical validation")
    batch.add_argument("--results", required=True)
    handoff = commands.add_parser("handoff", help="Write a host-neutral task context packet")
    handoff.add_argument("--output", required=True)
    host = commands.add_parser("host", help="Show selected native or builtin execution providers")
    checkpoint = commands.add_parser("checkpoint", help="Verify completion of the next implementation task")
    checkpoint.add_argument("--module", required=True)
    checkpoint.add_argument("--step", required=True)
    checkpoint.add_argument("--summary", required=True)
    checkpoint.add_argument("--check", action="append", required=True)
    checkpoint.add_argument("--artifact", action="append", required=True)
    attach = commands.add_parser("attach-worktree", help="Validate and attach a requested host worktree")
    attach.add_argument("module")
    attach.add_argument("--path", required=True)
    branch = commands.add_parser("authorize-branch", help="Record actual user consent; does not create or switch a branch")
    choice = branch.add_mutually_exclusive_group(required=True)
    choice.add_argument("--module", help="Planned module worktree, scoped to its current implementation epoch")
    choice.add_argument("--branch", help="Exact branch name, approved before an external checkout/switch")
    branch.add_argument("--actor", choices=["user"], required=True)
    branch.add_argument("--note", required=True, help="Quote the actual user decision")
    approve = commands.add_parser("approve")
    approve.add_argument("stage", choices=sorted(GATES))
    approve.add_argument("--actor", required=True)
    approve.add_argument("--note", required=True)
    approve.add_argument("--decision", metavar="JSON", help="For release, the verified decision from decision_template")
    for name in ("skip", "fail", "reopen"):
        cmd = commands.add_parser(name)
        cmd.add_argument("stage", choices=STAGES)
        cmd.add_argument("--reason", required=True)
    for name in ("abort", "sync-config", "bind-branch"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--reason", required=True)
        if name == "sync-config":
            cmd.add_argument("--task-config", type=Path, help="Replace this task's configuration snapshot")
    for name in ("run-check", "run-adapter"):
        cmd = commands.add_parser(name)
        cmd.add_argument("name")
        cmd.add_argument("--authorization")
        if name == "run-check":
            cmd.add_argument("--module")
        else:
            cmd.add_argument("--decision", metavar="JSON", help="For deploy, the verified execution decision")
            cmd.add_argument("--deployment-scope", metavar="JSON",
                             help="Optional cross-check against the deployment in --decision")
    abandon = commands.add_parser("reconcile-run")
    abandon.add_argument("run_id")
    abandon.add_argument("--reason", required=True)
    prepare = commands.add_parser("prepare-module")
    prepare.add_argument("module")
    done = commands.add_parser("submit-module")
    done.add_argument("module")
    done.add_argument("--result", required=True)
    done.add_argument("--verify-and-finish", action="store_true",
                      help="Verify one local module, file its implementation report and stop at review")
    export = commands.add_parser("export")
    export.add_argument("--output", required=True)
    commands.add_parser("install-git-hook")
    push_check = commands.add_parser("check-push")
    push_check.add_argument("--remote-url", help="Git hook destination, passed as its second argument")
    drift = commands.add_parser("design-check", help="Scan actual contract drift against the pinned task baseline")
    drift.add_argument("--proposal", help="JSON files map with proposed full contents/null deletions; does not edit product files")
    drift.add_argument("--output", help="New immutable JSON artifact under this task's artifacts directory")
    search = commands.add_parser("knowledge-search")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=10)
    record = commands.add_parser("record-monitor")
    record.add_argument("--provider", required=True)
    record.add_argument("--handle", required=True)
    record.add_argument("--replace-handle", help="Previous handle after checking the actual host schedule")
    return p


def follow_up(workflow, message, **options):
    try:
        return guidance.advance(workflow, **options)
    except (HarnessError, OSError, ValueError, KeyError, TypeError) as error:
        raise HarnessError(f"{message}. Inspect status before retrying next. Do not resubmit: {error}") from error


def verify_and_finish(workflow, module, source):
    """One implementation report for one checkout. Keep review and acceptance separate."""
    from .engine import validate_findings
    from .model import nonempty, strings
    from .storage import snapshots, verify_snapshots
    from .verification import verify

    with file_lock(workflow.lock_path):
        state = workflow.load()
        require(guidance.local_module(state), "Requires an autonomous local Codex task with one checkout module")
        require(module in worktrees.executing(workflow, state) and state["modules"][module]["status"] == "running",
                "Prepare the current module before verifying it")
        raw = read_json(inside(workflow.root, source))
        require(not {"schema_version", "module", "stage", "checks", "_contract_approval"} & set(raw),
                "Supply a module body without envelope fields or receipts")
        require(raw.get("status") == "pass" and isinstance(raw.get("details", {}), dict),
                "Provide a passing implementation report with valid details")
        nonempty(raw.get("summary"), "module.summary")
        validate_findings(raw)
        worktrees.validate_coverage(workflow, state, module, raw)
        evidence = snapshots(workflow.root, strings(raw.get("artifacts"), "module.artifacts"))
        epoch = state["stages"]["implement"]["epoch"]
        code = vcs.fingerprint(workflow.root)
    batch = verify(workflow, module)
    if batch["status"] != "passed":
        return batch
    with file_lock(workflow.lock_path):
        latest = workflow.load()
        require(latest["stages"]["implement"]["epoch"] == epoch and guidance.local_module(latest)
                and latest["execution_hash"] == state["execution_hash"] and code == vcs.fingerprint(workflow.root),
                "Implementation changed while checking. Inspect next before resubmitting")
        verify_snapshots(workflow.root, evidence)
        require(read_json(inside(workflow.root, source)) == raw, "Module body changed while checking")
        report = workflow.directory / "artifacts" / f"module-{module}-{uuid.uuid4().hex[:12]}.json"
        atomic_json(report, {**raw, "module": module, "stage": "implement", "schema_version": REPORT_SCHEMA,
                             "checks": [r["id"] for r in batch["checks"]]})
    worktrees.complete(workflow, module, str(report))
    try:
        workflow.complete("implement", str(report))
    except (HarnessError, OSError, ValueError, KeyError, TypeError) as error:
        raise HarnessError(f"Module recorded. Inspect next before finishing implement. Do not resubmit the module: {error}") from error
    packet = follow_up(workflow, "Implementation recorded")
    packet["module_verification"] = batch
    return packet


def execute(args: argparse.Namespace) -> dict:
    if args.command == "stages":
        return {"stage_catalog": list(STAGES), "profiles": list(PROFILES), "targets": list(TARGETS),
                "conditional_approval_gates": sorted(GATES), "instruction": "status shows this task's selected route"}
    root = vcs.repo_root(args.repo)
    if args.command == "init":
        return init_project(root, args.base)
    if args.command == "doctor":
        from .model import validate_config, resolve_workflow, ADAPTER_STAGES
        config_path = inside(root, ".harness/project.json")
        config = validate_config(read_json(config_path)) if config_path.exists() else None
        workflow = resolve_workflow(config, selected_options(args)) if config else None
        missing = []
        capability_choices = []
        missing_config = [] if config and config["stage_checks"].get("review") else ["stage_checks.review"]
        if config:
            execution = hosts.resolve(config["host"], workflow["assistance"])
            if execution["command"] == "native":
                bridge = config["host"]["command"]["bridge"]["argv"][0]
                bridge = bridge.replace("{plugin_root}", str(PLUGIN_ROOT)).replace("{repo}", str(root))
                if not ((root / bridge).is_file() if ("/" in bridge or "\\" in bridge) else shutil.which(bridge)):
                    missing.append(f"host.command.bridge: {bridge}")
            probe = Workflow(root, "capability-doctor")
            for slot, stage in CAPABILITY_STAGES.items():
                if not workflow["enabled"][stage]:
                    continue
                try:
                    capability_choices.append({"slot": slot, **capabilities.selection(probe, {"workflow": workflow}, slot)})
                except HarnessError as error:
                    missing_config.append(f"capabilities.{slot}: {error}")
            if workflow["enabled"]["integration"] and not config["stage_checks"].get("integration"):
                missing_config.append("stage_checks.integration")
            missing_config.extend(f"adapters.{stage}" for stage in sorted(ADAPTER_STAGES)
                                  if workflow["enabled"][stage] and stage not in config["adapters"])
            required_checks = set(config["stage_checks"].get("review", []))
            if workflow["enabled"]["integration"]:
                required_checks.update(config["stage_checks"].get("integration", []))
            for category in ("checks", "adapters"):
                for name, spec in config[category].items():
                    if execution["command"] == "native":
                        continue  # Native environment executables are verified by actual execution.
                    if (category == "adapters" and not workflow["enabled"][name]) or (category == "checks" and name not in required_checks):
                        continue
                    command = spec["argv"][0].replace("{plugin_root}", str(PLUGIN_ROOT)).replace("{repo}", str(root))
                    exists = (root / command).is_file() if ("/" in command or "\\" in command) else shutil.which(command)
                    if not exists:
                        missing.append(f"{category}.{name}: {command}")
        return {"python": sys.version.split()[0], "git": vcs.git(root, "--version"),
                "repository": str(root), "branch": vcs.branch(root), "configured": bool(config),
                "workflow": workflow,
                "execution": hosts.resolve(config["host"], workflow["assistance"]) if config else None,
                "capability_choices": capability_choices,
                "checks_configured": config["stage_checks"] if config else {},
                "missing_executables": missing, "missing_configuration": missing_config,
                "status": "pass" if config and not missing and not missing_config else "needs_configuration"}
    if args.command == "install-git-hook":
        return gates.install(root, PLUGIN_ROOT)
    if args.command == "check-push":
        return gates.check_push(root, sys.stdin.read(), remote_url=args.remote_url)
    if args.command == "knowledge-search":
        return knowledge.search(root, args.query, args.limit)
    if args.command in {"link-repositories", "repositories-status", "record-group-check"}:
        from . import groups
        if args.command == "link-repositories":
            return groups.link(root, args.manifest)
        if args.command == "repositories-status":
            return groups.status(root, args.group)
        return groups.record(root, args.group, args.repository, args.run)
    if args.command == "status" and args.brief and args.task is None:
        from .ownership import find_task
        name = find_task(root)
        require(name, "No unique active task verified for this checkout. Specify --task <id>.")
        return guidance.inspect(Workflow(root, name), brief=True, require_active=True)
    require(args.task, "--task is required for workflow commands")
    w = Workflow(root, args.task)
    cmd = args.command
    if cmd == "start":
        result = w.start(args.goal, args.base, options=selected_options(args), mr=args.mr,
                         target_ref=args.target_ref, observation=args.observation,
                         task_config=read_json(inside(root, args.task_config)) if args.task_config else None)
        return follow_up(w, "Task created") if args.next else result
    if cmd == "start-review":
        require(args.base or args.mr or args.target_ref, "Specify --base, --target-ref, or --mr")
        options = {"entry": "review", "profile": "light", "target": args.target,
                   "stages": {name: False for name in ("design", "design_audit", "test_design", "design_approval", "interfaces")}}
        if args.integration_position:
            options["integration_position"] = args.integration_position
        return w.start(args.goal, args.base, options=options,
                       acceptance=args.acceptance, mr=args.mr, target_ref=args.target_ref, observation=args.observation,
                       task_config=read_json(inside(root, args.task_config)) if args.task_config else None,
                       review_plan=read_json(inside(root, args.review_plan)) if args.review_plan else None)
    if cmd in ("review-scope", "mr-status", "review-origin"):
        from . import mr_checks, review_scope
        state = w.load(active=False)
        if cmd == "review-origin":
            return review_scope.origin(root, state["base_sha"], args.path, args.symbol, args.owner)
        if cmd == "mr-status":
            require(state.get("mr"), "No MR linked; start with --mr URL")
            return mr_checks.readback(root, state)
        return review_scope.inventory(root, state)
    if cmd == "context":
        from .context import references
        return {"inputs": references(w, w.load(), all_inputs=args.all_inputs, module=args.module)}
    if cmd == "ack-context":
        from .context import acknowledge
        return acknowledge(w, args.content_id)
    if cmd == "reuse-check":
        from .reuse import reuse
        return reuse(w, args.name, args.source_id)
    if cmd == "verify":
        from .verification import verify
        return verify(w, args.module, args.fresh)
    if cmd == "test-progress":
        from .quality import progress
        return progress(w, w.load(active=False, config_check=False))
    if cmd == "record-case":
        from .quality import record
        return record(w, args.result)
    if cmd == "configure-flow":
        return w.configure_flow(selected_options(args), args.reason)
    if cmd == "configure-review":
        return w.sync_config(args.reason, review_plan=read_json(inside(root, args.review_plan)),
                             task_config=read_json(inside(root, args.task_config)) if args.task_config else None)
    if cmd == "status":
        return guidance.inspect(w, full_packet=args.packet, brief=args.brief)
    if cmd == "design-check":
        from .design_guard import check
        return check(w, args.output, args.proposal)
    if cmd == "next":
        return guidance.advance(w)
    if cmd == "submit":
        result = guidance.submit(w, args.result)
        if args.next or args.prepare:
            return follow_up(w, "Submission recorded", prepare=args.prepare)
        return result
    if cmd == "submit-batch":
        return guidance.submit_batch(w, args.results)
    if cmd == "handoff":
        return guidance.handoff(w, args.output)
    if cmd == "host":
        state = w.load()
        return hosts.resolve(state["config"]["host"], state["workflow"]["assistance"])
    if cmd == "checkpoint":
        return worktrees.checkpoint(w, args.module, args.step, args.summary, args.check, args.artifact)
    if cmd == "attach-worktree":
        return worktrees.attach(w, args.module, args.path)
    if cmd == "authorize-branch":
        from .branches import authorize
        return authorize(w, actor=args.actor, note=args.note, module=args.module, branch=args.branch)
    if cmd == "verify-plan":
        from .verification import plan
        return plan(w, module=args.module)
    if cmd == "approve":
        return w.approve(args.stage, args.actor, args.note, decision=decision_object(args.decision, "--decision"))
    if cmd in {"skip", "fail", "reopen"}:
        return getattr(w, cmd)(args.stage, args.reason)
    if cmd == "sync-config":
        return w.sync_config(args.reason, task_config=read_json(inside(root, args.task_config)) if args.task_config else None)
    if cmd in {"abort", "bind-branch"}:
        return getattr(w, cmd.replace("-", "_"))(args.reason)
    if cmd == "plan":
        return w.plan(args.tasks)
    if cmd == "use-skill":
        return capabilities.prepare(w, args.slot, args.reason)
    if cmd == "record-skill":
        with file_lock(w.lock_path):
            state = w.load()
            use = capabilities.active_use(w, state, args.slot)
            raw = read_json(inside(w.root, args.result))
            require(not {"schema_version", "capability_id", "slot"} & set(raw), "Provide a skill result body without envelope fields")
            target = w.directory / "artifacts" / f"skill-{use['id']}-{uuid.uuid4().hex[:12]}.json"
            atomic_json(target, {**raw, "schema_version": REPORT_SCHEMA, "capability_id": use["id"], "slot": args.slot})
        return capabilities.complete(w, args.slot, str(target))
    if cmd == "collect-recon":
        return runner.run(w, "capability", "recon", scopes=args.scope, keywords=args.keyword)
    if cmd in {"run-check", "run-adapter"}:
        scope = decision_object(getattr(args, "deployment_scope", None), "--deployment-scope")
        decision = decision_object(getattr(args, "decision", None), "--decision")
        return runner.run(w, "check" if cmd == "run-check" else "adapter", args.name,
                          authorization=args.authorization, module=getattr(args, "module", None),
                          deployment_scope=scope, decision=decision)
    if cmd == "reconcile-run":
        return runner.reconcile(w, args.run_id, args.reason)
    if cmd == "prepare-module":
        return worktrees.prepare(w, args.module)
    if cmd == "submit-module":
        if args.verify_and_finish:
            return verify_and_finish(w, args.module, args.result)
        with file_lock(w.lock_path):
            state = w.load()
            raw = read_json(inside(w.root, args.result))
            require(not {"schema_version", "module"} & set(raw), "Provide a module result body without envelope fields")
            require(args.module in state["modules"], "Unknown module")
            target = w.directory / "artifacts" / f"module-{args.module}-{uuid.uuid4().hex[:12]}.json"
            atomic_json(target, {**raw, "schema_version": REPORT_SCHEMA, "module": args.module})
        return worktrees.complete(w, args.module, str(target))
    if cmd == "merge-wave":
        return worktrees.merge_wave(w)
    if cmd == "gate":
        return gates.gate(w, for_push=args.for_push)
    if cmd == "record-monitor":
        with file_lock(w.lock_path):
            state = w.load()
            require(current(state) == "monitor", "A monitor handle can only be attached at monitor")
            require(args.provider.strip() and args.handle.strip(), "A provider and scheduler handle are required")
            previous = state.get("monitor")
            selected = {"provider": args.provider, "handle": args.handle}
            if previous == selected:
                return w.summary(state)
            require(args.replace_handle == (previous or {}).get("handle"),
                    "Inspect the existing host schedule before using --replace-handle with its current handle")
            state["monitor"] = selected
            w.save(state, "monitor_attached", previous=previous, **selected)
            return w.summary(state)
    if cmd == "export":
        with file_lock(w.lock_path):
            state = w.load(active=False, config_check=False)
            code = vcs.fingerprint(w.root)
            summary = w.summary(state, code=code)
            lines = [f"# Harness task: {w.task}", "", state["goal"], "",
                     f"Branch: `{state['branch']}` · Status: `{summary['status']}`", "",
                     f"Workflow: {state['workflow']['profile']} · Target: {state['workflow']['target']}", "",
                     "| Stage | Status | Evidence |", "| --- | --- | --- |"]
            for stage in stage_order(state):
                item = state["stages"][stage]
                evidence = item.get("report", item.get("reason", "")).replace("|", "\\|").replace("\n", " ")
                lines.append(f"| {stage} | {item['status']} | {evidence} |")
            diagnostics = guidance.packet(w, state, summary, with_context=False, code=code)["diagnostics"]
            lines.extend(["", "## Recovery", ""])
            if diagnostics["next_command"]:
                import shlex
                lines.extend(["```sh", shlex.join(diagnostics["next_command"]), "```", ""])
            for problem in diagnostics["blockers"]:
                lines.append(f"- {problem['stage']}: {' '.join(problem['reason'].split())[:500]}")
            for run in diagnostics["recent_failures"]:
                lines.append(f"- {run['stage']} / {run['name']}: {' '.join(run['error'].split())}")
            review = next((item for item in diagnostics["evidence"] if item["stage"] == "review" and item["status"] == "current"), None)
            if review:
                from .review_findings import coverage_lines
                report = read_json(inside(w.root, review["report"]))
                coverage = coverage_lines(report)
                if coverage:
                    lines.extend(["", "## Static analysis coverage", "", *coverage])
                findings = report.get("findings", [])
                lines.extend(["", f"## Review findings ({len(findings)})", ""])
                for finding in findings[:20]:
                    disposition = " [resolved]" if finding.get("resolved") is True else ""
                    location = ""
                    if isinstance(finding.get("path"), str):
                        line = f":{finding['line']}" if type(finding.get("line")) is int else ""
                        location = f" `{finding['path']}{line}`"
                    sources = ", ".join(s for s in finding["sources"] if isinstance(s, str)) if isinstance(finding.get("sources"), list) else ""
                    lines.append(f"- {finding['severity']}{disposition}{location}: {' '.join(finding['message'].split())[:500]}"
                                 + (f" ({sources})" if sources else ""))
                if len(findings) > 20:
                    lines.append(f"- {len(findings) - 20} more findings in {review['report']}")
            if state.get("capability_uses"):
                lines.extend(["", "## Capability provenance", ""])
                for use in state["capability_uses"]:
                    lines.append(f"- {use['slot']}: {use['provider']} · {use['source_digest']} · {use['status']} · epoch {use['epoch']}")
            lines.extend(["", "## Events", "", "```json", json.dumps(state["events"], indent=2, ensure_ascii=False), "```", ""])
            path = inside(w.root, args.output)
            require(not path.exists(), "Export destination exists; choose a new output path")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(lines), encoding="utf-8")
            return {"output": str(path)}
    raise HarnessError(f"Unknown command {cmd}")


def skill_for(stage: str | None) -> str:
    return {"design_audit": "design-audit", "test_design": "test-design", "design_approval": "flow",
            "implement": "implement", "integration": "integration-test", "push": "delivery",
            "pr": "delivery", "monitor": "monitor", "deploy": "release"}.get(stage, stage or "flow")


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        result = execute(args)
        # Keep interactive output legible. Agents and adapters consume the same fields as compact JSON.
        formatting = {"indent": 2} if sys.stdout.isatty() else {"separators": (",", ":")}
        print(json.dumps(result, ensure_ascii=False, **formatting))
        if args.command == "mr-status" and result["status"] != "passed":
            return 1
        if args.command == "design-check" and result.get("status") == "blocked":
            return 2
        if args.command == "verify" and result.get("missing_cases"):
            return 1
        return 1 if result.get("status") in {"failed", "unresolved", "needs_configuration"} else 0
    except (HarnessError, OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"status": "blocked", "error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
