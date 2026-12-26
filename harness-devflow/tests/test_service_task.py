"""CI assertions for the Online Boutique grader without downloads, network or RPC packages."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evals import service_task as lab


class ServiceTaskTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_snapshot_rejects_modified_sources_links_and_preexisting_destinations(self):
        source = self.root / "source"
        source.mkdir()
        sample = source / "file"
        sample.write_bytes(b"pinned")
        digest = sha256(b"file\0" + sha256(b"pinned").digest()).hexdigest()
        with patch.object(lab, "DIGEST", digest):
            self.assertEqual(lab.snapshot(source)["source_files"], 1)
            with self.assertRaises(FileExistsError):
                lab.prepare(self.root, source)
            with self.assertRaisesRegex(ValueError, "independent"):
                lab.prepare(source / "nested", source)
            sample.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "archive"):
                lab.prepare(self.root / "trial", source)
            self.assertFalse((self.root / "trial").exists())
            (source / "link").symlink_to(sample)
            with self.assertRaisesRegex(ValueError, "link"):
                lab.snapshot(source)

    def test_scope_rejects_wrong_tree_signatures_and_edits_to_protected_files(self):
        root = self.root
        catalog, recommend, test = (root / name for name in lab.EDITS)
        catalog.parent.mkdir(parents=True)
        recommend.parent.mkdir(parents=True)
        catalog.write_text("package main\n\nfunc (p *productCatalog) ListProducts() int {\n\treturn 1\n}\n")
        recommend.write_text("class S:\n    def ListRecommendations(self):\n        return 1\n\n    def Check(self):\n        pass\n")
        lab.run(root, "git", "init", "-q", "-b", "main")
        lab.run(root, "git", "add", ".")
        lab.run(root, "git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                "commit", "-qm", "Fixture")
        tree = lab.run(root, "git", "rev-parse", "HEAD^{tree}").strip()
        test.write_text("import unittest\n")
        for path in (catalog, recommend):
            path.write_text(path.read_text().replace("return 1", "return 2"))
        lab.scope(root, tree)
        with self.assertRaisesRegex(ValueError, "baseline"):
            lab.scope(root, "other")
        for path, old, new in [(catalog, "int {", "int32 {"), (recommend, "(self):", "(self, x):"),
                               (recommend, "        return 2", "        return 2\n    fake = 1")]:
            original = path.read_text()
            path.write_text(original.replace(old, new, 1))
            with self.assertRaisesRegex(ValueError, "body|level"):
                lab.scope(root, tree)
            path.write_text(original)
        (root / "test_public.py").write_text("# changed\n")
        with self.assertRaisesRegex(ValueError, "changes"):
            lab.scope(root, tree)
        (root / "test_public.py").unlink()
        # Simulate a checkout change without switching branches.
        git = lab.run
        for command, output, reason in [(("branch", "--show-current"), "other", "main"),
                                        (("worktree", "list", "--porcelain"), "worktree a\nworktree b", "checkout")]:
            def altered(cwd, *args):
                return output if args[1:] == command else git(cwd, *args)
            with patch.object(lab, "run", altered), self.assertRaisesRegex(ValueError, reason):
                lab.scope(root, tree)
        lab.run(root, "git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                "commit", "--allow-empty", "-qm", "Extra commit, identical tree")
        with self.assertRaisesRegex(ValueError, "fixture commit"):
            lab.scope(root, tree)

    def test_strict_oracle_handles_duplicates_case_exclusions_and_capping(self):
        row = lab.expected(["a", "A", "a", " a ", "水", "", "b", "c", "d", "e", "f"], [" a ", "b"])
        self.assertEqual(row["rpc"], ["A", "水", "c", "d", "e"])
        self.assertEqual(row["legacy"], row["rpc"])
        self.assertEqual(row["listed"][0], ["a", "row0", "source", "images/0.png",
                                            ["USD", 100, 123456789], ["daily", "shelf0"]])
        self.assertEqual(len(row["listed"]), 8)
        self.assertEqual(len(row["found"]), 11)

    def test_oracle_detects_partial_rollout_and_masked_failures_independently(self):
        def passing():
            return dict(rows=[lab.expected(*case) for case in lab.CASES], propagated=True, attempts=1)
        self.assertEqual(lab.behavior(passing())["matched"], 81)
        for key in ("rpc", "legacy", "listed", "found", "repeated", "original", "missing", "calls"):
            data = passing()
            data["rows"][0][key] = None
            self.assertEqual(lab.behavior(data)["mismatches"], ["0." + key])
        for override in ({"propagated": False}, {"attempts": 2}):
            self.assertEqual(lab.behavior({**passing(), **override})["mismatches"], ["outage"])
        with self.assertRaisesRegex(ValueError, "Missing probe"):
            lab.behavior(dict(rows=[]))

    def test_metadata_loss_is_not_an_exact_product_match(self):
        # Round-trip as JSON to avoid sharing objects across probe results.
        rows = json.dumps([lab.expected(*case) for case in lab.CASES])
        for key in ("listed", "repeated", "found", "original"):
            for field, value in ((3, ""), (4, ["USD", 100, 0]), (5, ["daily"])):
                data = json.loads(rows)
                data[2][key][0][field] = value
                self.assertEqual(lab.behavior(dict(rows=data, propagated=True, attempts=1))["mismatches"],
                                 ["2." + key])

    def test_both_service_rollbacks_require_new_assertions(self):
        go = "test_regression.R.test_list"
        py = "test_regression.R.test_legacy"
        public = "test_public.Contract.test_order"
        baseline = dict(failed=[go, py])
        after = dict(ok=True, passed=[go, py, public])
        probe = dict(rows=[lab.expected(*case) for case in lab.CASES], propagated=True, attempts=1)
        for listed, legacy, expected in [([go], [py], True), ([go], [public], False),
                                          ([], [py], False), ([go], ["test_regression.R.test_other"], False)]:
            runs = [baseline, dict(failed=listed), dict(failed=legacy), after, probe]
            with patch.object(lab, "scope", return_value="head"), patch.object(
                    lab, "isolated", side_effect=runs) as isolated:
                result = lab.grade(self.root, expected_tree="tree")
            self.assertEqual([c.kwargs.get("restore") for c in isolated.call_args_list],
                             [(lab.GO, lab.PYTHON), (lab.GO,), (lab.PYTHON,), (), None])
            self.assertEqual(result["behavior_pass"], expected)
            self.assertFalse(result["workflow_complete"])
        self.assertFalse(lab.regression_evidence(dict(failed=[]), baseline, baseline, after)["regression_pass"])
        self.assertFalse(lab.regression_evidence(baseline, baseline, baseline,
                                                 dict(after, ok=False))["regression_pass"])

    def test_subtest_assertion_must_fail_then_pass_and_skips_do_not_count(self):
        (self.root / "test_public.py").write_text("import unittest\n")

        def observe(value, index=0):
            (self.root / "test_regression.py").write_text(
                "import unittest\nclass Regression(unittest.TestCase):\n"
                f"    def test_order(self):\n        with self.subTest(index={index}):\n"
                f"            {value}\n")
            return json.loads(lab.run(self.root, lab.sys.executable, "-EB", "-c", lab.TESTS))

        red = observe("self.assertEqual(1, 2)")
        green = observe("self.assertEqual(1, 1)")
        self.assertEqual(lab.transitions(red, green), ["test_regression.Regression.test_order (index=0)"])
        self.assertFalse(lab.transitions(red, observe("self.assertTrue(True)", index=1)))
        self.assertFalse(lab.transitions(green, green))
        self.assertFalse(lab.transitions(observe("raise RuntimeError('error')"), green))
        self.assertFalse(observe("self.skipTest('skip')")["ok"])

    def state(self):
        module = dict(branch="main", worktree=str(self.root), execution_mode="checkout", head="head", status="merged")
        return dict(task="catalog", repository=str(self.root), branch="main", start_head="head",
                    workflow=dict(isolation="checkout"), execution_mode="checkout", modules={"core": module})

    def test_checkout_requires_main_one_module_and_original_head(self):
        state = self.state()
        self.assertTrue(lab.checkout(state, self.root, "head"))
        module = state["modules"]["core"]
        for override in (dict(branch="other"), dict(start_head="other"), dict(modules={}),
                         dict(modules={"core": module, "extra": module}), dict(workflow={"isolation": "worktree"})):
            self.assertFalse(lab.checkout({**state, **override}, self.root, "head"))
        for override in (dict(worktree="/another"), dict(branch="other"), dict(head="new"),
                         dict(execution_mode="worktree"), dict(status="running")):
            invalid = dict(state, modules={"core": {**module, **override}})
            self.assertFalse(lab.checkout(invalid, self.root, "head"))

    def test_completion_needs_current_nonreused_checks_at_all_three_stages(self):
        stages = {s: dict(status="done", epoch=2) for s in ("intake", "plan", "implement", "review", "integration")}
        runs = [dict(stage=s, kind="check", name="suite", status="passed", epoch=2)
                for s in ("implement", "review", "integration")]
        state = dict(self.state(), stages=stages, runs=runs)
        self.assertTrue(lab.workflow(state, "complete", self.root, "head")["workflow_complete"])
        self.assertFalse(lab.workflow(state, "complete", self.root, "other")["workflow_complete"])
        self.assertFalse(lab.workflow(state, "stale", self.root, "head")["workflow_complete"])
        for override in ({"epoch": 1}, {"reused_from": "old"}, {"name": "other"}, {"status": "failed"}):
            state["runs"] = [*runs[:2], {**runs[-1], **override}]
            self.assertFalse(lab.workflow(state, "complete", self.root, "head")["workflow_complete"])
