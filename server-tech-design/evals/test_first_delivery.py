import unittest

from check_first_delivery import findings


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
