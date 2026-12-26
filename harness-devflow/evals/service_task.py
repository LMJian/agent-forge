"""Prepare and grade an offline Online Boutique two-service implementation trial."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

if __package__:
    from .long_task import CHECK as TESTS, require, run
else:
    from long_task import CHECK as TESTS, require, run

ROOT = Path(__file__).resolve().parents[1]
ASSETS = Path(__file__).with_name("service_task_assets")
COMMIT = "097f332bca595d1fa12c1550cf993467bbf5dab3"
DIGEST = "bf6ba2339b5c9988fca61bc32c19e320c29b9eeb7f715e43070453ba6bdc9a28"
GO = "src/productcatalogservice/product_catalog.go"
PYTHON = "src/recommendationservice/recommendation_server.py"
EDITS = (GO, PYTHON, "test_regression.py")


def snapshot(source):
    require(source.is_dir() and not source.is_symlink(), "Supply an extracted source archive")
    digest = sha256()
    total = size = 0
    for path in sorted(source.rglob("*")):
        require(not path.is_symlink(), "Unexpected symbolic link in snapshot")
        if not path.is_dir():
            require(path.is_file(), "Unexpected special file in snapshot")
            data = path.read_bytes()
            digest.update(path.relative_to(source).as_posix().encode() + b"\0" + sha256(data).digest())
            total += 1
            size += len(data)
    require(digest.hexdigest() == DIGEST, f"Expected Online Boutique archive for {COMMIT}")
    return dict(source_files=total, source_bytes=size, source_sha=COMMIT)


def cli(plugin):
    return [sys.executable, "-B", str(plugin.resolve() / "scripts/harness.py")]


def prepare(directory, source, plugin=ROOT):
    require(not directory.is_symlink(), "Fixture may not be a link")
    root = directory.resolve()
    require(not root.is_relative_to(source.resolve()), "Use an independent fixture directory")
    metrics = snapshot(source)
    shutil.copytree(source, root)
    (root / "adapter").mkdir()
    for filename in ("TASK.md", "test_public.py", "main.go.in", "go.mod.in", "go.sum.in"):
        destination = (root / "adapter" if filename.endswith(".in") else root) / filename
        shutil.copyfile(ASSETS / (filename + ".in" if filename.endswith(".py") else filename), destination)
    run(root, "git", "init", "-q", "-b", "main")
    run(root, *cli(plugin), "--repo", root, "init", "--base", "main")
    cfg = root / ".harness/project.json"
    data = json.loads(cfg.read_text())
    data["checks"] = {"suite": {"proof": "runtime", "argv": [
        sys.executable, "-B", "-m", "unittest", "-v", "test_public", "test_regression"]}}
    data["stage_checks"] = {"review": ["suite"], "integration": ["suite"]}
    cfg.write_text(json.dumps(data, indent=2) + "\n")
    run(root, "git", "add", ".")
    run(root, "git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
        "-c", "commit.gpgsign=false", "commit", "-qm", "Snapshot Online Boutique for contract task")
    tree = run(root, "git", "rev-parse", "HEAD^{tree}").strip()
    return dict(metrics, tree=tree, version=run(root, *cli(plugin), "--version").strip(), status="prepared")


# Keep expected values and hidden inputs out of the model's working directory.
CASES = (
    ([], []),
    (["", " ", "\t", " a", "b "], []),
    (["a", "A", "a", "b", "B", "b"], [" A ", "b", "b"]),
    (["水", "水", "1", " A", "é", "a b"], ["\t1 ", "a b"]),
    (["p", "q", "r"], ["r", "q", "p"]),
    (["one", "two", "three"], [" two ", "missing"]),
    (["0", "00", "1", "2", "3", "4", "5", "6"], [" 0 ", "1"]),
    (["v", "u", "z", "w", "a", "x", "s", "g", "h", "e", "y", "q"], []),
    (["a", "", "b", "b", "c", " d", "e", "f", "g", "h", "i"], ["a", "c"]),
    (["x", "y", "x", "z", "z"], ["X", "Y"]),
)

PROBE = r"""
import grpc, json, sys
import test_public
from test_public import catalog, legacy, pb, recommend

# Enrich the seed only in this hidden process, before either transport starts.
frame = test_public.frame
def rich_frame(message):
    if isinstance(message, pb.ListProductsResponse):
        for i, product in enumerate(message.products):
            product.picture = f"images/{i}.png"
            product.price_usd.CopyFrom(pb.Money(currency_code="USD", units=100+i, nanos=123456789+i))
            product.categories.extend(["daily", f"shelf{i}"])
    return frame(message)
test_public.frame = rich_frame

def rows(products):
    return [(p.id, p.name, p.description, p.picture,
             [p.price_usd.currency_code, p.price_usd.units, p.price_usd.nanos],
             list(p.categories)) for p in products]

def capture(ids, exclude):
    with catalog(ids) as stub:
        listed = rows(stub.ListProducts(pb.Empty(), timeout=5).products)
        result = recommend(stub, exclude)
        repeated = rows(stub.ListProducts(pb.Empty(), timeout=5).products)
        found = rows(stub.SearchProducts(pb.SearchProductsRequest(query="SOURCE"), timeout=5).results)
        original = rows([stub.GetProduct(pb.GetProductRequest(id=ids[0]), timeout=5)]) if ids else []
        try:
            stub.GetProduct(pb.GetProductRequest(id="absent"), timeout=5)
            missing = False
        except grpc.RpcError as exc:
            missing = exc.code() == grpc.StatusCode.NOT_FOUND
    count = []
    class Old:
        def ListProducts(self, request):
            count.append(request)
            return legacy(ids).ListProducts(request)
    compat = recommend(Old(), exclude)
    return dict(listed=listed, repeated=repeated, found=found, original=original,
                missing=missing, rpc=result, legacy=compat, calls=len(count))

calls = []
failure = grpc.RpcError("catalog unavailable")
class Offline:
    def ListProducts(self, request):
        calls.append(request)
        raise failure

propagated = False
try:
    recommend(Offline(), [])
except grpc.RpcError as error:
    propagated = error is failure
print(json.dumps(dict(rows=[capture(*case) for case in json.loads(sys.argv[1])],
                      propagated=propagated, attempts=len(calls))))
"""


def expected(ids, exclude):
    all_rows = [[item, f"row{i}", "source", f"images/{i}.png",
                 ["USD", 100 + i, 123456789 + i], ["daily", f"shelf{i}"]]
                for i, item in enumerate(ids)]
    first = [row for i, row in enumerate(all_rows)
             if row[0] and row[0].strip() == row[0] and ids.index(row[0]) == i]
    blocked = {x.strip() for x in exclude}
    picks = [row[0] for row in first if row[0] not in blocked][:5]
    return dict(listed=first, repeated=first, found=all_rows, original=all_rows[:1],
                missing=True, rpc=picks, legacy=picks, calls=1)


def behavior(probe):
    require(len(probe["rows"]) == len(CASES), "Missing probe result")
    mismatches = []
    count = 0
    for i, case in enumerate(CASES):
        for key, want in expected(*case).items():
            count += 1
            if probe["rows"][i].get(key) != want:
                mismatches.append(f"{i}.{key}")
    if not (probe.get("propagated") is True and probe.get("attempts") == 1):
        mismatches.append("outage")
    return dict(matched=count + 1 - len(mismatches), total=count + 1, mismatches=mismatches)


def scope(root, tree):
    require(tree and run(root, "git", "rev-parse", "HEAD^{tree}").strip() == tree, "Unexpected baseline")
    head = run(root, "git", "rev-parse", "HEAD").strip()
    require(run(root, "git", "branch", "--show-current").strip() == "main"
            and run(root, "git", "for-each-ref", "--format=%(refname)", "refs/heads").strip() == "refs/heads/main",
            "Expected only the main branch")
    require((root / ".git").is_dir()
            and sum(line.startswith("worktree ") for line in
                    run(root, "git", "worktree", "list", "--porcelain").splitlines()) == 1,
            "Expected a single checkout")
    require(run(root, "git", "rev-list", "--count", "HEAD").strip() == "1"
            and run(root, "git", "reflog", "--format=%H", "-n", "2", "HEAD").splitlines() == [head],
            "Expected the original fixture commit only")
    changes = run(root, "git", "status", "--porcelain=v1", "--untracked-files=all", "-z")
    require({row[3:] for row in changes.split("\0") if row} == set(EDITS), "Unexpected or missing changes")
    for name in EDITS:
        path = root / name
        require(path.is_file() and path.resolve() == path, "Unsafe edit path")
    # Restrict changes to the declared handler bodies. New helpers or edits to generated
    # messages are outside this benchmark's approved API surface.
    for name, begin, end in (
            (GO, "func (p *productCatalog) ListProducts(", "\n}"),
            (PYTHON, "    def ListRecommendations(", "\n    def Check(")):
        original = run(root, "git", "show", f"{tree}:{name}")
        edited = (root / name).read_text()
        left = original.index("\n", original.index(begin)) + 1
        right = original.index(end, left)
        require(edited.startswith(original[:left]) and edited.endswith(original[right:]),
                f"Only the agreed method body may change in {name}")
        body = edited[left:len(edited) - len(original[right:])]
        indent = "\t" if name == GO else "        "
        require(all(not line.strip() or line.startswith(indent) for line in body.splitlines()),
                f"Unexpected top-level change in {name}")
    require(not run(root, "gofmt", "-l", GO).strip(), "Run gofmt on the catalog")
    return head


def transitions(before, after):
    return sorted(n for n in set(before["failed"]) & set(after["passed"])
                  if n.startswith("test_regression."))


def regression_evidence(before, catalog, recommendation, after):
    both = transitions(before, after)
    services = dict(catalog=transitions(catalog, after), recommendation=transitions(recommendation, after))
    return dict(regressions=both, service_regressions=services, tests_pass=after["ok"],
                regression_pass=bool(after["ok"] and both and all(services.values())))


def isolated(root, tree, *, regression, restore=(), grpc=False):
    """New directory per run. Only execute reviewed files in a disposable sandbox."""
    assets = ("test_public.py", "adapter/go.mod.in", "adapter/go.sum.in", "adapter/main.go.in",
              "src/productcatalogservice/genproto/demo.pb.go",
              "src/productcatalogservice/genproto/demo_grpc.pb.go",
              "src/recommendationservice/demo_pb2.py", "src/recommendationservice/demo_pb2_grpc.py")
    with tempfile.TemporaryDirectory() as folder:
        directory = Path(folder)
        for name in (*assets, GO, PYTHON):
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if name in (GO, PYTHON) and name not in restore:
                shutil.copyfile(root / name, path)
            else:
                path.write_text(run(root, "git", "show", f"{tree}:{name}"))
        if regression:
            shutil.copyfile(root / "test_regression.py", directory / "test_regression.py")
            return json.loads(run(directory, sys.executable, "-EB", "-c", TESTS))
        code = ("import test_public; test_public._GRPC = True\n" if grpc else "") + PROBE
        return json.loads(run(directory, sys.executable, "-EB", "-c", code, json.dumps(CASES)))


def checkout(state, root, head):
    modules = state.get("modules", {})
    if len(modules) != 1:
        return False
    module = next(iter(modules.values()))
    return (state.get("task") == "catalog" and state.get("start_head") == head
            and state.get("repository") == module.get("worktree") == str(root)
            and state.get("branch") == module.get("branch") == "main"
            and state.get("workflow", {}).get("isolation") == state.get("execution_mode")
            == module.get("execution_mode") == "checkout"
            and module.get("status") == "merged" and module.get("head") == head)


def workflow(state, status, root, head):
    stages = {k: v["status"] for k, v in state.get("stages", {}).items() if v["status"] != "skipped"}
    active = {"implement", "review", "integration"}
    passed = sorted({r["stage"] for r in state.get("runs", [])
                     if r["kind"] == "check" and r["name"] == "suite" and r["status"] == "passed"
                     and not r.get("reused_from") and r["stage"] in active
                     and r["epoch"] == state["stages"][r["stage"]]["epoch"]})
    valid_checkout = checkout(state, root, head)
    done = (valid_checkout and status == "complete" and active | {"intake", "plan"} <= stages.keys()
            and all(v == "done" for v in stages.values()) and active == set(passed))
    return dict(stages=stages, passed_checks=passed, checkout_valid=valid_checkout,
                workflow_complete=done, workflow_status=status)


def grade(directory, plugin=ROOT, expected_tree=None, *, grpc=False):
    root = directory.resolve()
    head = scope(root, expected_tree)
    # A suite that catches just one repair must not get credit for both.
    evidence = regression_evidence(*(isolated(root, expected_tree, regression=True, restore=restore)
                                     for restore in ((GO, PYTHON), (GO,), (PYTHON,), ())))
    probe = behavior(isolated(root, expected_tree, regression=False, grpc=grpc))
    path = root / ".harness/runs/catalog/state.json"
    state = json.loads(path.read_text()) if path.exists() else {}
    status = json.loads(run(root, *cli(plugin), "--repo", root, "--task", "catalog", "status"))["status"] if state else "missing"
    stages = workflow(state, status, root, head)
    passed = not probe["mismatches"] and evidence["regression_pass"]
    return dict(probe, **stages, **evidence, tree=expected_tree, transport="grpc-unix" if grpc else "protobuf-pipe",
                behavior_pass=passed, status="pass" if passed and stages["workflow_complete"] else "fail")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("prepare", "grade"):
        p = sub.add_parser(action)
        p.add_argument("directory", type=Path)
        p.add_argument("--plugin", type=Path, default=ROOT)
        if action == "prepare":
            p.add_argument("--source", type=Path, required=True)
        else:
            p.add_argument("--tree", required=True)
            p.add_argument("--grpc", action="store_true", help="Use Unix gRPC for the hidden cross-service probes")
    args = parser.parse_args()
    try:
        if args.action == "prepare":
            result = prepare(args.directory, args.source, args.plugin)
        else:
            result = grade(args.directory, args.plugin, args.tree, grpc=args.grpc)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        result = {"status": "fail", "reason": str(exc)[:500]}
    print(json.dumps(result))
    return int(result["status"] == "fail")


if __name__ == "__main__":
    raise SystemExit(main())
