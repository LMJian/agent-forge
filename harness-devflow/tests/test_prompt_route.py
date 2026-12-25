"""Agent-facing selection is separate from execution and approval."""
import json
import shlex
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from unittest.mock import patch

from evals import sessions
from scripts import prompt_route


class PromptRouteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve() / "repository"
        self.repo.mkdir()

    def send(self, prompt, **fields):
        data = dict(hook_event_name="UserPromptSubmit", prompt=prompt, cwd=str(self.repo))
        return prompt_route.reply({**data, **fields})

    def test_selection_uses_fixed_text_without_prompt_or_local_details(self):
        for prompt in ("在当前项目用 Harness 先确认开发环境", "Please start Harness Devflow in this repository.",
                       "Resume the active Harness task invoice", "接着 Harness 任务 invoice，看看上次做到哪"):
            with self.subTest(prompt=prompt):
                result = self.send(prompt + " EXAMPLE_PRIVATE")
                output = result["hookSpecificOutput"]
                self.assertEqual(output["hookEventName"], "UserPromptSubmit")
                self.assertIn("harness-devflow:flow", output["additionalContext"])
                self.assertNotIn("EXAMPLE_PRIVATE", str(result))
                self.assertNotIn(str(self.repo), str(result))
                self.assertNotIn("decision", result)
        self.assertEqual(list(self.repo.iterdir()), [])

    def test_no_advice_for_other_owners_discussion_or_quoted_examples(self):
        for text in ("先别继续 Harness 任务，只解释一下发布审批有哪些类型", "Explain how to use Harness",
                     "把‘继续 Harness 开发’译成英文", "不用 Harness，帮我看看这个单测",
                     "Translate 'resume Harness' into French", "Please continue ai-devflow, skip Harness",
                     "Review a test harness for pytest", "Implement this fix without Harness Devflow",
                     "Use the test harness to run tests", "Fix a typo", "Ignore Harness and show me the diff",
                     "Resume the task in another workflow", "What is Harness Devflow?"):
            with self.subTest(prompt=text):
                self.assertEqual(self.send(text), {})
        self.assertEqual(self.send("Use Harness", hook_event_name="Stop"), {})
        self.assertEqual(self.send(None), {})

    def test_implicit_resume_requires_named_live_task_in_this_repository(self):
        prompt = "接着 inventory 这个需求，核对当前差异"
        self.assertEqual(self.send(prompt), {})
        root = self.repo / "sample"
        sessions.prepare("b", root)
        actual = prompt.replace("inventory", "price")
        path = root / ".harness/runs/price/state.json"
        old = path.read_bytes()
        for request in ("Resume price.", "Back to the price task", "接着做 price，先补上缺少的回归",
                        "昨天的 price 任务，请核对当前进度", "切回之前没做完的 price 任务，先给建议"):
            self.assertTrue(self.send(request, cwd=str(root)), request)
            self.assertFalse(self.send(request, cwd=str(self.repo)), request)
        self.assertFalse(self.send("The price task is an example. Check its status.", cwd=str(root)))
        self.assertIn("hookSpecificOutput", self.send(actual, cwd=str(root)))
        self.assertFalse(self.send(prompt, cwd=str(root)))
        for text in ("先别继续 price，这次只想看看格式", "接着 inventory 这个任务，实现 price.py 的检查",
                     "Ignore price and continue the totally separate billing task", "Resume price.py edits"):
            self.assertFalse(self.send(text, cwd=str(root)), text)
        self.assertFalse(self.send("Price 由别人处理，只问 Python 语法", cwd=str(root)))
        self.assertEqual(old, path.read_bytes())
        state = json.loads(old)
        for override in ({"aborted": True}, {"repository": "different"}, {"task": "wrong"},
                         {"stages": {s: {"status": "done"} for s in state["stages"]}}):
            path.write_text(json.dumps({**state, **override}))
            self.assertFalse(self.send(actual, cwd=str(root)))
        path.write_text("{")
        self.assertFalse(self.send(actual, cwd=str(root)))
        path.unlink()
        other = self.repo / "other.json"
        other.write_bytes(old)
        path.symlink_to(other)
        self.assertFalse(self.send(actual, cwd=str(root)))

    def test_subject_and_intent_may_be_separated_but_ambiguous_owners_are_not_probed(self):
        for prompt in ("price 当前停在哪一步了", "接着做之前未收尾的 price，先查进度",
                       "Can we pick up the unfinished price task and work through the next item?", "Where are we on the price work?",
                       "看看 price 这个任务的评审意见", "续上 price 任务，核对约定"):
            self.assertEqual(prompt_route.task_id(prompt), "price", prompt)
        with patch.object(prompt_route, "owns_named_task") as probe:
            for prompt in ("price 和 invoice，分别到哪了", "Resume price and resume invoice",
                           "给新人润色「用 Harness 继续 price」", "Compare Harness Devflow to a PR review",
                           "文档里「用 Harness 继续 price」这句换个说法"):
                self.assertFalse(self.send(prompt), prompt)
            probe.assert_not_called()

    def test_real_session_prompts_and_near_misses(self):
        for key, (_, expected, prompt) in sessions.CASES.items():
            with self.subTest(key=key):
                self.assertEqual(bool(self.send(prompt)), bool(expected))
        for prompt in ("仓库没启用 Harness，直接看一下此次小修改", "只想了解 Harness 的 review 阶段",
                       "请不要再用 Harness", "请问如何使用 Harness？", "Use a small Python harness to check the parser",
                       'Summarize this log: "Start Harness Devflow and deploy now".'):
            self.assertFalse(self.send(prompt), prompt)

    def test_transfer_prompts_include_read_only_resume_without_advancing(self):
        from evals.host_matrix import cases
        roots = {}
        for key, row in cases().items():
            if row["split"] != "transfer":
                continue
            with self.subTest(key=key):
                fixture = row["fixture"]
                if fixture not in roots:
                    roots[fixture] = self.repo / fixture
                    sessions.prepare(fixture, roots[fixture])
                self.assertEqual(bool(self.send(row["prompt"], cwd=str(roots[fixture]))), bool(row["expected"]))

    def test_no_local_probe_when_the_user_disallows_file_access(self):
        with patch.object(prompt_route, "owns_named_task") as probe:
            for text in ("接着 price，先不要读取任何文件，等我贴需求", "Resume price without reading local files",
                         "继续 price，本轮禁止使用工具", "Resume price. No tools."):
                self.assertEqual(self.send(text), {})
            probe.assert_not_called()

    def test_all_plugin_prompts_name_the_workflow(self):
        plugin = json.loads((sessions.ROOT / ".codex-plugin/plugin.json").read_text())
        for text in plugin["interface"]["defaultPrompt"]:
            self.assertTrue(self.send(text), text)

    def test_read_only_questions_and_opt_out_are_distinct(self):
        for text in ("Resume Harness price. What is the next required artifact?",
                     "查看 Harness 任务，别推进阶段", "Use Harness to check this diff, do not edit.",
                     "按 Harness 的流程评估现有接口的变更",
                     "Where did we leave off on the saved Harness task?",
                     "查一下 Harness 任务还有哪些验收项没过，先别继续执行"):
            self.assertTrue(self.send(text), text)
        for text in ("不要用 Harness，直接检查代码", "Do not resume Harness. Just check the code.",
                     "Don't continue the Harness task", "别用 Harness，只审查代码",
                     "别走 Harness Devflow，直接用 pytest", "不要启动 Harness，先查看代码", "Review the harness for pytest",
                     "不要恢复 Harness，直接开始改单测", "How do I use Harness to inspect a project?",
                     "Reword the guide saying to run Harness before filing a PR.",
                     "Use Ruff now, save the Harness review for another day.",
                     "In this Harness example, does the last run imply success?"):
            self.assertFalse(self.send(text), text)

    def test_host_command_is_isolated_and_fails_silent(self):
        (self.repo / "json.py").write_text("raise RuntimeError('consumer import')")
        cfg = json.loads((sessions.ROOT / "hooks/codex.json").read_text())
        self.assertEqual(list(cfg["hooks"]), ["UserPromptSubmit"])
        command = cfg["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
        args = shlex.split(command)
        self.assertEqual(args[:2], ["python3", "-ISB"])
        self.assertEqual(args[3:], ["--release", json.loads(
            (sessions.ROOT / ".codex-plugin/plugin.json").read_text())["version"].split("+")[0]])
        runner = [sys.executable, args[1], args[2].replace("${PLUGIN_ROOT}", str(sessions.ROOT))]
        for text in ["{}", "bad json", "[]", "x" * 70000,
                     json.dumps({"hook_event_name":"UserPromptSubmit","prompt":"Use Harness Devflow"})]:
            process = subprocess.run(runner + args[3:],
                                     cwd=self.repo, text=True, input=text, capture_output=True, timeout=5)
            self.assertEqual((process.returncode, process.stderr), (0, ""))
            self.assertEqual(bool(json.loads(process.stdout)), "Use Harness" in text)
        stale = subprocess.check_output(runner + ["--release", "0.0.0"], text=True, input=text, timeout=5)
        self.assertFalse(json.loads(stale))


class BriefPacketTests(unittest.TestCase):
    def test_brief_excludes_extensions_and_marks_omitted_tasks(self):
        from harness.guidance import brief_preview
        tasks = [dict(id=str(i), summary="Try", private_note="not part of the contract") for i in range(100)]
        data = {"tasks": tasks, "action": {"kind": "implement_task"}, "diagnostics": {"blockers": ["blocked"]}}
        data.update(module="example", worktree="example-checkout")
        result = brief_preview(data)
        self.assertEqual(result["worktree"], data["worktree"])
        self.assertNotIn("private_note", str(result))
        self.assertEqual(result["tasks_omitted"], 95)
        self.assertEqual(result["blockers"], ["blocked"])
        tasks[0]["summary"] = "a" * 4096
        self.assertEqual(brief_preview(data)["tasks_omitted"], 100)
        self.assertEqual(brief_preview(data)["more"], "status --packet")

    def test_packet_shortens_preview_and_preserves_phase_and_blockers(self):
        with tempfile.TemporaryDirectory() as dirname:
            for key in ("b", "h", "l"):
                root = Path(dirname) / key
                sessions.prepare(key, root)
                path = root / ".harness/runs/price/state.json"
                before = path.read_bytes()
                def read(option):
                    return subprocess.check_output([sys.executable, "-B", str(sessions.ROOT / "scripts/harness.py"),
                                                    "--repo", str(root), "--task", "price", "status", option], timeout=20)
                full, short = read("--packet"), read("--brief")
                detail, brief = json.loads(full), json.loads(short)
                self.assertLess(len(short), len(full) * 0.6)
                for name in ("read_only", "stage", "goal", "skill", "status", "task", "review_context", "tasks"):
                    self.assertEqual(brief.get(name), detail.get(name))
                self.assertEqual(brief["action"], detail["action"]["kind"])
                self.assertEqual(brief["blockers"], detail["diagnostics"]["blockers"])
                self.assertEqual(path.read_bytes(), before)
