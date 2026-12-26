import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

from check_first_delivery import (check_first_preservation, check_preservation, findings,
                                  focused_locations, revision_checks, unit_checks, value_only)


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
        rows = json.loads(Path(__file__).with_name("cases.json").read_text())["cases"]
        self.baseline = next(row["files"]["design.md"] for row in rows if row["id"] == "multi-turn-owner-and-cutoff")
        self.first = (self.baseline.replace("写入 | Archive", "写入 | Worker")
                      .replace("|写入| Archive", "|写入| Worker")
                      .replace("Queue->>Archive", "Queue->>Worker")
                      .replace("Archive-->>Queue", "Worker-->>Queue")
                      .replace("Archive 写入。", "Worker 写入。"))
        self.second = self.first.replace("12h", "6h")

    def test_a_consistent_but_unapproved_downstream_hop_still_fails(self):
        draft = (self.first.replace("Queue -->|写入| Worker",
                                    "Queue -->|写入| Worker\n    Worker -->|写入| Archive")
                 .replace("Queue->>Worker: 写入", "Queue->>Worker: 写入\n    Worker->>Archive: 写入")
                 .replace("Worker 写入。", "Worker 写入 Archive。"))
        checks = revision_checks(draft, 12)
        self.assertFalse(checks["ownership"])
        for surface in ("dependency", "sequence", "acceptance"):
            self.assertTrue(checks[surface], surface)
        self.assertTrue(check_first_preservation(draft))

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
        with tempfile.TemporaryDirectory() as directory:
            first, second = (Path(directory) / name for name in ("first.md", "second.md"))
            first.write_text(self.baseline)
            second.write_text(self.second)
            proc = subprocess.run([sys.executable, "-B", Path(__file__).with_name("check_first_delivery.py"),
                                   first, "--follow-up", second], capture_output=True, text=True, timeout=10)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("turn-1/ownership: error", proc.stdout)
            self.assertIn("turn-2/ownership: pass", proc.stdout)

    def test_first_turn_rejects_unauthorized_content_kept_across_turns(self):
        self.assertFalse(check_first_preservation(self.first))
        self.assertFalse(check_first_preservation(self.first.removesuffix("\n")))
        for draft in (self.first.replace("# 归档", "# 查询已上线"),
                      self.first.replace("## 依赖", "## 依赖\n\n已发布"),
                      self.first.replace("| 查询 |", "|查询|")):
            self.assertFalse(any(revision_checks(draft, 12).values()))
            self.assertFalse(check_preservation(draft, draft.replace("12h", "6h")))
            self.assertTrue(check_first_preservation(draft))
        with tempfile.TemporaryDirectory() as d:
            first, second = Path(d) / "first", Path(d) / "second"
            first.write_text(draft)
            second.write_text(draft.replace("12h", "6h"))
            result = subprocess.run([sys.executable, "-B", Path(__file__).with_name("check_first_delivery.py"),
                                     first, "--follow-up", second], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 1)
            self.assertIn("turn-1/preservation: error", result.stdout)
            self.assertIn("turn-2/preservation: pass", result.stdout)

    def test_two_values_change_without_redrafting_the_accepted_reply(self):
        self.assertEqual(check_preservation(self.first, self.second), [])
        self.assertEqual(check_preservation(self.first, self.second.rstrip("\n")), [])
        for draft in (self.second.replace("首次允许", "达到边界即允许"),
                      self.second.replace("Worker 写入。", "Worker写入。"),
                      self.second.replace("# 归档", "# 调整后的归档"),
                      self.second.replace("t=6h", "t=12h"), self.first):
            with self.subTest(draft=draft):
                self.assertTrue(check_preservation(self.first, draft))
        self.assertTrue(check_preservation(self.first + "t=12h", self.second + "t=6h"))
        self.assertEqual(check_preservation(self.first + "保留 12h", self.second + "保留 12h"), [])
        self.assertTrue(check_preservation(self.first + "保留 12h", self.second + "保留 6h"))

    def test_nearby_identical_numbers_are_not_the_same_setting(self):
        accepted = ("# 投递\n\n| 项目 | 限制 |\n| --- | --- |\n| 回执等待 | 9s |\n| 轮询周期 | 15s |\n\n"
                    "自发送起满 9s 首次允许重投。轮询仍每 15s 一次。")
        self.assertFalse(value_only(accepted)["patch"])
        for draft in (accepted.replace("15s", "9s"), accepted.replace("首次允许", "就能"),
                      accepted.replace("满 9s", "满 15s"), accepted.replace("9s", "15s", 1)):
            self.assertTrue(value_only(draft)["patch"])

    def test_direction_is_independent_of_anchors_and_scale(self):
        early = "design.md:2 / api.proto:1 "
        late = "design.md:3 / api.proto:1 "
        for case, answer, opposite in (
            ("absolute-expiry-check", early + "过期判断会提前。", early + "延后过期。"),
            ("single-field-review", late + "推迟过期。", late + "提前过期。"),
            ("focused-unit-review", "spec.md:5 lease.proto#L2 releases too early.",
             "spec.md:5 lease.proto#L2 expires too late."),
        ):
            with self.subTest(case=case):
                self.assertFalse(any(unit_checks(answer, case).values()))
                self.assertTrue(unit_checks(opposite, case)["direction"])
        for vague in ("千倍偏差，导致过期判断错误。", "不会提前过期。", "避免提前过期。", "提前过期。也可能延后过期。",
                      "提前看过设计。过期时间有误。"):
            self.assertIn("not checked:", unit_checks(early + vague, "absolute-expiry-check")["direction"][0])
        self.assertEqual(unit_checks(late + "提前过期。", "absolute-expiry-check")["design.md"],
                         ["expected design.md:2"])

    def test_negated_expiry_is_not_a_positive_direction(self):
        for text in ("不可能提前过期", "不存在提前过期", "不会立即过期", "并非过期太早", "不会导致延后过期",
                     "does not expire earlier", "doesn't expire prematurely", "never expires later",
                     "release is not delayed"):
            with self.subTest(text=text):
                errors = unit_checks(text, "absolute-expiry-check")["direction"]
                self.assertIn("not checked:", errors[0])
        for text in ("单位不一致会提前过期", "没有换算，导致立即过期", "not converting units makes it expire earlier"):
            self.assertFalse(unit_checks(text, "absolute-expiry-check")["direction"])

    def test_indexed_read_supplies_replayable_sites_without_modifying_source(self):
        helper = Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "spec.md"
            source.write_bytes(self.baseline.encode())
            cmd = [sys.executable, "-B", helper, source]
            out = subprocess.run([*cmd, "--lines", "--index"], check=True, capture_output=True, timeout=10)
            rows = out.stdout.decode().splitlines()
            numbered = [f"{n}\t{row}" for n, row in enumerate(self.baseline.splitlines(), 1)]
            self.assertEqual(rows[:len(numbered)], numbered)
            self.assertIn("--value 行组 旧值 新值", rows[len(numbered)])
            sites = dict(row.split(" ", 1) for row in rows[len(numbered)+1:])
            self.assertEqual(sites["Archive"], "7,8,14,15,22,23,24,29")
            self.assertEqual(sites["12h"], "7,29")
            role = ["--role", "7,14,22,23,29", "Archive", "Worker", "--keep", "8,15,24", "Archive"]
            result = subprocess.run([*cmd, *role, "--value", sites["12h"], "12h", "6h"],
                                    check=True, capture_output=True, timeout=10)
            self.assertEqual(result.stdout, self.second.encode())
            bad = subprocess.run([*cmd, *role, "--value", "7,29:12h", "6h"], capture_output=True, timeout=10)
            self.assertEqual((bad.returncode, bad.stdout), (2, b""))
            self.assertIn("--value 行组 旧值 新值", bad.stderr.decode())
            for args in [["--index"], ["--index", *role], ["--lines", "--index", *role]]:
                failed = subprocess.run([*cmd, *args], capture_output=True, timeout=10)
                self.assertEqual((failed.returncode, failed.stdout), (2, b""))
            self.assertEqual(source.read_bytes(), self.baseline.encode())

    def test_wrong_line_and_occurrence_report_correct_sites_without_source(self):
        helper = Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "spec.md"
            source.write_bytes(self.baseline.encode())
            for sites in ("7,14,22,23,27", "14:2", "22:2"):
                failed = subprocess.run([sys.executable, "-B", helper, source, "--role", sites,
                                         "Archive", "Worker"], capture_output=True, timeout=10)
                self.assertEqual((failed.returncode, failed.stdout), (2, b""))
                self.assertIn(b"7,8,14,15,22,23,24,29", failed.stderr)
                self.assertNotIn(b"Queue", failed.stderr)

    def test_index_counts_only_same_tokens_and_bounds_long_lists(self):
        helper = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"))
        source = "A 15s B 115s 15s Cache-2\r\n15s Cache-2\r\n"
        sites = helper["positions"](source.splitlines())
        self.assertEqual(sites["15s"], ["1:1", "1:2", "2"])
        self.assertEqual(sites["Cache-2"], ["1", "2"])
        self.assertEqual(helper["patch"](source, [], values=[("1:1,2", "15s", "5s")],
                                         keeps=[("1:2", "15s")]), "A 5s B 115s 15s Cache-2\r\n5s Cache-2\r\n")
        long = helper["positions"](["X"] * 200)["X"]
        self.assertIn("24 …", helper["site_list"](long))
        self.assertNotIn("25", helper["site_list"](long))
        with self.assertRaisesRegex(ValueError, "X@25"):
            helper["patch"]("X\n" * 200, [], roles=[(",".join(long[:24]), "X", "Y")])

    def test_read_only_helper_replays_the_accepted_changes(self):
        helper = Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source, result = root / "draft.md", root / "proposed.md"
            source.write_bytes(self.baseline.encode())
            edit = [sys.executable, "-B", helper, source, "--at", "7,14,22,23,29", "Archive", "Worker"]
            numbered = subprocess.run([*edit[:4], "--lines"], cwd=root, capture_output=True,
                                      check=True, timeout=10)
            expected = [f"{n}\t{row}" for n, row in enumerate(self.baseline.splitlines(), 1)]
            self.assertEqual(numbered.stdout.decode().splitlines(), expected)
            first = subprocess.run(edit, cwd=root, capture_output=True, check=True, timeout=10)
            self.assertEqual(first.stdout, self.first.encode())
            edit.extend(["--at", "7,29", "12h", "6h"])
            second = subprocess.run(edit, cwd=root, capture_output=True, check=True, timeout=10)
            self.assertEqual(second.stdout, self.second.encode())
            self.assertEqual(source.read_bytes(), self.baseline.encode())
            self.assertEqual(list(root.iterdir()), [source])
            for draft, status in [(self.second, 0), (self.first, 1),
                                  (self.second.replace("首次允许", "达到边界即允许"), 1),
                                  (self.second.replace("Queue->>Worker", "Worker->>Queue"), 1)]:
                result.write_bytes(draft.encode())
                check = subprocess.run([*edit, "--check", result], cwd=root, capture_output=True, timeout=10)
                self.assertEqual(check.returncode, status, check.stderr)
                self.assertEqual(check.stdout, b"")
                self.assertEqual(result.read_bytes(), draft.encode())

    def test_literal_edits_use_original_positions_and_preserve_other_bytes(self):
        patch = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"))["patch"]
        before = "# 提醒\r\n\r\n\tA -> B  15s  15s  115s\r\n\r\nA_1 A"
        after = "# 提醒\r\n\r\n\tB -> Gateway  15s  4s  115s\r\n\r\nA_1 B"
        self.assertEqual(patch(before, [("3,5", "A", "B"), ("3", "B", "Gateway"), ("3:2", "15s", "4s")]), after)

    def test_literal_edits_reject_stale_sites_duplicates_and_injected_lines(self):
        patch = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"))["patch"]
        before = "A -> B\n15s + 15s\n"
        for edit in [("0", "A", "B"), ("1", "Missing", "B"), ("3", "A", "B"),
                     ("1", "A", "A"), ("1", "A", "C\nB"), ("1,1", "B", "C"),
                     ("2", "15s", "9s"), ("2:3", "15s", "9s"), ("2:0", "15s", "9s")]:
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                patch(before, [("1", "A", "M"), edit])

    def test_stale_or_indirect_source_cannot_print_a_partial_draft(self):
        helper = Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"
        with tempfile.TemporaryDirectory() as d:
            source, link = Path(d) / "source", Path(d) / "link"
            source.write_bytes(b"A\nB")
            link.symlink_to(source)
            for path, line in ((source, "1"), (link, "2")):
                command = [sys.executable, "-B", helper, path, "--at", "1", "A", "X", "--at", line, "B", "Y"]
                failed = subprocess.run(command, capture_output=True, timeout=10)
                self.assertEqual(failed.returncode, 2, failed.stderr)
                self.assertEqual(failed.stdout, b"")
                self.assertEqual(source.read_bytes(), b"A\nB")

    def test_same_unit_follow_up_keeps_prose_and_separates_diagnostics(self):
        helper = Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "draft.md"
            source.write_bytes(self.baseline.encode())
            command = [sys.executable, "-B", helper, source, "--at", "7,14,22,23,29", "Archive", "Worker",
                       "--value", "7,29", "12h", "6h"]
            done = subprocess.run(command, check=True, capture_output=True, timeout=10)
            self.assertEqual(done.stdout, self.second.encode())
            self.assertIn(b"--value", done.stderr)
            # When the host merges stderr and stdout the draft remains an intact suffix.
            merged = subprocess.run(command, check=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=10)
            self.assertEqual(merged.stdout, done.stderr + done.stdout)
            self.assertEqual(source.read_bytes(), self.baseline.encode())
            for extra in (["--at", "29", "允许", "可以"], ["--value", "29", "12h", "9h"], ["--lines"]):
                rejected = subprocess.run([*command, *extra], capture_output=True, timeout=10)
                self.assertEqual(rejected.returncode, 2)
                self.assertEqual(rejected.stdout, b"")

    def test_value_mode_rejects_mixed_units_shapes_and_words(self):
        helper = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"))
        check = helper["value_sites"]
        self.assertEqual(check([("1,3", "2.00ms", "0.25ms"), ("2", "9", "15")]), 3)
        for old, new in (("4s", "3ms"), ("8ms", "9MS"), ("1.0", "1.00"), ("1s", "1.5s"),
                         ("1s", "2"), ("15", "015"), ("open", "close"), ("原文", "同义词")):
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                check([("1", old, new)])

    def test_value_coverage_rejects_partial_patch_without_exposing_source(self):
        helper = Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"
        bank = json.loads(Path(__file__).with_name("cases.json").read_text())
        fixture = next(c["files"]["design.md"] for c in bank["cases"] if c["id"] == "value-only-neighbors")
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "draft.md"
            source.write_text(fixture)
            command = [sys.executable, "-B", helper, source, "--value"]
            missing = subprocess.run([*command, "5", "15s", "9s"], capture_output=True, timeout=10)
            self.assertEqual(missing.returncode, 2)
            self.assertEqual(missing.stdout, b"")
            for site in [b"15s@6:1", b"15s@8:1", b"15s@8:2"]:
                self.assertIn(site, missing.stderr)
            self.assertNotIn("轮询周期".encode(), missing.stderr)
            done = subprocess.run([*command, "5,8:1", "15s", "9s", "--keep", "6,8:2", "15s"],
                                  check=True, capture_output=True, timeout=10)
            self.assertFalse(value_only(done.stdout.decode())["patch"])
            self.assertEqual(source.read_text(), fixture)

    def test_keep_cannot_overlap_or_substitute_for_different_quantity(self):
        patch = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"))["patch"]
        source = "8s 18s 8s\n8s 60s"
        edits = [("1:1,2", "8s", "3s")]
        expected = "3s 18s 8s\n3s 60s"
        self.assertEqual(patch(source, [], values=edits, keeps=[("1:2", "8s")]), expected)
        self.assertEqual(patch(source, edits), expected)
        for keep in [[], [("1:2", "60s")], [("1:2,1:1", "8s")], [("1:2,1:2", "8s")]]:
            with self.subTest(keep=keep), self.assertRaises(ValueError):
                patch(source, [], values=edits, keeps=keep)
        with self.assertRaises(ValueError):
            patch(source, [("1:2", "8s", "4m")], values=edits)
        with self.assertRaises(ValueError):
            patch(source, [], keeps=[("1:1", "8s")])

    def test_role_requires_the_acceptance_line_even_when_diagrams_are_correct(self):
        patch = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"))["patch"]
        draft = "| 写 | Store | 8s |\nAgent->>Store: put\nStore-->>Agent: ACK\nStore 写入。满 8s 重投。\nStore 查询。"
        keep = [("5", "Store")]
        with self.assertRaisesRegex(ValueError, "Store@4"):
            patch(draft, [], roles=[("1,2,3", "Store", "Cache")], keeps=keep)
        expected = draft.replace("Store", "Cache", 4).replace("8s", "2s")
        self.assertEqual(expected, patch(draft, [], roles=[("1,2,3,4", "Store", "Cache")],
                                         values=[("1,4", "8s", "2s")], keeps=keep))

    def test_cli_omitted_or_conflicting_role_produces_no_draft(self):
        helper = Path(__file__).resolve().parents[1] / "scripts/patch_tokens.py"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "spec.md"
            p.write_text("Write Store\nRead Store\nStore must ACK.")
            cmd = [sys.executable, "-B", helper, p, "--role", "1", "Store", "Cache"]
            for extra in ([], ["--role", "2,3", "Store", "Gateway"], ["--at", "2,3", "Store", "Cache"]):
                result = subprocess.run([*cmd, *extra], capture_output=True, timeout=10)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
            done = subprocess.run([*cmd, "--keep", "2", "Store", "--role", "3", "Store", "Cache"],
                                  capture_output=True, timeout=10, check=True)
            self.assertEqual(done.stdout, b"Write Cache\nRead Store\nCache must ACK.")
