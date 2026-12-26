import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[2]


class DeepSeekSyncTests(unittest.TestCase):
    def test_invalid_options_never_start_sync(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            script, environment = self.install_fixture(fixture)
            local = fixture / "codex/AGENTS.md"
            local.write_text("personal rules")
            for args in (["--chek"], ["--check", "extra"]):
                with self.subTest(args=args):
                    result = subprocess.run([script, *args], env=environment, capture_output=True)
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(local.read_text(), "personal rules")
                    self.assertFalse((fixture / "backups").exists())

    def install_fixture(self, fixture):
        environment = {
            **os.environ,
            "HOME": str(fixture),
            "DSH_HOME": str(fixture / ".dsh"),
            "DSH_SKILLS_DIR": str(fixture / "skills"),
            "DSH_AGENTS_DIR": str(fixture / "agents"),
            "CODEX_HOME": str(fixture / "codex"),
            "AGENT_FORGE_BACKUP_DIR": str(fixture / "backups"),
        }
        script = str(REPO / "scripts/sync-deepseek.sh")
        subprocess.run([script], check=True, env=environment, capture_output=True)
        return script, environment

    def test_check_distinguishes_current_checkout_from_stale_or_broken_plugin_links(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            script, environment = self.install_fixture(fixture)
            profiles = fixture / "custom-home/profiles"
            environment["DSH_HOME"] = str(profiles.parent)
            for name, target in (("a", REPO / "harness-devflow/dsh"), ("b", fixture / "missing"),
                                 ("c", fixture / "other-checkout")):
                link = profiles / name / "node_modules/@local/harness-devflow-dsh"
                link.parent.mkdir(parents=True)
                link.symlink_to(target)
            (fixture / "other-checkout").mkdir()
            result = subprocess.run([script, "--check"], env=environment, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(result.stdout.count("[已安装]"), 1)
            self.assertEqual(result.stdout.count("[链接异常]"), 2)
            self.assertFalse((fixture / "backups").exists())

    def test_sync_and_check_ignore_python_caches_and_os_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            _, environment = self.install_fixture(fixture)
            checkout = fixture / "checkout"
            for name in ("brownfield-recon", "lark-context-explore", "server-tech-design",
                         "skill-plugin-review", "codex-agent-rules"):
                shutil.copytree(REPO / name, checkout / name)
            script = checkout / "scripts/sync-deepseek.sh"
            script.parent.mkdir()
            shutil.copy2(REPO / "scripts/sync-deepseek.sh", script)
            source = checkout / "brownfield-recon"
            installed = fixture / "skills/brownfield-recon"
            (source / "SKILL.md").write_text("new version")
            cache = Path("scripts/__pycache__/local.pyc")
            (source / cache).parent.mkdir(exist_ok=True)
            (source / cache).write_bytes(b"local bytecode")
            (source / ".DS_Store").touch()
            subprocess.run([script], check=True, env=environment, capture_output=True)
            self.assertEqual((installed / "SKILL.md").read_text(), "new version")
            self.assertFalse((installed / cache).exists())
            self.assertFalse((installed / ".DS_Store").exists())
            (installed / cache).parent.mkdir(exist_ok=True)
            (installed / cache).write_bytes(b"host bytecode")
            subprocess.run([script, "--check"], check=True, env=environment, capture_output=True)
            subprocess.run([script], check=True, env=environment, capture_output=True)
            self.assertEqual((installed / cache).read_bytes(), b"host bytecode")

    def test_sync_only_copies_current_skills_and_preserves_existing_local_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            skills = fixture / "skills"
            script, environment = self.install_fixture(fixture)

            expected_skills = {"brownfield-recon", "lark-context-explore", "server-tech-design", "skill-plugin-review"}
            self.assertEqual({path.name for path in skills.iterdir()}, expected_skills)
            for name in expected_skills:
                self.assertTrue((skills / name / "SKILL.md").is_file())

            for resource in ("scripts/inspect_target.py", "references/standards.md",
                             "references/evaluation.md", "agents/openai.yaml"):
                self.assertEqual((skills / "skill-plugin-review" / resource).read_bytes(),
                                 (REPO / "skill-plugin-review" / resource).read_bytes())

            old_copy = skills / "travel-english-coach" / "SKILL.md"
            old_copy.parent.mkdir()
            old_copy.write_text("Previously installed skill\n", encoding="utf-8")
            subprocess.run([script], check=True, env=environment, capture_output=True)
            subprocess.run([script, "--check"], check=True, env=environment, capture_output=True)
            self.assertEqual(old_copy.read_text(encoding="utf-8"), "Previously installed skill\n")

    def test_check_reports_small_and_large_diffs_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            script, environment = self.install_fixture(fixture)
            first, second = (fixture / "skills" / name for name in ("brownfield-recon", "lark-context-explore"))
            (first / "SKILL.md").write_text("local recon\n")
            (second / "SKILL.md").write_text("local lark\n")
            self.assertFalse((fixture / "backups").exists())
            for extra_count in (0, 1600):
                with self.subTest(extra_count=extra_count):
                    for index in range(extra_count):
                        (first / (f"extra-{index:04}-" + "x" * 100)).touch()
                    result = subprocess.run([script, "--check"], env=environment, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 1, result.stderr)
                    self.assertIn("[差异] brownfield-recon", result.stdout)
                    self.assertIn("[差异] lark-context-explore", result.stdout)
                    self.assertIn("检查结果：存在差异", result.stdout)
                    first_report = result.stdout.split("[差异] brownfield-recon", 1)[1].split("[差异] lark-context-explore", 1)[0]
                    self.assertEqual(sum(line.startswith("    ") for line in first_report.splitlines()),
                                     20 if extra_count else 1)
                    self.assertFalse((fixture / "backups").exists())
                    self.assertEqual((first / "SKILL.md").read_text(), "local recon\n")

    def test_copy_failure_preserves_installed_skill_and_retry_can_update(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            script, environment = self.install_fixture(fixture)
            installed = fixture / "skills/brownfield-recon/SKILL.md"
            installed.write_text("local user version\n")
            shim = fixture / "bin/cp"
            shim.parent.mkdir()
            shim.write_text('#!/bin/sh\nfor arg do\n  if [ "$arg" = "$SYNC_FIXTURE_SOURCE" ]; then exit 28; fi\ndone\n'
                            'exec "$SYNC_FIXTURE_CP" "$@"\n')
            shim.chmod(0o755)
            failing = {**environment, "PATH": str(shim.parent) + os.pathsep + environment["PATH"],
                       "SYNC_FIXTURE_CP": shutil.which("cp"), "SYNC_FIXTURE_SOURCE": str(REPO / "brownfield-recon")}
            result = subprocess.run([script], env=failing, capture_output=True)
            self.assertEqual(result.returncode, 28)
            self.assertEqual(installed.read_text(), "local user version\n")
            self.assertEqual(list(installed.parent.parent.glob(".agent-forge-sync.*")), [])

            subprocess.run([script], check=True, env=environment, capture_output=True)
            self.assertEqual(installed.read_bytes(), (REPO / "brownfield-recon/SKILL.md").read_bytes())
            backups = list((fixture / "backups").glob("*/brownfield-recon/SKILL.md"))
            self.assertTrue(any(path.read_text() == "local user version\n" for path in backups))

    def test_replacement_failure_restores_original(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            script, environment = self.install_fixture(fixture)
            installed = fixture / "skills/brownfield-recon/SKILL.md"
            installed.write_text("local user version\n")
            shim = fixture / "bin/mv"
            shim.parent.mkdir()
            shim.write_text('#!/bin/sh\ncase "$1" in */replacement) exit 29 ;; esac\nexec "$SYNC_FIXTURE_MV" "$@"\n')
            shim.chmod(0o755)
            failing = {**environment, "PATH": str(shim.parent) + os.pathsep + environment["PATH"],
                       "SYNC_FIXTURE_MV": shutil.which("mv")}
            result = subprocess.run([script], env=failing, capture_output=True)
            self.assertEqual(result.returncode, 29)
            self.assertEqual(installed.read_text(), "local user version\n")
            self.assertEqual(list(installed.parent.parent.glob(".agent-forge-sync.*")), [])

    def test_older_checkout_learning_files_remain_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            subprocess.run(["git", "init", "-q", str(fixture)], check=True)
            shutil.copyfile(REPO / ".gitignore", fixture / ".gitignore")
            legacy_dir = fixture / "travel-english-coach"
            legacy_dir.mkdir()
            for name in ("progress.json", "progress.previous.json", ".progress.lock"):
                (legacy_dir / name).touch()
            result = subprocess.run(
                ["git", "-c", "core.excludesFile=/dev/null", "ls-files", "--others",
                 "--exclude-standard", "--", legacy_dir.name],
                cwd=fixture, check=True, capture_output=True, text=True,
            )
            self.assertEqual(result.stdout, "")

    def test_rules_merge_preserves_extension_mode_backup_and_idempotence(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            script, env = self.install_fixture(home)
            local = home / "codex/AGENTS.md"
            template = local.read_bytes()
            previous = home / "previous.md"
            previous.write_bytes(template.replace(b"Before mutations", b"Before edits"))
            self.assertNotEqual(template, previous.read_bytes())
            extra = "\n## 私有约定\nKeep ticket IDs.\n".encode()
            local.write_bytes(previous.read_bytes() + extra)
            local.chmod(0o660)
            before = local.read_bytes()
            alias = home / "alias"
            alias.symlink_to(local)
            for args in (["--check"], [], ["--merge-rules", local], ["--merge-rules", alias],
                         ["--merge-rules", home / "agents/AGENTS.md"]):
                result = subprocess.run([script, *args], env=env, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(local.read_bytes(), before)
                self.assertFalse((home / "backups").exists())
            subprocess.run([script, "--merge-rules", previous], env=env, check=True, capture_output=True)
            self.assertEqual(local.read_bytes(), template + extra)
            self.assertEqual(local.stat().st_mode & 0o777, 0o660)
            for args in ([], ["--check"], ["--merge-rules", previous]):
                result = subprocess.run([script, *args], env=env, check=True, capture_output=True, text=True)
                self.assertIn("保留个人扩展", result.stdout)
                self.assertEqual(local.read_bytes(), template + extra)
            self.assertEqual([p.read_bytes() for p in (home / "backups").glob("*/codex/AGENTS.md")], [before])

    def test_rule_preflight_stops_on_other_host_conflict_or_link(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            script, env = self.install_fixture(home)
            first = home / "codex/AGENTS.md"
            second = home / "agents/AGENTS.md"
            first.unlink()
            second.write_text("personal notes")
            result = subprocess.run([script], env=env, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(first.exists())
            self.assertEqual(second.read_text(), "personal notes")
            first.symlink_to(second)
            result = subprocess.run([script, "--replace-rules"], env=env, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(first.is_symlink())
            self.assertEqual(second.read_text(), "personal notes")

    def test_explicit_rule_replacement_and_priority_file_visibility(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            script, env = self.install_fixture(home)
            local = home / "codex/AGENTS.md"
            original = local.read_bytes()
            local.write_bytes(original + b"\n# local\n")
            previous = local.read_bytes()
            priority = home / ".dsh/AGENTS.md"
            priority.parent.mkdir()
            priority.write_text("other instructions")
            subprocess.run([script, "--replace-rules"], env=env, check=True, capture_output=True)
            self.assertEqual(local.read_bytes(), original)
            self.assertEqual([p.read_bytes() for p in (home / "backups").glob("*/codex/AGENTS.md")], [previous])
            result = subprocess.run([script, "--check"], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn(str(priority), result.stdout)
            self.assertEqual(priority.read_text(), "other instructions")
            priority.write_bytes(original)
            subprocess.run([script, "--check"], env=env, check=True, capture_output=True)

    def test_rule_replacement_failure_restores_personal_text(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            script, env = self.install_fixture(home)
            local = home / "codex/AGENTS.md"
            local.write_text("my policy")
            shim = home / "bin/mv"
            shim.parent.mkdir()
            shim.write_text('#!/bin/sh\ncase "$1" in */replacement) exit 29 ;; esac\nexec "$REAL_MV" "$@"\n')
            shim.chmod(0o755)
            env.update(PATH=str(shim.parent) + os.pathsep + env["PATH"], REAL_MV=shutil.which("mv"))
            result = subprocess.run([script, "--replace-rules"], env=env, capture_output=True)
            self.assertEqual(result.returncode, 29)
            self.assertEqual(local.read_text(), "my policy")

    def test_hosts_can_share_one_rule_path(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            script, env = self.install_fixture(home)
            shared = home / "shared"
            env.update(CODEX_HOME=str(shared), DSH_AGENTS_DIR=str(shared))
            for args in ([], ["--check"]):
                subprocess.run([script, *args], env=env, capture_output=True, check=True)
                self.assertEqual((shared / "AGENTS.md").read_bytes(), (home / "codex/AGENTS.md").read_bytes())
