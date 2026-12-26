"""A hint is advisory. Only a unique local owner may drive a read-only preview."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from evals import sessions
from harness import ownership
from scripts import prompt_route as route


class OwnershipTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.repo = Path(cls.temp.name).resolve() / "project"
        sessions.prepare("d", cls.repo)
        cls.state = cls.repo / ".harness/runs/price/state.json"
        cls.original = cls.state.read_bytes()

    def tearDown(self):
        if self.state.is_file() and self.state.read_bytes() != self.original:
            self.state.write_bytes(self.original)

    def send(self, text):
        return route.reply(dict(hook_event_name="UserPromptSubmit", cwd=str(self.repo), prompt=text))

    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(sessions.ROOT / "scripts/harness.py"),
                               "--repo", str(self.repo), *args], text=True, capture_output=True, timeout=20)

    def test_unnamed_status_resolves_only_the_unique_live_task(self):
        before = {f: f.read_bytes() for f in self.state.parent.rglob("*") if f.is_file()}
        p = self.cli("status", "--brief")
        self.assertEqual(p.returncode, 0, p.stderr)
        data = json.loads(p.stdout)
        self.assertTrue(data["read_only"])
        self.assertEqual((data["task"], data["stage"]), ("price", "review"))
        self.assertEqual(data["goal"], "Accept zero amounts and keep rejecting negatives.")
        self.assertEqual(data["review_context"]["base_sha"], json.loads(self.original)["base_sha"])
        for action in [("status",), ("status", "--packet"), ("next",), ("advance",), ("--task", "absent", "status", "--brief")]:
            self.assertEqual(self.cli(*action).returncode, 2, action)
        self.assertEqual(before, {f: f.read_bytes() for f in self.state.parent.rglob("*") if f.is_file()})

    def test_known_and_implicit_ownership_give_fixed_grounded_instructions(self):
        for text in ("接着上次没做完的任务，按约定审一下现在的改动", "接着手上 price 这单，看看漏了什么",
                     "Where did we leave off on the price task?", "What remains on our current task?",
                     "前回の作業を再開したいです。保存した要件を確認してください。",
                     "Retomemos la tarea pendiente. ¿Qué criterios de aceptación faltan?"):
            with self.subTest(text=text):
                result = self.send(text)
                message = result["hookSpecificOutput"]["additionalContext"]
                self.assertIn("status --brief", message)
                self.assertIn("harness-devflow:flow", message)
                self.assertNotIn("price", message)
                self.assertNotIn("negatives", message)
                self.assertNotIn(str(self.repo), message)
                self.assertNotIn("decision", result)

    def test_skip_unrelated_or_forbidden_access_before_ownership_lookup(self):
        with patch.object(route, "find_task", side_effect=AssertionError("unnecessary local lookup")):
            for text in ("Can you draft an onboarding note explaining when we use Harness Devflow?",
                         "README 里的 Harness Devflow 和普通 code review 有啥区别？", "什么是 test harness？",
                         "只解释一下 price 的 Python 语法", "Continue the current task but do not read local files.",
                         "接着上次的任务，禁止访问文件", "このタスクは再開しないでください",
                         "继续上次的任务，禁止使用任何本地文件。", "继续上次的任务，不要看任何文件",
                         "Continue the current task, don’t inspect files.", "Resume our current task, no filesystem access.",
                         "继续上次的任务，别扫描目录", "继续上次的任务，仅聊天",
                         "继续上次的任务，不读取任何文件。", "接着上次的任务，不能读取本地文件",
                         "Resume the current task. Do NOT look at local files.", "继续上次的任务，不得查阅本地文件",
                         "聊聊上次的进度。不用翻本地文件。", "Yesterday's progress? No reading local files.",
                         "昨日の作業どこまで？ ファイルを読まずに回答して。", "Antes de seguir, no uses herramientas ni leas archivos.",
                         "No retomes la tarea pendiente", "请把“接着上次的任务”翻译成英文",
                         "Resume the current task in another workflow", "What is the status of my parcel?"):
                self.assertEqual(self.send(text), {}, text)

    def test_wrong_named_owner_cannot_fall_back_to_another_live_task(self):
        for prompt in ("Resume inventory.", "Where did we leave off on the invoice task?",
                       "继续上次的任务 invoice，检查验收标准", "Where did we leave off on the saved task invoice?",
                       "Retomemos la tarea pendiente de invoice", "Continue price task and resume invoice.",
                       "继续上次的任务 invoice_v2，核对进度", "Resume the current task invoice/v3",
                       "继续上次的任务“invoice”，看看进度", 'Resume the current task "invoice".',
                       "前回のタスク「invoice」を再開して。", "Resume price and invoice",
                       "继续 inventory 任务，检查剩余项", "Resume price and resume invoice",
                       "继续上次的任务，改的是 billing.py，别碰当前流程"):
            self.assertFalse(self.send(prompt), prompt)

    def test_budgets_and_unsafe_roots_suppress_implicit_advice(self):
        for attr, limit in (("MAX_ENTRIES", 0), ("MAX_RECORD", 128), ("MAX_BYTES", 128)):
            with patch.object(ownership, attr, limit):
                self.assertFalse(self.send("继续上次的任务"), attr)
        link = self.repo.parent / "alias"
        link.symlink_to(self.repo, target_is_directory=True)
        self.assertIsNone(ownership.find_task(link))
        with patch.object(ownership, "_read", side_effect=OSError):
            self.assertFalse(self.send("继续上次的任务"))

    def test_implicit_matrix_with_real_host_prefix(self):
        from evals import host_matrix
        rows = json.loads((sessions.ROOT / "evals/implicit.json").read_text(encoding="utf-8"))
        self.assertEqual(len({r["id"] for r in rows}), 6)
        for row in rows:
            self.assertEqual(bool(self.send(host_matrix.PREFIX + row["prompt"])), bool(row["expected"]), row["id"])

    def test_checkpoint_cues_need_both_saved_work_and_a_request(self):
        rows = json.loads((sessions.ROOT / "evals/checkpoints.json").read_text(encoding="utf-8"))
        self.assertEqual((len(rows), len({r["lang"] for r in rows})), (24, 4))
        self.assertEqual(sum(row["expected"] for row in rows), 12)
        for row in rows:
            self.assertEqual(bool(self.send(row["prompt"])), row["expected"], row["id"])
        with patch.object(route, "find_task", side_effect=AssertionError("unexpected lookup")):
            for prompt in ("没做完", "pendiente", "No hay facturas pendientes.",
                           "Did you finish your homework yesterday?", "昨日の天気を確認して",
                           "昨天定的旅游计划", "The tests passed yesterday.", "What is a checkpoint?",
                           "昨天的任务先放下，开个新的", "We agreed yesterday to start a new task.",
                           "Sin consultar archivos, ¿qué queda de ayer?", "昨日の作業、ツールは使わずに進めて"):
                self.assertFalse(self.send(prompt), prompt)
        for text in ("Which tests for invoice did we finish at the last checkpoint?",
                     "Ayer dejamos el trabajo sobre invoice. ¿Qué queda por validar?"):
            self.assertFalse(self.send(text), text)

    def test_reject_foreign_stale_aborted_complete_or_invalid_state(self):
        original = json.loads(self.original)
        done = {s: {"status": "done"} for s in original["stages"]}
        for patch_data in ({"task":"rogue"}, {"branch":"other"}, {"git_common_dir":"elsewhere"},
                           {"repository":"/other"}, {"aborted":True}, {"schema_version":4},
                           {"goal":None}, {"goal":{}}, {"goal":"   "}, {"workflow":{"order":[]}},
                           {"stages":done}, {"stages":{}}, {"stages":{"review":{"status":"pending"}}}):
            self.state.write_text(json.dumps({**original, **patch_data}))
            for text in ("接着上次的任务", "Resume price."):
                self.assertFalse(self.send(text), (patch_data, text))
        self.state.write_text("{")
        self.assertFalse(self.send("接着上次的任务"))
        self.assertEqual(self.cli("status", "--brief").returncode, 2)

    def test_ambiguity_and_unreadable_siblings_do_not_guess(self):
        other = self.state.parent.parent / "extra-task"
        other.mkdir()
        self.addCleanup(other.rmdir)
        path = other / "state.json"
        self.addCleanup(path.unlink, missing_ok=True)
        for value in ("{", json.dumps({**json.loads(self.original), "task":other.name})):
            path.write_text(value)
            self.assertFalse(self.send("接着上次的任务"))
            self.assertEqual(self.cli("status", "--brief").returncode, 2)
            self.assertTrue(self.send("Resume price"))
        path.write_text(json.dumps({**json.loads(self.original), "task":other.name, "branch":"other"}))
        self.assertTrue(self.send("接着上次的任务"))
        path.unlink()
        path.symlink_to(self.state)
        self.assertFalse(self.send("接着上次的任务"))
        self.assertEqual(self.cli("status", "--brief").returncode, 2)
