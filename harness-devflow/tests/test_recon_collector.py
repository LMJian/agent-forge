"""Observable collector safety, coverage and history behavior in disposable inputs."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "skills/brownfield-recon/scripts/collect_evidence.py"
spec = importlib.util.spec_from_file_location("recon_collector", SCRIPT)
collector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collector)


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="recon-inputs-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def search(self, keyword, **kwargs):
        warnings, searches = [], {}
        coverage = {}
        files = collector.list_files(self.root, warnings, coverage=coverage)
        hits = collector.keyword_hits(self.root, [keyword], kwargs.pop("max_hits", 10), warnings,
                                      files=files, searches=searches, coverage=coverage, **kwargs)
        return hits[keyword], searches[keyword], warnings

    def test_ignored_credentials_never_reach_content_search(self):
        private = ["secrets.yaml", "secrets.ppe.json", ".netrc", ".npmrc", ".pypirc",
                   "service-account.json", ".env.local", "keys/key.pem", ".aws/config",
                   ".envrc", ".env-prod", ".docker/config.json", ".yarnrc.yml",
                   "service/secrets/local.yaml", "prod-secret.yaml", "ops/PROD_SECRETS.toml"]
        for name in private:
            self.write(name, "FIXTURE_SECRET_SENTINEL\n")
        self.write(".gitignore", "\n".join(private))
        self.write("app.py", "FIXTURE_PUBLIC_SENTINEL\n")
        commands = []
        original = collector.run

        def spy(cmd, *args, **kwargs):
            if "--json" in cmd:
                commands.extend(cmd[cmd.index("--") + 2:])
            return original(cmd, *args, **kwargs)

        with patch.object(collector, "run", side_effect=spy):
            hits, result, _ = self.search("FIXTURE_SECRET_SENTINEL")
        self.assertFalse(set(commands).intersection(private))
        self.assertFalse(set(collector.fallback_files(self.root)).intersection(private))
        for path in private:
            with self.assertRaises(ValueError, msg=path):
                collector.normalize_scopes(self.root, [path])
        self.assertFalse(hits)
        self.assertTrue(result["complete"])
        self.assertTrue(self.search("FIXTURE_PUBLIC_SENTINEL")[0])

    def cli(self, *args):
        return json.loads(subprocess.check_output([sys.executable, str(SCRIPT), "--repo-root",
                                                  str(self.root), *args], text=True, timeout=20))

    def test_source_only_excludes_repository_history_and_knowledge(self):
        self.write("src/public.py", "VISIBLE")
        self.write(".ai_knowledge/hidden-note.md", "OUTSIDE")
        self.git("init", "-q")
        self.git("add", "src/public.py")
        self.git("commit", "-qm", "UNRELATED_SUBJECT")
        result = self.cli("--scope", "src", "--source-only", "--keyword", "VISIBLE")
        self.assertEqual(result["searches"]["fixed"]["VISIBLE"]["status"], "matched")
        for key in ("git", "knowledge"):
            self.assertEqual(result[key]["skipped"], "source_only")
        self.assertNotIn("UNRELATED_SUBJECT", json.dumps(result))
        self.assertNotIn("hidden-note", json.dumps(result))
        for opts in ([], ["--scope", "src", "--knowledge-root", "."],
                     ["--scope", "src", "--workflow-task", "other"], ["--scope", "src", "--base-ref", "HEAD"]):
            proc = subprocess.run([sys.executable, "-B", SCRIPT, "--repo-root", self.root, "--source-only", *opts],
                                  capture_output=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn(b"--source-only", proc.stderr)

    def test_prefixed_assignments_are_masked_while_token_code_is_preserved(self):
        self.write("token.py", 'PAYMENT_TOKEN="PRIVATE_FIXTURE"\n'
                   'service_api_key: PRIVATE_FIXTURE\nnpmAuthToken: PRIVATE_FIXTURE\n'
                   'def validate_token(token): return token is not None\n')
        data = self.cli("--keyword", "TOKEN", "--keyword", "api_key", "--keyword", "AuthToken",
                        "--keyword", "validate_token")
        self.assertNotIn("PRIVATE_FIXTURE", json.dumps(data))
        for keyword in ("TOKEN", "api_key", "AuthToken"):
            self.assertIn("[REDACTED]", data["keyword_hits"][keyword][0]["text"])
        self.assertIn("return token is not None", data["keyword_hits"]["validate_token"][0]["text"])

    def test_ignore_rules_bound_directory_claims_but_allow_a_selected_file(self):
        self.write("src/handler.py", "TARGET\n")
        self.write("src/public.py", "VISIBLE\n")
        for marker in (".ignore", ".rgignore"):
            rule = self.write("src/" + marker, "handler.py\n")
            directory = self.cli("--scope", "src", "--keyword", "TARGET", "--keyword", "VISIBLE")
            self.assertFalse(directory["inventory"]["coverage"]["complete"])
            self.assertFalse(directory["keyword_hits"]["TARGET"])
            self.assertTrue(directory["keyword_hits"]["VISIBLE"])
            row = directory["searches"]["fixed"]["TARGET"]
            self.assertTrue(row["query_complete"])
            self.assertFalse(row["complete"])
            self.assertEqual(row["status"], "partial")
            self.assertIn("ignore_rules", row["reason_codes"])
            exact = self.cli("--scope", "src/handler.py", "--keyword", "TARGET")
            self.assertEqual(exact["searches"]["fixed"]["TARGET"]["status"], "matched")
            self.assertTrue(exact["inventory"]["coverage"]["complete"])
            rule.unlink()

    def test_inherited_exclusions_are_not_bypassed_by_explicit_directory_arguments(self):
        self.write("billing/public/routes.py", "visible refund")
        self.write("billing/private/worker.py", "SECRET refund")
        self.write("billing/private/nested/worker.py", "SECRET refund")
        self.write("other/worker.py", "OTHER refund")
        for rule in ("billing/.ignore", "billing/.rgignore"):
            for pattern in ("private/", "/private/", "pri*"):
                with self.subTest(rule=rule, pattern=pattern):
                    marker = self.write(rule, pattern + "\n")
                    result = self.cli("--source-only", "--scope", "billing/private",
                                      "--scope", "billing/private/nested", "--scope", "billing/public",
                                      "--keyword", "refund")
                    self.assertEqual([x["path"] for x in result["keyword_hits"]["refund"]],
                                     ["billing/public/routes.py"])
                    row = result["searches"]["fixed"]["refund"]
                    self.assertEqual(row["status"], "partial")
                    self.assertIn("ancestor_ignore", row["reason_codes"])
                    self.assertNotIn("SECRET refund", json.dumps(result))
                    marker.unlink()

    def test_inherited_rules_keep_unrelated_scopes_without_enumerating_siblings(self):
        self.write(".ignore", "tests/\n**/node_modules/**\n**/*.map\ndocs/[0-9]\nsrc/generated/\n")
        self.write("tests/order.py", "return TARGET")
        self.write("src/generated/order.py", "return TARGET")
        self.write("src/worker.py", "return TARGET")
        warnings, coverage = [], {}
        with patch.object(collector.os, "walk", side_effect=AssertionError("unexpected traversal")), \
                patch.object(collector, "run", wraps=collector.run) as run:
            files = collector.list_files(self.root, warnings, ["src"], coverage)
        self.assertEqual(files, ["src/worker.py"])
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--") + 1:], ["src"])
        self.assertFalse(coverage["complete"])
        self.assertNotIn("ancestor_ignore", coverage["reason_codes"])

    def test_a_symlinked_ignore_must_not_reach_rg(self):
        outside = self.write("outside", "hidden.py")
        self.write("src/visible.py", "TARGET")
        (self.root / "src/.ignore").symlink_to(outside)
        for scopes in (["src"], ["."]):
            coverage = {}
            with patch.object(collector, "run", side_effect=AssertionError("rg would follow symlink")):
                files = collector.list_files(self.root, [], scopes, coverage)
            self.assertNotIn("src/visible.py", files)
            self.assertIn("inventory_error", coverage["reason_codes"])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires a FIFO to detect unintended reads")
    def test_nested_ignore_links_are_pruned_before_rg_can_open_them(self):
        # Opening the target blocks. A bounded rg call proves pruning happens
        # before parsing rules, rather than filtering names from the result.
        outside = self.root / "outside"
        os.mkfifo(outside)
        self.write("src/public/.ignore", "*.py\n!allowed.py\n")
        self.write("src/public/allowed.py", "TARGET")
        self.write("src/public/hidden.py", "TARGET")
        for directory in ("a/[nested]", ".aws", "vendor"):
            self.write(f"src/{directory}/private.py", "TARGET")
        original = collector.run
        for rule in (".ignore", "src/.rgignore"):
            marker = self.write(rule, "unrelated/\n")
            for ignore in (".ignore", ".rgignore"):
                with self.subTest(rule=rule, ignore=ignore):
                    links = [self.root / "src" / name / ignore for name in ("a/[nested]", ".aws", "vendor")]
                    for link in links:
                        link.symlink_to(outside)
                    coverage = {}
                    with patch.object(collector, "run", side_effect=lambda cmd, cwd: original(cmd, cwd, timeout=2)):
                        files = collector.list_files(self.root, [], ["src"], coverage)
                    self.assertEqual([p for p in files if p.endswith(".py")], ["src/public/allowed.py"])
                    self.assertIn("inventory_error", coverage["reason_codes"])
                    for link in links:
                        link.unlink()
            marker.unlink()

    def test_descendant_reinclusion_stays_with_rg(self):
        self.write(".ignore", "src/inner/**\n!src/inner/allowed.py\n")
        self.write("src/inner/allowed.py", "TARGET")
        self.write("src/inner/hidden.py", "TARGET")
        coverage = {}
        files = collector.list_files(self.root, [], ["src/inner"], coverage)
        self.assertEqual(files, ["src/inner/allowed.py"])
        self.assertFalse(coverage["complete"])

    def test_ambiguous_recursive_rule_cannot_force_wider_discovery(self):
        self.write(".ignore", "**/private/\n")
        self.write("src/private/order.py", "TARGET")
        coverage = {}
        with patch.object(collector, "run", side_effect=AssertionError("excluded directory reached rg")):
            files = collector.list_files(self.root, [], ["src/private"], coverage)
        self.assertEqual(files, [])
        self.assertIn("ancestor_ignore", coverage["reason_codes"])

    def test_identical_terms_share_a_single_query_within_each_search_mode(self):
        self.write("src/a.py", "x.value")
        with patch.object(collector, "run", wraps=collector.run) as run:
            for fixed in (True, False):
                hits = collector.keyword_hits(self.root, ["x.value", "x.value"], 2, [], fixed=fixed,
                                              files=["src/a.py"])
                self.assertEqual(len(hits["x.value"]), 1)
        self.assertEqual(run.call_count, 2)
        self.assertIn("-F", run.call_args_list[0].args[0])
        self.assertNotIn("-F", run.call_args_list[1].args[0])

    def test_ignore_rules_never_expand_on_missing_or_failing_rg(self):
        self.write("src/.ignore", "*\n")
        self.write("src/sub/handler.py", "TARGET\n")
        self.write("app.py", "PUBLIC\n")
        self.assertEqual(collector.fallback_files(self.root, ["src/sub"]), [])
        for tool in (None, "rg"):
            coverage, warnings = {}, []
            with patch.object(collector.shutil, "which", return_value=tool), \
                    patch.object(collector, "run", return_value=(2, "", "simulated failure")):
                self.assertEqual(collector.list_files(self.root, warnings, coverage=coverage), ["app.py"])
            self.assertIn("inventory_error", coverage["reason_codes"])
            self.assertFalse(coverage["complete"])
            self.assertTrue(warnings)

    def test_workflow_metadata_is_opt_in_bounded_and_redacted(self):
        self.git("init", "-q")
        self.write("src/handler.py", "def handler(): pass\n")
        self.git("add", "src")
        self.git("commit", "-qm", "x" * 500)
        self.git("commit", "-qm", "PAYMENT_TOKEN=FAKE_SUBJECT", "--allow-empty")
        self.write(".artifacts/other/state.json", json.dumps({"feature": "UNRELATED_TITLE"}))
        self.write(".artifacts/current/state.json", json.dumps({
            "feature": "x" * 262144, "branch": "token=FAKE_BRANCH",
            "stages": {"one": {"status": "api_key=FAKE_STAGE"}, "two": {"status": "ok"}}}))
        default = self.cli("--scope", "src", "--limit", "1")
        self.assertEqual(default["devflow"], [])
        self.assertEqual(default["knowledge"]["files"], [])
        self.assertNotIn("FAKE_SUBJECT", json.dumps(default))
        self.assertTrue(default["git"]["recent_commits"][1]["subject"].endswith("[TRUNCATED]"))
        self.assertLess(len(json.dumps(default)), 8192)
        chosen = self.cli("--scope", "src", "--workflow-task", "current", "--limit", "1")
        self.assertNotIn("UNRELATED_TITLE", json.dumps(chosen))
        self.assertNotIn("FAKE_", json.dumps(chosen))
        row, = chosen["devflow"]
        self.assertLess(len(row["feature"]), 300)
        self.assertTrue(row["feature"].endswith("[TRUNCATED]"))
        self.assertEqual(row["stages_truncated"], 1)
        self.assertIn("[REDACTED]", row["stage_statuses"]["one"])

    def test_selected_workflow_cannot_escape_or_follow_symlinks(self):
        p = self.write("private/state.json", '{"feature":"OUTSIDE"}')
        (self.root / ".artifacts").mkdir()
        (self.root / ".artifacts/link").symlink_to(p.parent)
        result = self.cli("--workflow-task", "link")
        self.assertFalse(result["devflow"])
        self.assertIn("symlink", str(result["warnings"]))
        for task in ["..", "../private", "secrets"]:
            p = subprocess.run([sys.executable, str(SCRIPT), "--repo-root", str(self.root),
                                "--workflow-task", task], capture_output=True, text=True)
            self.assertEqual(p.returncode, 2)
            self.assertNotIn("OUTSIDE", p.stdout)

    def test_aggregate_output_limit_never_silently_drops_matches(self):
        keys = [f"TERM_{i:02}" for i in range(40)]
        self.write("repeated.txt", ((" ".join(keys) + " " + "x" * 210) + "\n") * 50)
        raw = subprocess.check_output([sys.executable, str(SCRIPT), "--repo-root", str(self.root),
                                       *(arg for key in keys for arg in ("--keyword", key))], timeout=30)
        self.assertLessEqual(len(raw), 1024 * 1024)
        data = json.loads(raw)
        self.assertTrue(data["report_truncated"])
        for key in keys:
            row = data["searches"]["fixed"][key]
            self.assertEqual(row["status"], "partial")
            self.assertFalse(row["complete"])
            self.assertEqual(row["omitted_matches"], 50)
            self.assertEqual(row["returned_matches"], len(data["keyword_hits"][key]))
            self.assertIn("report_budget", row["reason_codes"])

    def test_snippets_redact_assignments_headers_and_url_credentials(self):
        self.write("app.py", 'client_secret = "FAKE_SECRET_VALUE"\n'
                   'app_secret = "FAKE_APP_SECRET"\nsecret = "FAKE_BARE_SECRET"\n'
                   'headers = {"Authorization": "Bearer FAKE_BEARER_VALUE"}\n'
                   'endpoint = "https://fixture:FAKE_URL_PASSWORD@example.invalid/"\n')
        for keyword, value in [("client_secret", "FAKE_SECRET_VALUE"),
                               ("app_secret", "FAKE_APP_SECRET"), ("secret", "FAKE_BARE_SECRET"),
                               ("Authorization", "FAKE_BEARER_VALUE"), ("endpoint", "FAKE_URL_PASSWORD")]:
            hits, result, _ = self.search(keyword)
            self.assertTrue(hits)
            self.assertTrue(result["complete"])
            self.assertNotIn(value, json.dumps(hits))
            self.assertIn("REDACTED", json.dumps(hits))

    def test_error_is_not_a_complete_negative_result(self):
        self.write("app.py", "hello\n")
        hits, result, _ = self.search("[", fixed=False)
        self.assertFalse(hits)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error_kind"], "command_error")
        self.assertFalse(result["complete"])
        self.assertEqual(self.search("absent")[1]["status"], "no_match")

    def test_unicode_line_separator_is_part_of_the_match_not_a_json_delimiter(self):
        self.write("app.py", "prefix\u2028MATCH\n")
        hits, result, _ = self.search("MATCH")
        self.assertEqual(result["status"], "matched")
        self.assertEqual(hits[0]["text"], "prefix\u2028MATCH")

    def test_redaction_handles_spaces_and_escaped_quotes(self):
        for value in ['password: ALPHA BETA GAMMA', r'{"client_secret":"ALPHA\"BETA","client_id":"public"}',
                      r"password = 'ALPHA\'BETA'"]:
            text = collector.redact(value)
            self.assertIn("REDACTED", text)
            self.assertFalse(any(part in text for part in ["ALPHA", "BETA", "GAMMA"]))
            if 'client_id' in value:
                self.assertIn('"client_id":"public"', text)

    def test_missing_tool_has_explicit_outcome(self):
        with patch.object(collector.shutil, "which", return_value=None):
            hits, result, _ = self.search("absent")
        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(result["complete"])

    def test_malformed_and_non_text_events_cannot_be_complete_no_match(self):
        self.write("app.py", "hello\n")
        files = ["app.py"]
        for stdout, expected in [('[]\n', "error"), ('not-json\n', "error"),
                                 ('{"type": []}\n', "error"), ('{"type": "unexpected"}\n', "error"),
                                 ('{"type": "end", "data": {"path": {"text": []}}}\n', "error"),
                                 (json.dumps({"type": "match", "data": {"path": {"bytes": "YQ=="},
                                     "lines": {"text": "MATCH"}, "line_number": 1}}) + '\n', "partial")]:
            searches = {}
            with patch.object(collector, "run", return_value=(0, stdout, "")):
                collector.keyword_hits(self.root, ["MATCH"], 1, [], files=files, searches=searches)
            self.assertEqual(searches["MATCH"]["status"], expected)
            self.assertFalse(searches["MATCH"]["complete"])
            self.assertEqual(searches["MATCH"]["completed_files"], 0 if expected == "error" else 1)

    def test_byte_budget_bounds_raw_capture_and_reports_incomplete(self):
        self.write("long.txt", "MATCH " + "x" * 262144)
        hits, result, _ = self.search("MATCH", max_hits=1, byte_budget=4096)
        self.assertLessEqual(result["output_bytes"], 4096)
        self.assertIn("byte_budget", result["reason_codes"])
        self.assertEqual(result["status"], "partial")
        self.assertFalse(result["complete"])

    def test_command_budget_stops_child_and_retains_bounded_output(self):
        rc, out, _ = collector.run([sys.executable, "-c", "import os; os.write(1, b'x' * 2000000)"],
                                    self.root, max_output_bytes=1024)
        self.assertEqual(rc, 125)
        self.assertEqual(len(out), 1024)

    def test_timeout_is_not_empty_success(self):
        rc, _, _ = collector.run([sys.executable, "-c", "import time; time.sleep(2)"], self.root, timeout=0.03)
        self.assertEqual(rc, 124)

    @unittest.skipUnless(os.name == "posix", "POSIX process-group cleanup")
    def test_timeout_stops_descendants_not_only_the_parent(self):
        marker = self.root / 'descendant-survived'
        child = ('import time; from pathlib import Path; time.sleep(0.5); '
                 'Path(' + repr(str(marker)) + ').write_text("fixture")')
        parent = ('import subprocess,sys,time; subprocess.Popen([sys.executable,"-c",' + repr(child) + ']); '
                  'print("spawned", flush=True); time.sleep(2)')
        rc, out, _ = collector.run([sys.executable, '-c', parent], self.root, timeout=0.25)
        self.assertEqual(rc, 124)
        self.assertIn('spawned', out)
        time.sleep(0.6)
        self.assertFalse(marker.exists())

    @unittest.skipUnless(os.name == "posix", "POSIX process-group cleanup")
    def test_group_cleanup_denied_retains_primary_failure_and_bounds_wait(self):
        for expression, expected in [("print('x' * 1000)", 125), ("import time; time.sleep(2)", 124)]:
            with patch.object(collector.os, "killpg", side_effect=PermissionError("denied")):
                code, _, error = collector.run([sys.executable, "-c", expression], self.root,
                                               timeout=0.4, max_output_bytes=32)
            self.assertEqual(code, expected)
            self.assertIn("descendant exit unconfirmed", error)
            self.assertIn("denied", error)
        with patch.object(collector.os, "killpg", side_effect=ProcessLookupError()):
            code, _, error = collector.run([sys.executable, "-c", "print('x' * 1000)"],
                                           self.root, max_output_bytes=32)
        self.assertEqual(code, 125)
        self.assertNotIn("cleanup", error)

    @unittest.skipUnless(os.name == "posix", "POSIX process-group cleanup")
    def test_cleanup_uncertainty_reaches_query_record(self):
        self.write("long.txt", "TARGET " + "y" * 30000)
        with patch.object(collector.os, "killpg", side_effect=PermissionError("denied")):
            _, row, warnings = self.search("TARGET", byte_budget=128)
        self.assertIn("byte_budget", row["reason_codes"])
        self.assertIn("denied", row["cleanup_error"])
        self.assertIn("unconfirmed", str(warnings))
        self.assertFalse(row["complete"])

    @unittest.skipUnless(os.name == "posix", "POSIX process-group cleanup")
    def test_parent_exit_with_grandchild_holding_pipes_does_not_mask_timeout(self):
        child = "import time; print('ready', flush=True); time.sleep(2)"
        parent = f"import subprocess,sys; subprocess.Popen([sys.executable,'-c',{child!r}])"
        with patch.object(collector.os, "killpg", side_effect=PermissionError("denied")):
            code, out, diagnostic = collector.run([sys.executable, "-c", parent], self.root, timeout=0.5)
        self.assertEqual(code, 124)
        self.assertIn("ready", out)
        self.assertIn("pipe still open", diagnostic)
        self.assertIn("exit unconfirmed", diagnostic)

    def test_sample_limit_and_exact_match_have_different_coverage(self):
        self.write("app.py", "MATCH\nMATCH\nMATCH\n")
        _, result, _ = self.search("MATCH", max_hits=1)
        self.assertFalse(result["complete"])
        self.assertIn("hit_limit", result["reason_codes"])
        self.write("app.py", "MATCH\n")
        _, result, _ = self.search("MATCH", max_hits=1)
        self.assertEqual(result["status"], "matched")
        self.assertTrue(result["complete"])

    def test_skipped_oversized_input_prevents_absence_claim(self):
        self.write("large.txt", "x" * ((2 << 20) + 1))
        _, result, _ = self.search("absent")
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["skipped_files"]["oversized"], 1)

    def test_symlink_sources_and_scopes_are_not_followed(self):
        self.write("app.py", "MATCH\n")
        (self.root / "link.py").symlink_to(self.root / "app.py")
        hits, _, _ = self.search("MATCH")
        self.assertEqual([h["path"] for h in hits], ["app.py"])
        with self.assertRaisesRegex(ValueError, "symlink"):
            collector.normalize_scopes(self.root, ["link.py"])

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args],
                       env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
                       cwd=self.root, check=True, capture_output=True)

    def test_diverged_base_does_not_pollute_branch_hotspots(self):
        git = self.git
        def commit(message):
            git("add", ".")
            git("commit", "-qm", message)

        git("init", "-qb", "main")
        self.write("base.py", "base=1\n")
        commit("common")
        git("checkout", "-qb", "topic")
        self.write("topic.py", "topic=1\n")
        commit("topic change")
        git("checkout", "-q", "main")
        self.write("base_only.py", "base_only=1\n")
        commit("base advancement")
        git("checkout", "-q", "topic")
        evidence = collector.git_evidence(self.root, "main", 40, 80, [])
        self.assertEqual([r["path"] for r in evidence["branch_diff_files"]], ["topic.py"])
        self.assertEqual([r["path"] for r in evidence["history_hotspots"]], ["topic.py"])
        self.assertEqual(evidence["churn_range"], evidence["merge_base_commit"] + "..HEAD")

    def test_git_paths_preserve_unicode_whitespace_and_rename_destinations(self):
        git = self.git
        committed = "测试 文件.py"
        renamed = "重命名\t文件.py"
        untracked = "新 文件.py"
        git("init", "-q")
        self.write("before.py", "one\ntwo\nthree\n")
        git("add", ".")
        git("commit", "-qm", "common")
        git("mv", "before.py", committed)
        self.write(committed, "one\ntwo\nthree\nfour\n")
        git("commit", "-qam", "renamed")
        git("mv", committed, renamed)
        self.write(untracked, "pending")
        evidence = collector.git_evidence(self.root, "HEAD~", 40, 80, [])
        self.assertEqual([r["path"] for r in evidence["branch_diff_files"]], [committed])
        self.assertEqual([r["path"] for r in evidence["history_hotspots"]], [committed])
        self.assertEqual([r["path"] for r in evidence["working_tree_diff_files"]], [renamed])
        self.assertCountEqual(evidence["dirty_paths"], [renamed, untracked])

    def test_cli_preserves_legacy_hits_with_structured_outcomes(self):
        self.write("app.py", "MATCH\n")
        result = subprocess.run([sys.executable, str(SCRIPT), "--repo-root", str(self.root),
                                 "--keyword", "MATCH", "--regex-keyword", "[", "--output", "-"],
                                capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)
        self.assertEqual(data["schema_version"], "brownfield-recon-evidence-v1")
        self.assertTrue(data["keyword_hits"]["MATCH"])
        self.assertEqual(data["searches"]["fixed"]["MATCH"]["status"], "matched")
        self.assertEqual(data["searches"]["regex"]["["]["status"], "error")

    def test_cli_rejects_non_finite_or_non_positive_budgets(self):
        for option, value in [("--search-timeout", "nan"), ("--search-timeout", "inf"),
                              ("--search-byte-budget", "0")]:
            result = subprocess.run([sys.executable, str(SCRIPT), "--repo-root", str(self.root),
                                     option, value], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
