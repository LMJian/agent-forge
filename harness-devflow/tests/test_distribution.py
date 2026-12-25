"""Validate both distributable source and Codex's versioned installation layout."""
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("distribution_validator", ROOT / "scripts/validate_distribution.py")
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


class DistributionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="harness-distribution-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "harness-devflow" / "1.0.0+codex.fixture"
        shutil.copytree(ROOT, self.root, ignore=shutil.ignore_patterns("__pycache__", ".git", ".harness", ".DS_Store"))
        self.manifest = self.root / ".codex-plugin/plugin.json"
        data = json.loads(self.manifest.read_text())
        data["version"] = self.root.name
        self.manifest.write_text(json.dumps(data))

    def test_digest_tracks_runtime_changes_and_ignores_host_metadata(self):
        original = validator.package_digest(self.root)
        (self.root / ".DS_Store").write_text("local metadata")
        self.assertEqual(validator.package_digest(self.root), original)
        entry = self.root / "scripts/harness.py"
        entry.write_text(entry.read_text() + "\n# changed\n")
        self.assertNotEqual(validator.package_digest(self.root), original)

    def test_routing_eval_targets_exist_and_cover_both_outcomes(self):
        cases = json.loads((ROOT / "evals/routing.json").read_text())
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        self.assertEqual({bool(c["expected_first_skill_any_of"]) for c in cases}, {True, False})
        for case in cases:
            self.assertTrue(case["prompt"].strip())
            for name in case["expected_first_skill_any_of"]:
                self.assertTrue((ROOT / "skills" / name / "SKILL.md").is_file(), name)

    def test_release_versions_match_across_source_manifests(self):
        from harness import __version__
        for manifest in (".codex-plugin/plugin.json", ".plugin/plugin.json", "dsh/package.json"):
            with self.subTest(manifest=manifest):
                self.assertEqual(json.loads((ROOT / manifest).read_text())["version"], __version__)
        self.assertIn(f'version = "{__version__}"', (ROOT / "pyproject.toml").read_text().splitlines())

    def test_manifest_discovery_is_checked_against_packaged_files(self):
        data = json.loads(self.manifest.read_text())
        for path in ("./missing/", "../skills/", None):
            with self.subTest(path=path):
                self.manifest.write_text(json.dumps({**data, "skills": path}))
                self.assertTrue(validator.validate(self.root))
        self.manifest.write_text(json.dumps(data))
        (self.root / "scripts/harness.py").unlink()
        self.assertTrue(any("harness.py" in error for error in validator.validate(self.root)))

    def test_only_the_packaged_advisory_is_allowed(self):
        route = self.root / "hooks/codex.json"
        data = json.loads(self.manifest.read_text())
        original = route.read_bytes()
        self.manifest.write_text(json.dumps({**data, "hooks": "../hooks/codex.json"}))
        self.assertTrue(any("hook" in error for error in validator.validate(self.root)))
        self.manifest.write_text(json.dumps(data))
        route.write_bytes(original.replace(b"python3 -ISB", b"python3"))
        self.assertTrue(any("hook" in error for error in validator.validate(self.root)))
        route.write_bytes(original)
        (self.root / "scripts/prompt_route.py").unlink()
        self.assertTrue(any("hook" in error for error in validator.validate(self.root)))

    def test_invalid_discovery_metadata_fails_even_with_a_body_example(self):
        skill = self.root / "skills/intake/SKILL.md"
        for value in ('""', "null", "[]", "true", "x" * 1025, '"unterminated', ">-"):
            with self.subTest(value=value[:20]):
                skill.write_text(f"---\nname: intake\ndescription: {value}\n---\n\ndescription: body\n")
                self.assertTrue(any("intake" in error for error in validator.validate(self.root)))
        skill.write_text("---\nname: intake\n---\n\ndescription: body\n")
        self.assertTrue(validator.validate(self.root))

    def test_codex_cache_accepts_matching_base_version_and_build_suffix(self):
        self.assertEqual(validator.validate(self.root), [])

    def test_wrong_plugin_directory_is_rejected(self):
        wrong = self.root.with_name("unrelated-directory")
        self.root.rename(wrong)
        self.assertTrue(any("cache layout" in e for e in validator.validate(wrong)))

    def test_codex_package_needs_no_other_host_manifest(self):
        self.assertFalse((self.root / ".claude-plugin/plugin.json").exists())
        self.assertEqual(validator.validate(self.root), [])

    def test_codex_cache_rejects_skill_content_that_differs_from_recorded_hash(self):
        skill = self.root / "skills/server-tech-design/SKILL.md"
        skill.write_text(skill.read_text() + "\nThis packaged copy has drifted.\n")
        self.assertEqual(validator.validate(self.root), ["Bundled server-tech-design hash mismatch: SKILL.md"])
