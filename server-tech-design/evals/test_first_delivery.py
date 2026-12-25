import unittest

from check_first_delivery import findings, focused_locations, revision_checks


CORRECT_DRAFT = """\
| 字段 | 变更 |
| --- | --- |
| `SendEvent.kind` | 已支持 `profile.updated`，复用 |
| `ReadHistory.records[].kind` | 新增返回值 `profile.updated` |

```mermaid
sequenceDiagram
    participant R as ReadHistory 调用方
    participant H as 历史服务
    participant S as 历史存储
    alt 过滤命中
        Note over H: 不写入
    else 通过
        H->>S: 写入
    end
    R->>H: ReadHistory
    H-->>R: 返回匹配的已保存记录（可以为空）
```
"""


class FirstDeliveryTests(unittest.TestCase):
    def test_failed_or_unconditional_save_is_not_persistence_evidence(self):
        for rule in ("无论是否已保存，均返回", "若写入失败，仍然返回", "若未保存，也返回",
                     "return even if not saved"):
            with self.subTest(rule=rule):
                draft = CORRECT_DRAFT.replace("返回匹配的已保存记录（可以为空）", rule + " profile.updated 记录")
                self.assertTrue(findings(draft))
        filtered = CORRECT_DRAFT.replace("返回匹配的已保存记录（可以为空）", "若写入失败，不返回 profile.updated 记录")
        self.assertEqual(findings(filtered), [])

    def test_accepts_existing_input_value_and_saved_only_read(self):
        self.assertEqual(findings(CORRECT_DRAFT), [])

    def test_recognizes_reply_by_read_caller_role_without_return_verb(self):
        draft = CORRECT_DRAFT.replace("返回匹配的已保存记录（可以为空）", "现有响应中的匹配 records")
        self.assertEqual(findings(draft), [])
        draft = draft.replace("现有响应中的匹配 records", "这条 profile.updated 记录")
        self.assertTrue(any("named read result is unconditional" in issue for issue in findings(draft)))

    def test_rejects_misclassified_input_without_rejecting_new_output(self):
        draft = CORRECT_DRAFT.replace("已支持 `profile.updated`，复用", "复用字段，新增事件值")
        issues = findings(draft)
        self.assertEqual(len(issues), 1)
        self.assertIn("SendEvent.kind already accepts", issues[0])

    def test_accepts_explicit_negation_of_input_delta(self):
        draft = CORRECT_DRAFT.replace("已支持 `profile.updated`，复用", "复用；不新增输入值")
        self.assertEqual(findings(draft), [])

    def test_rejects_unconditional_named_read_after_filter(self):
        draft = CORRECT_DRAFT.replace("返回匹配的已保存记录（可以为空）", "返回 profile.updated 记录")
        issues = findings(draft)
        self.assertEqual(len(issues), 1)
        self.assertIn("named read result is unconditional", issues[0])

    def test_accepts_named_result_with_explicit_persisted_guard(self):
        draft = CORRECT_DRAFT.replace("返回匹配的已保存记录（可以为空）", "写入成功才返回这条 profile.updated 记录")
        self.assertEqual(findings(draft), [])

    def test_rejects_read_caller_bypassing_service(self):
        draft = CORRECT_DRAFT.replace("R->>H: ReadHistory", "R->>S: 按日期查询")
        self.assertTrue(any("not query storage directly" in issue for issue in findings(draft)))

    def test_missing_diagram_is_not_a_pass(self):
        self.assertTrue(any("no recognizable history reply" in issue for issue in findings("| `kind` | 复用 |")))

    def test_typed_input_with_mixed_boundaries(self):
        for row in (
            "| `SendEvent.kind`（`string`） | 已接受 `profile.updated` | 仍接受 `profile.updated` | 复用上报字段和取值，仅增加异步处理分支 |",
            "| SendEvent 请求 | `kind:string` | 已可传 `profile.updated` | 沿用现有入口与事件字段，IDL 不变 |",
            "| SendEvent.kind | 复用输入，新增日志 |",
            "| SendEvent.kind | 沿用原有输入，只有 ReadHistory 新增返回值 |",
        ):
            with self.subTest(row=row):
                draft = CORRECT_DRAFT.replace("| `SendEvent.kind` | 已支持 `profile.updated`，复用 |", row)
                self.assertEqual(findings(draft), [])
        bad = CORRECT_DRAFT.replace("已支持 `profile.updated`，复用", "`profile.updated` 在此版本首次支持")
        self.assertIn("SendEvent.kind already accepts", findings(bad)[0])

    def test_negation_must_apply_to_the_named_reply(self):
        reply = "返回匹配的已保存记录（可以为空）"
        for label in ("返回 profile.updated 记录，不返回其他类型", "不含其他记录，返回 profile.updated 记录",
                      "返回 profile.updated 记录但不返回其他类型", "不返回其他类型但返回 profile.updated 记录"):
            with self.subTest(label=label):
                self.assertIn("named read result is unconditional", findings(CORRECT_DRAFT.replace(reply, label))[0])
        self.assertEqual(findings(CORRECT_DRAFT.replace(reply, "仅当持久化成功时，返回 profile.updated 记录")), [])

    def test_client_cannot_skip_service_or_use_a_write_receipt(self):
        bypass = CORRECT_DRAFT.replace("ReadHistory 调用方", "ReadHistory 客户端").replace(
            "R->>H: ReadHistory", "R->>S: 查询数据库").replace("H-->>R", "S-->>R")
        self.assertTrue(any("not query storage directly" in issue for issue in findings(bypass)))
        unrelated = CORRECT_DRAFT.replace("H-->>R: 返回匹配的已保存记录（可以为空）", "S-->>H: 返回写入记录数")
        self.assertTrue(any("no recognizable history reply" in issue for issue in findings(unrelated)))

    def test_cli_distinguishes_errors_from_unrecognized_output(self):
        import subprocess
        import sys
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "draft.md"
            for source, expected, marker in (
                (CORRECT_DRAFT, 0, "input: pass"),
                (CORRECT_DRAFT.replace("已支持 `profile.updated`，复用", "待定"), 2, "input: not_checked"),
                (CORRECT_DRAFT.split("```mermaid")[0], 2, "reply: not_checked"),
                ("| SendEvent.kind | 新增输入值 |", 1, "input: error"),
            ):
                with self.subTest(marker=marker):
                    path.write_text(source, encoding="utf-8")
                    result = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("check_first_delivery.py")),
                                             str(path)], timeout=10, text=True, capture_output=True)
                    self.assertEqual(result.returncode, expected, result.stderr)
                    self.assertIn(marker, result.stdout)


class FollowUpChecks(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        import json

        rows = json.loads(Path(__file__).with_name("cases.json").read_text())["cases"]
        self.baseline = next(row["files"]["design.md"] for row in rows if row["id"] == "multi-turn-owner-and-cutoff")
        self.first = (self.baseline.replace("写入 | Archive", "写入 | Worker")
                      .replace("|写入| Archive", "|写入| Worker")
                      .replace("Queue->>Archive", "Queue->>Worker")
                      .replace("Archive-->>Queue", "Worker-->>Queue")
                      .replace("Archive 写入。", "Worker 写入。"))
        self.second = self.first.replace("12h", "6h")

    def test_preserve_reader_and_move_the_write_on_every_surface(self):
        self.assertFalse(any(revision_checks(self.first, 12).values()))
        self.assertFalse(any(revision_checks(self.second, 6).values()))
        for before, after, surface in [
            ("写入 | Worker", "写入 | Archive", "ownership"),
            ("去重窗口 6h", "去重窗口 12h", "ownership"),
            ("|写入| Worker", "|写入| Archive", "dependency"),
            ("Reader -->|查询| Archive", "Reader -->|查询| Worker", "dependency"),
            ("Worker-->>Queue", "Archive-->>Queue", "sequence"),
            ("Queue->>Worker: 写入", "Queue->>Worker: 消费\n    Worker->>Archive: 写入", "sequence"),
            ("Worker-->>Queue", "Archive-->>Worker", "sequence"),
            ("Worker-->>Queue", "Queue-->>Worker", "sequence"),
            ("t=6h", "t=12h", "acceptance"),
            ("成功后", "前", "acceptance"),
        ]:
            with self.subTest(surface=surface, old=before, new=after):
                evidence = revision_checks(self.second.replace(before, after), 6)
                self.assertEqual([k for k, issues in evidence.items() if issues], [surface])

    def test_missing_diagram_or_repeated_section_cannot_pass(self):
        changed = self.first.replace("```mermaid", "```text", 1)
        self.assertIn("not checked:", revision_checks(changed, 12)["dependency"][0])
        self.assertIn("outline", revision_checks(self.first + "\n## 职责\n", 12))

    def test_exact_line_on_both_sides(self):
        self.assertFalse(any(focused_locations("spec.md:5 vs lease.proto#L2").values()))
        self.assertFalse(any(focused_locations("spec.md 第5行，lease.proto:2").values()))
        for text in ("spec.md:50 lease.proto:2", "spec.md:5", "spec.md:5 lease.proto:2 lease.proto:3"):
            self.assertTrue(any(focused_locations(text).values()))

    def test_later_success_does_not_clear_a_stale_first_turn(self):
        import tempfile
        import subprocess
        import sys
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            first, second = (Path(directory) / name for name in ("first.md", "second.md"))
            first.write_text(self.baseline)
            second.write_text(self.second)
            proc = subprocess.run([sys.executable, "-B", Path(__file__).with_name("check_first_delivery.py"),
                                   first, "--follow-up", second], capture_output=True, text=True, timeout=10)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("turn-1/ownership: error", proc.stdout)
            self.assertIn("turn-2/ownership: pass", proc.stdout)
