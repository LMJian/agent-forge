"""Real-source regression probes plus a trusted public-CLI recovery replay."""
from pathlib import Path
import sys
import tempfile
import unittest

from evals import long_task as lab


class LongTaskTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()

    def sources(self):
        root = self.base / "src"
        (root / "Lib").mkdir(parents=True)
        for name in lab.MODULES:
            (root / "Lib" / (name + ".py")).write_bytes(lab.source(name).read_bytes())
        (root / "test_public.py").write_text(lab.PUBLIC)
        (root / "test_regression.py").write_text(lab.REGRESSIONS)
        return root

    def test_oracle_catches_each_missing_fix_despite_passing_public_suite(self):
        root = self.sources()
        full = lab.check_sources(root)
        self.assertTrue(full["behavior_pass"])
        self.assertEqual(full["matched"], 144)
        self.assertEqual(len(full["regressions"]), 3)
        for name in lab.MODULES:
            with self.subTest(name=name):
                source = root / "Lib" / (name + ".py")
                text = source.read_text()
                source.write_text(lab.seed(name, text))
                lab.run(root, sys.executable, "-B", "-m", "unittest", "test_public")
                result = lab.check_sources(root)
                self.assertLess(result["matched"], result["total"])
                self.assertFalse(result["behavior_pass"])
                source.write_text(text)

    def test_signature_changes_fail_even_with_all_144_outputs_matching(self):
        root = self.sources()
        for module in lab.MODULES:
            with self.subTest(module=module):
                path = root / "Lib" / (module + ".py")
                original = path.read_text()
                token = ("def _splitext(p, sep, altsep, extsep):" if module == "genericpath"
                         else "def splitext(p):")
                path.write_text(original.replace(token, token[:-2] + ", extra=False):", 1))
                result = lab.check_sources(root)
                self.assertEqual(result["matched"], 144)
                self.assertTrue(result["tests_pass"])
                self.assertFalse(result["behavior_pass"])
                self.assertFalse(result["signatures_match"])
                path.write_text(original)

    def test_subtest_matches_the_same_parameterized_assertion(self):
        root = self.sources()
        (root / "test_regression.py").write_text(
            "import unittest\n"
            "from test_public import posix, win\n"
            "class Regression(unittest.TestCase):\n"
            "    def test_paths(self):\n"
            "        for api in (win, posix):\n"
            "            with self.subTest(api=api.__name__):\n"
            "                self.assertEqual(api.splitext('a.tar.gz'), ('a.tar', '.gz'))\n")
        result = lab.check_sources(root)
        self.assertTrue(result["behavior_pass"])
        self.assertEqual(result["regressions"], [
            "test_regression.Regression.test_paths (api='ntpath')",
            "test_regression.Regression.test_paths (api='posixpath')",
        ])

    def test_unmatched_errored_or_skipped_subtests_cannot_prove_a_fix(self):
        root = self.sources()
        for label, statement, ok in (
            ("changed", "with self.subTest(fixed=fixed): self.assertTrue(fixed)", True),
            ("error", "with self.subTest(case=1): self.assertEqual(1 / fixed, 1)", True),
            ("skip", "with self.subTest(case=1): self.skipTest('skip') if fixed else self.fail()", False),
        ):
            with self.subTest(label=label):
                (root / "test_regression.py").write_text(
                    "import unittest\n"
                    "from test_public import win\n"
                    "class Regression(unittest.TestCase):\n"
                    "    def test_paths(self):\n"
                    "        fixed = win.splitext('a.tar.gz') == ('a.tar', '.gz')\n"
                    f"        {statement}\n")
                result = lab.check_sources(root)
                self.assertEqual(result["matched"], 144)
                self.assertEqual(result["tests_pass"], ok)
                self.assertEqual(result["regressions"], [])
                self.assertFalse(result["behavior_pass"])

    def test_marker_from_baseline_cannot_turn_a_failure_green(self):
        root = self.sources()
        (root / "test_regression.py").write_text(
            "from pathlib import Path\nimport unittest\n"
            "class Regression(unittest.TestCase):\n"
            "    def test_marker(self):\n"
            "        marker = Path('marker')\n"
            "        previous = marker.exists()\n"
            "        marker.touch()\n"
            "        self.assertTrue(previous)\n")
        result = lab.check_sources(root)
        self.assertEqual(result["matched"], 144)
        self.assertFalse(result["behavior_pass"])
        self.assertEqual(result["regressions"], [])

    def test_fixture_commands_ignore_inherited_git_paths_and_configuration(self):
        # Import in a fresh process to exercise environment captured at module load, too.
        import os
        import subprocess
        probe = "import os; print(*sorted(k for k in os.environ if k.startswith('GIT_')))"
        cmd = ("from evals import long_task as lab; import sys; "
               "print(lab.run(lab.ROOT, sys.executable, '-ISB', '-c', sys.argv[1]))")
        env = dict(os.environ, GIT_DIR="outer", GIT_WORK_TREE="outer", GIT_INDEX_FILE="outer",
                   GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="test.flag", GIT_CONFIG_VALUE_0="yes")
        keys = subprocess.check_output([sys.executable, "-B", "-c", cmd, probe], cwd=lab.ROOT,
                                       env=env, text=True, timeout=20).split()
        self.assertEqual(keys, ["GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM", "GIT_TERMINAL_PROMPT"])

    def test_passing_tests_without_a_regression_do_not_count(self):
        root = self.sources()
        (root / "test_regression.py").write_text("from test_public import Public\n")
        data = lab.check_sources(root)
        self.assertTrue(data["tests_pass"])
        self.assertEqual(data["matched"], data["total"])
        self.assertEqual(data["regressions"], [])
        self.assertFalse(data["behavior_pass"])

    def test_snapshot_excludes_installed_packages_external_links_and_build_data(self):
        src, dest = self.sources() / "Lib", self.base / "snapshot"
        for name in ("site-packages", "dist-packages", "config-3", "local_package"):
            (src / name).mkdir()
            (src / name / "private.py").write_text("raise AssertionError")
        (src / "os.py").symlink_to(src / "genericpath.py")
        (src / "email").symlink_to(src / "site-packages", target_is_directory=True)
        info = lab.snapshot(dest, src)
        self.assertEqual(info["source_files"], 3)
        self.assertEqual({p.stem for p in (dest / "Lib").rglob("*.py")}, set(lab.MODULES))
        with self.assertRaisesRegex(ValueError, "Unsupported CPython"):
            lab.seed("ntpath", "changed snapshot")

    def test_real_cli_replay_resumes_twice_and_rechecks_stale_completions(self):
        root = self.base / "paths"
        trial = lab.Trial(root, lab.ROOT)
        data = trial.replay()
        self.assertEqual(data["status"], "pass")
        self.assertEqual(data["passed_checks"], ["implement", "review", "integration"])
        self.assertEqual(data["failures"], [["test_posix", "test_shared", "test_windows"],
                                           ["test_posix", "test_windows"]])
        self.assertEqual(data["response_bytes"], sum(c["response_bytes"] for c in data["calls"]))
        self.assertGreater(data["elapsed_seconds"], 0)
        with self.assertRaises(FileExistsError):
            trial.prepare()
        with self.assertRaisesRegex(ValueError, "Unexpected input tree"):
            lab.grade(root, expected_tree="other")
        with self.assertRaisesRegex(ValueError, "Unexpected input tree"):
            lab.grade(root)
        impl = root / "Lib/genericpath.py"
        impl.write_text(impl.read_text() + "\n")
        stale = lab.grade(root, expected_tree=data["tree"])
        self.assertTrue(stale["behavior_pass"])
        self.assertEqual(stale["status"], "fail")
        self.assertEqual(stale["workflow_status"], "stale")
        (root / "test_public.py").write_text("raise AssertionError\n")
        with self.assertRaisesRegex(ValueError, "Unexpected or missing changes"):
            lab.grade(root, expected_tree=data["tree"])
