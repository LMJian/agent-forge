import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REVIEW = Path(__file__).resolve().parents[2] / "skill-plugin-review"
CHECK = REVIEW / "scripts" / "inspect_target.py"
SKILL = """---
name: summarize
description: >-
  Create a local summary when given a report.
compatibility: Requires git.
---
Read the report and write a summary.
"""


class ReviewPreflightTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "test plugin"
        self.root.mkdir()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text, encoding="utf-8")
        return path

    def scan(self, path, kind, *, no_site=False):
        command = [sys.executable, "-I", "-B"]
        if no_site:
            command.append("-S")
        proc = subprocess.run([*command, CHECK, path, "--kind", kind], capture_output=True,
                              check=True, timeout=10, text=True, cwd=self.root)
        return json.loads(proc.stdout)

    def test_reviewer_is_a_standalone_skill(self):
        result = self.scan(REVIEW, "skill")
        self.assertEqual(result["checked"], ["SKILL.md"])
        self.assertEqual(result["issues"] + result["skipped"], [])

    def test_explicit_skill_accepts_compatibility_and_checks_directory(self):
        path = self.write("summarize/SKILL.md", SKILL)
        self.assertEqual(self.scan(path, "skill")["issues"], [])
        bad = self.write("other/SKILL.md", SKILL)
        self.assertEqual(self.scan(bad.parent, "skill")["issues"],
                         [{"path": "SKILL.md", "code": "name_mismatch"}])

    def test_no_parser_is_not_a_pass_or_a_failure(self):
        path = self.write("summarize/SKILL.md", SKILL)
        result = self.scan(path, "skill", no_site=True)
        self.assertEqual(result["issues"] + result["checked"], [])
        self.assertEqual(result["skipped"], [{"path": "SKILL.md", "code": "yaml_unavailable"}])

    def test_portable_fields_and_body(self):
        path = self.write("summarize/SKILL.md", SKILL.split("compatibility:")[0] +
                          "compatibility: []\nmetadata: {tag: [a, b]}\n---\n")
        result = self.scan(path, "skill")
        self.assertCountEqual([item["code"] for item in result["issues"]],
                              ["body_missing", "compatibility_invalid", "metadata_invalid"])

    def test_codex_manifest_discovers_embedded_skills_without_executing_target(self):
        manifest = self.write(".codex-plugin/plugin.json", '{"name":"brief","skills":"./skills/"}')
        self.write("yaml.py", "raise RuntimeError('untrusted local module')")
        self.write("skills/summarize/SKILL.md", SKILL)
        self.write("skills/draft/SKILL.md", "---\nname: draft\ndescription: ''\n---\nBody\n")
        result = self.scan(manifest, "plugin")
        self.assertCountEqual(result["profiles"], ["Codex", "Agent Skills"])
        self.assertIn("skills/summarize/SKILL.md", result["checked"])
        self.assertEqual(result["issues"], [{"path": "skills/draft/SKILL.md",
                                             "code": "description_invalid"}])

    def test_multiple_profiles_preserve_partial_evidence(self):
        self.write("plugin.json", json.dumps({
            "$schema": "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json",
            "name": "brief",
        }))
        self.write(".claude-plugin/plugin.json", '{"name":"brief","skills":"./other/"}')
        self.write(".codex-plugin/plugin.json", "{")
        result = self.scan(self.root, "plugin")
        self.assertCountEqual(result["profiles"], ["Agent Plugins 1.1.0", "Claude Code"])
        self.assertCountEqual(result["issues"], [{"path": ".codex-plugin/plugin.json", "code": "json_invalid"},
                                                 {"path": "other", "code": "missing_declared_path"}])
        self.assertEqual(result["skipped"], [])

    def test_local_links_exclude_examples_and_equivalent_paths_match(self):
        path = self.write("summarize/SKILL.md", SKILL + """
Use [template](references/missing.md#summary) for `--brief`.
`[example](assets/inline.md)` is an example.
Literal fragment ](scripts/unused.py).
```md
[example](assets/example.md)
```
> ~~~md
> [example](references/in-quote.md)
> ~~~
""")
        self.write("summarize/agents/openai.yaml", "interface: {}")
        result = self.scan(path.parent / "agents" / "..", "skill")
        self.assertEqual(result["issues"], [{"path": "references/missing.md", "code": "missing_reference"}])
        self.write("summarize/references/missing.md", "# Actual template")
        self.assertEqual(self.scan(path, "skill")["issues"], [])

    def test_duplicate_fields_do_not_silently_override(self):
        self.write(".codex-plugin/plugin.json", '{"name":"first","name":"last"}')
        self.write("skills/summarize/SKILL.md", SKILL.replace("name:", "name: other\nname:"))
        result = self.scan(self.root, "plugin")
        self.assertEqual(result["checked"], [])
        self.assertCountEqual(result["issues"], [{"path": p, "code": "duplicate_key"}
                                                 for p in (".codex-plugin/plugin.json", "skills/summarize/SKILL.md")])

    def test_invalid_yaml_scalar_does_not_hide_other_components(self):
        self.write("skills/summarize/SKILL.md", SKILL)
        for name, tag in (("one", "!!bool invalid"), ("two", '!!int ""'), ("three", "!!timestamp invalid")):
            self.write(f"skills/{name}/SKILL.md", SKILL.replace("name: summarize", f"name: {tag}"))
        result = self.scan(self.root, "plugin")
        self.assertEqual(result["checked"], ["skills/summarize/SKILL.md"])
        self.assertCountEqual(result["issues"], [{"path": f"skills/{name}/SKILL.md", "code": "yaml_invalid"}
                                                 for name in ("one", "two", "three")])

    def test_codex_follows_declarations_and_flags_missing_components(self):
        self.write(".codex-plugin/plugin.json",
                   '{"name":"brief","skills":"./flows/","hooks":"./hooks/session.json"}')
        self.write("flows/summarize/SKILL.md", SKILL)
        self.write("skills/unused/SKILL.md", "Not registered by this manifest")
        result = self.scan(self.root, "plugin")
        self.assertCountEqual(result["checked"], [".codex-plugin/plugin.json", "flows/summarize/SKILL.md"])
        self.assertEqual(result["issues"], [{"path": "hooks/session.json", "code": "missing_declared_path"}])

    def test_empty_declared_folder_is_a_coverage_gap(self):
        self.write(".codex-plugin/plugin.json", '{"name":"brief","skills":"./flows/"}')
        self.write("flows/notes.md", "Nothing to load")
        result = self.scan(self.root, "plugin")
        self.assertEqual(result["issues"], [])
        self.assertIn({"path": "flows", "code": "no_skill_found"}, result["skipped"])

    def test_claude_adds_paths_and_never_follows_external_declarations(self):
        self.write(".claude-plugin/plugin.json", json.dumps({
            "name": "brief", "skills": ["./more/summarize", "../outside"], "hooks": "./config.json"}))
        self.write("more/summarize/SKILL.md", SKILL)
        self.write("skills/summarize/SKILL.md", SKILL)
        self.write("config.json", "{")
        (self.root.parent / "outside").mkdir()
        (self.root.parent / "outside/SKILL.md").write_text("untrusted")
        result = self.scan(self.root, "plugin")
        self.assertCountEqual(result["checked"], [".claude-plugin/plugin.json", "more/summarize/SKILL.md",
                                                   "skills/summarize/SKILL.md"])
        self.assertEqual(result["issues"], [{"path": "config.json", "code": "json_invalid"}])
        self.assertEqual(result["skipped"], [{"path": ".claude-plugin/plugin.json",
                                              "code": "unsafe_or_unsupported_skills"}])

    def test_portable_1_1_checks_components_and_ignores_shadowed_overlay(self):
        schema = "https://agent-plugins.org/schemas/1.1.0/"
        self.write("plugin.json", json.dumps({
            "$schema": schema + "plugin.schema.json", "name": "bad..plugin", "skills": "./custom/",
            "extensions": {"com.openai": {"hooks": "./active.json"}}}))
        self.write(".codex-plugin/plugin.json", '{"name":"brief","hooks":"./obsolete.json"}')
        self.write("active.json", '{"hooks":{}}')
        self.write("hooks.json", "{")
        self.write("mcp.json", json.dumps({"$schema": schema + "mcp.schema.json", "mcpServers": []}))
        result = self.scan(self.root, "plugin")
        self.assertIn("active.json", result["checked"])
        self.assertCountEqual([(i["path"], i["code"]) for i in result["issues"]], [
            ("plugin.json", "plugin_name_invalid"), ("plugin.json", "unknown_manifest_field"),
            ("hooks.json", "json_invalid"), ("mcp.json", "component_schema")])
        self.write("plugin.json", json.dumps({"$schema": schema + "plugin.schema.json", "name": "good.plugin"}))
        self.write("hooks.json", json.dumps({"$schema": schema + "hooks.schema.json", "hooks": {}}))
        self.write("mcp.json", json.dumps({"$schema": schema + "mcp.schema.json", "mcpServers": {}}))
        self.assertEqual(self.scan(self.root, "plugin")["issues"],
                         [{"path": "obsolete.json", "code": "missing_declared_path"}])

    def test_large_plugin_reports_partial_coverage(self):
        for index in range(25):
            self.write(f"skills/report-{index}/SKILL.md", SKILL.replace("summarize", f"report-{index}"))
        result = self.scan(self.root, "plugin")
        self.assertEqual(len(result["checked"]), 24)
        self.assertIn({"path": "skills", "code": "limit"}, result["skipped"])

    def test_direct_entry_does_not_hide_portable_children(self):
        self.write("plugin.json", json.dumps({"name": "brief",
                   "$schema": "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json"}))
        self.write(".claude-plugin/plugin.json", '{"name":"brief","skills":"./skills/"}')
        self.write("skills/SKILL.md", SKILL.replace("name: summarize", "name: skills"))
        self.write("skills/other/SKILL.md", SKILL)
        result = self.scan(self.root, "plugin")
        self.assertIn("skills/SKILL.md", result["checked"])
        self.assertEqual(result["issues"], [{"path": "skills/other/SKILL.md", "code": "name_mismatch"}])

    def test_claude_optional_defaults_checked_if_present(self):
        self.write(".claude-plugin/plugin.json", '{"name":"brief"}')
        self.assertEqual(self.scan(self.root, "plugin")["issues"], [])
        for path in ("hooks/hooks.json", ".mcp.json"):
            self.write(path, "{")
        result = self.scan(self.root, "plugin")
        self.assertCountEqual(result["issues"], [{"path": p, "code": "json_invalid"}
                                                 for p in ("hooks/hooks.json", ".mcp.json")])

    def test_manifestless_plugin_checks_only_present_defaults(self):
        self.write("hooks/hooks.json", "{")
        self.write(".mcp.json", "[]")
        result = self.scan(self.root, "plugin")
        self.assertIn({"path": ".", "code": "no_manifest"}, result["skipped"])
        self.assertCountEqual(result["issues"], [{"path": p, "code": "json_invalid"}
                                                 for p in ("hooks/hooks.json", ".mcp.json")])
        manifest = self.write(".codex-plugin/plugin.json", '{"name":"brief"}')
        self.assertEqual(self.scan(manifest, "plugin")["issues"], [])

    def test_manifestless_layout_and_unread_inputs_are_not_defects(self):
        self.write("skills/summarize/SKILL.md", SKILL)
        self.write("skills/large/SKILL.md", "x" * (128 * 1024 + 1))
        result = self.scan(self.root, "plugin")
        self.assertEqual(result["checked"], ["skills/summarize/SKILL.md"])
        self.assertEqual(result["issues"], [])
        self.assertCountEqual([item["code"] for item in result["skipped"]], ["no_manifest", "too_large"])

    def test_does_not_follow_symlinked_package_entries(self):
        outside = self.root.parent / "outside"
        (outside / "summarize").mkdir(parents=True)
        (outside / "summarize/SKILL.md").write_text(SKILL)
        (outside / "plugin.json").write_text('{"name":"outside"}')
        (self.root / ".codex-plugin").symlink_to(outside, target_is_directory=True)
        (self.root / "skills").symlink_to(outside, target_is_directory=True)
        result = self.scan(self.root, "plugin")
        self.assertEqual(result["checked"] + result["issues"], [])
        self.assertCountEqual(result["skipped"], [{"path": path, "code": "symlink"}
                                                 for path in (".codex-plugin", "skills")])
