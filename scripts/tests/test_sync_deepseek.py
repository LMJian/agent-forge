import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[2]


class DeepSeekSyncTests(unittest.TestCase):
    def test_sync_only_copies_current_skills_and_preserves_existing_local_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            skills = fixture / "skills"
            environment = {
                **os.environ,
                "DSH_SKILLS_DIR": str(skills),
                "DSH_AGENTS_DIR": str(fixture / "agents"),
                "CODEX_HOME": str(fixture / "codex"),
                "AGENT_FORGE_BACKUP_DIR": str(fixture / "backups"),
            }
            script = [str(REPO / "scripts/sync-deepseek.sh")]
            subprocess.run(script, check=True, env=environment, capture_output=True)

            expected_skills = {"brownfield-recon", "lark-context-explore", "server-tech-design"}
            self.assertEqual({path.name for path in skills.iterdir()}, expected_skills)
            for name in expected_skills:
                self.assertTrue((skills / name / "SKILL.md").is_file())

            old_copy = skills / "travel-english-coach" / "SKILL.md"
            old_copy.parent.mkdir()
            old_copy.write_text("Previously installed skill\n", encoding="utf-8")
            subprocess.run(script, check=True, env=environment, capture_output=True)
            subprocess.run([*script, "--check"], check=True, env=environment, capture_output=True)
            self.assertEqual(old_copy.read_text(encoding="utf-8"), "Previously installed skill\n")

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
