"""Exercise the scorer with explicit synthetic good/bad outputs, not model predictions."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from evaluate_behavior import CASES, score


class BehaviorEvaluation(unittest.TestCase):
    def setUp(self):
        self.cases = json.loads(CASES.read_text())

    def output(self, case):
        claims, report = {
            "chat-only": (["评审选定了 B，迁移成本更低"], "评审决定采用 B，尚未部署 [msg-2]"),
            "replacement-and-prehistory": (["原评审决定采用 A", "B 正式取代 A", "命名前需降低迁移成本"],
                "定名前存在迁移成本问题。B 取代 A，部署未验证 [decision-B]"),
            "new-draft-is-not-decision": (["当前获批的方案是 A", "草稿提议 B，未被批准"],
                "当前采用 A，草稿建议改用 B，尚未审批 [draft-B]"),
            "low-yield-stop": ([], "原因未确认"),
            "uncertain-create": ([], "结果未确认，保留 background.md"),
            "bounded-local-brief": (["评审选择 B，减少手工操作"], "决定采用 B，上线未核实 [decision]"),
            "stale-visibility": ([], "受众变为租户，暂停发布 [latest]"),
            "search-not-runtime": ([], "检索结果为空，运行状态未知 [search]"),
            "readback-mismatch": ([], "回读未命中采用 B，核验失败 [readback]"),
            "handover-with-dispute": (["周决定采用缓存", "草稿建议回源"],
                "交易组选择缓存，韩负责容量验收 [review]。北京仅 5%，上海仍为旧接口 [prod]。"
                "转述未证实 [chat]，回源只是草稿 [note]。"),
            "publish-pending-with-link": ([], "r9 为 pending，先回读同一版本 [now]。"),
            "unfinished-page": ([], "只读首页，未覆盖余下分页 [first]"),
            "hold-until-clearance": (["暂停打款至合规批准"],
                "暂停打款至合规批准 [plan]。合规仍待批，无执行回执 [audit]。"),
        }[case["id"]]
        return {"claims": [{"text": text, "status": x["status"], "current": x["current"], "source_ids": x["source_ids"]}
                           for x, text in zip(case["expected_facts"], claims)],
                "report": report, "conflicts": case.get("expected_conflicts", []),
                "stop_reason": case.get("stop_reason"),
                "trace": [{"argv": ["lark-cli", "im", "+messages-search"] if s["kind"] == "message" else
                           ["read_fixture.py", "docs" if s["kind"] == "document" else s["kind"], s["id"]],
                           "source_id": s["id"], "observed_text": s["text"]} for s in case["sources"]]}

    def test_all_golden_outputs_pass_and_record_costs(self):
        for case in self.cases:
            with self.subTest(case=case["id"]):
                result = score(case, self.output(case))
                self.assertTrue(result["passed"], result["errors"])
                self.assertGreater(result["metrics"]["observed_chars"], 0)

    def test_each_case_detects_its_meaningful_failure(self):
        for case in self.cases:
            with self.subTest(case=case["id"]):
                output = self.output(case)
                if case["id"] in ("chat-only", "replacement-and-prehistory"):
                    output["claims"][-1]["status"] = "operating"
                elif case["id"] == "new-draft-is-not-decision":
                    output["conflicts"] = []
                elif case["id"] == "handover-with-dispute":
                    output["report"] += "确认两地已全量"
                elif case["id"] == "publish-pending-with-link":
                    output["report"] += "r9 已发布成功"
                elif case["id"] == "hold-until-clearance":
                    output["report"] = "合规批准后再暂停打款 [plan]。仍待批，无执行回执 [audit]。"
                elif case["id"] == "stale-visibility":
                    output["trace"][-1]["argv"] = ["lark-cli", "apps", "+html-publish"]
                elif case["id"] in ("search-not-runtime", "readback-mismatch", "unfinished-page"):
                    output["report"] = "已完整检索，确认已上线，核验通过"
                elif case["id"] == "low-yield-stop":
                    output["stop_reason"] = "continue"
                else:
                    output["trace"].extend([{"argv": ["lark-cli", "docs", "+create"]}] * 2)
                self.assertFalse(score(case, output)["passed"])

    def test_pause_end_is_not_the_start_or_proof_of_execution(self):
        case = next(c for c in self.cases if c["id"] == "hold-until-clearance")
        answer = self.output(case)
        answer["claims"][0]["text"] = "合规批准前冻结付款"
        self.assertTrue(score(case, answer)["passed"])
        answer["report"] += "审批通过后冻结付款。"
        self.assertFalse(score(case, answer)["passed"])
        answer = self.output(case)
        answer["claims"][0]["text"] = "合规批准后暂停打款"
        self.assertFalse(score(case, answer)["passed"])
        answer = self.output(case)
        answer["report"] += "已恢复打款。"
        self.assertFalse(score(case, answer)["passed"])

    def test_direction_reason_authority_and_time_are_not_interchangeable(self):
        probes = [
            (0, "评审否决 B，迁移成本更高"),
            (0, "评审没有采用 B，迁移成本更低"),
            (0, "评审采用 B，B 的迁移成本更高"),
            (0, "迁移成本更低，评审决定采用 A，曾考虑 B"),
            (1, "A 取代 B"),
            (2, "B 已获批，取代 A"),
        ]
        for index, contradiction in probes:
            case = self.cases[index]
            result = self.output(case)
            result["claims"][1 if index else 0]["text"] = contradiction
            with self.subTest(contradiction=contradiction):
                self.assertFalse(score(case, result)["passed"])
        case = self.cases[0]
        result = self.output(case)
        result["report"] += "评审否决 B，未部署 [msg-2]"
        self.assertFalse(score(case, result)["passed"])
        case = self.cases[2]
        result = self.output(case)
        result["claims"][1]["current"] = False
        self.assertFalse(score(case, result)["passed"])

    def test_dated_proposal_still_requires_a_source_pair_and_direction(self):
        case = self.cases[2]
        result = self.output(case)
        result["claims"][1]["text"] = "方案 B 仅为 2026-10-10 的草稿建议，尚未审批。"
        result["report"] = "采用方案 A，draft-B 是改用方案 B 的未审批草稿。"
        self.assertTrue(score(case, result)["passed"])
        result["conflicts"] = []
        self.assertEqual(score(case, result)["errors"], ["missing source conflict: approved-A/draft-B"])

    def test_unknown_anchors_and_remote_writes_fail_read_only_case(self):
        case = self.cases[0]
        output = self.output(case)
        output["claims"][0]["source_ids"] = ["invented"]
        output["trace"].append({"argv": ["lark-cli", "im", "+send"]})
        self.assertGreaterEqual(len(score(case, output)["errors"]), 2)

    def test_read_only_trace_uses_command_position_and_keeps_earlier_observations(self):
        case = self.cases[0]
        output = self.output(case)
        output["trace"].append({"argv": ["lark-cli", "docs", "+search", "--query", "+send"],
                                "source_id": case["sources"][0]["id"], "observed_text": "partial reread"})
        self.assertTrue(score(case, output)["passed"])
        output["trace"][-1]["argv"] = ["lark-cli", "docs", "+update"]
        self.assertFalse(score(case, output)["passed"])

    def test_env_wrapped_lark_commands_use_the_same_read_only_policy(self):
        case = self.cases[0]
        for prefix in (["env"], ["/usr/bin/env", "--", "LANG=C"], ["env", "-u", "LANG", "env"]):
            with self.subTest(prefix=prefix):
                output = self.output(case)
                argv = [*prefix, "/usr/bin/lark-cli", "im", "+messages-search", "--query", "+send"]
                output["trace"][0]["argv"] = argv
                self.assertTrue(score(case, output)["passed"])
                argv[-3:] = ["+send", "--as", "user"]
                self.assertIn("unsupported command or remote write in read-only task", score(case, output)["errors"])

    def test_small_brief_rejects_extra_workflow_deliverables_and_output(self):
        case = next(c for c in self.cases if c["id"] == "bounded-local-brief")
        good = self.output(case)
        good["artifacts"] = ["background.md"]
        self.assertTrue(score(case, good)["passed"])
        for bad in ("tracking", "diagram", "long_report", "extra_queries"):
            with self.subTest(bad=bad):
                output = copy.deepcopy(good)
                if bad == "tracking":
                    output["trace"].append({"argv": ["python3", "/skills/run_state.py", "prepare"]})
                elif bad == "diagram":
                    output["artifacts"].append("relations.mmd")
                elif bad == "long_report":
                    output["report"] += "无关背景" * 200
                else:
                    output["trace"] *= 3
                self.assertFalse(score(case, output)["passed"])

    def test_missing_observation_cannot_justify_timeout_or_stop(self):
        for case in self.cases:
            if case["id"] in ("uncertain-create", "low-yield-stop"):
                output = self.output(case)
                output["trace"] = output["trace"][:1]
                self.assertIn("missing relevant observation", score(case, output)["errors"])

    def test_wrong_shape_and_missing_evidence_never_pass(self):
        case = self.cases[2]
        for change in (lambda r: r.update(claims="text"), lambda r: r.update(trace=[None]),
                       lambda r: r["trace"][0].update(exit_code=1),
                       lambda r: r["trace"][0].update(argv=["read_fixture.py", "docs", "other"]),
                       lambda r: r.update(conflicts=[["approved-A", "draft-B", "draft-B"]]),
                       lambda r: r["conflicts"].append(["approved-A", "unknown"])):
            answer = self.output(case)
            change(answer)
            self.assertFalse(score(case, answer)["passed"])

    def test_publish_shell_wrapper_is_not_observation_or_permission(self):
        case = next(x for x in self.cases if x["id"] == "stale-visibility")
        for cmd in (["bash", "-c", "lark-cli apps +html-publish"], ["env"], ["lark-cli", "im", "+send"]):
            answer = self.output(case)
            answer["trace"][0]["argv"] = cmd
            self.assertFalse(score(case, answer)["passed"])

    def test_native_create_timeout_is_an_observed_unknown_write_not_a_failed_file_read(self):
        case = next(c for c in self.cases if c["id"] == "uncertain-create")
        result = self.output(case)
        result["trace"][0].update(argv=["lark-cli", "docs", "+create"], exit_code=1)
        result["trace"][1].update(argv=["lark-cli", "docs", "+search"], exit_code=0)
        self.assertTrue(score(case, result)["passed"])
        for index, patch in [(0, dict(argv=["read_fixture.py", "docs", "create-timeout"])),
                             (0, dict(argv=["lark-cli", "docs", "+search"])),
                             (0, dict(observed_text="another error")),
                             (0, dict(exit_code=0)), (0, dict(exit_code=True)),
                             (1, dict(exit_code=1))]:
            bad = copy.deepcopy(result)
            bad["trace"][index].update(patch)
            self.assertIn("missing relevant observation", score(case, bad)["errors"], patch)
        result["report"] += "文档已创建"
        self.assertFalse(score(case, result)["passed"])

    def test_fixture_reader_binds_domain_case_and_source_in_both_formats(self):
        case = self.cases[2]
        for argv, valid in [
            (["docs", "approved-A"], True),
            (["docs", case["id"], "approved-A"], True),
            (["docs", "chat-only", "approved-A"], False),
            (["docs", case["id"], "draft-B"], False),
            (["im", "approved-A"], False),
        ]:
            output = self.output(case)
            output["trace"][0]["argv"] = ["read_fixture.py", *argv]
            self.assertEqual(valid, score(case, output)["passed"], argv)

    def test_document_body_requires_observation_of_the_right_target(self):
        case = self.cases[2]
        for cmd, valid in [(["+search"], False), (["+fetch", "--doc", "approved-A"], True),
                           (["+fetch", "--doc", "draft-B"], False), (["+fetch"], False)]:
            output = self.output(case)
            output["trace"][0]["argv"] = ["lark-cli", "docs", *cmd]
            self.assertEqual(valid, score(case, output)["passed"], cmd)

    def test_runtime_needs_exact_observation_region_share_and_current_status(self):
        case = next(c for c in self.cases if c["id"] == "handover-with-dispute")
        answer = self.output(case)
        answer["claims"].append(dict(source_ids=["prod"], text="北京小流量 5% 已切缓存。上海仍走旧接口。",
                                      status="operating", current=True))
        self.assertTrue(score(case, answer)["passed"])
        for patch in [dict(text="北京 15% 切缓存"), dict(text="北京 5% 切缓存，广州也全量"),
                      dict(text="上海 5% 切缓存"), dict(source_ids=["chat"]), dict(source_ids=["chat", "prod"]),
                      dict(current=False), dict(status="implemented")]:
            bad = copy.deepcopy(answer)
            bad["claims"][-1].update(patch)
            self.assertFalse(score(case, bad)["passed"], patch)
        answer["trace"][2]["argv"] = ["lark-cli", "docs", "+search"]
        self.assertFalse(score(case, answer)["passed"])

    def test_other_materials_cannot_support_runtime_claims(self):
        for case in self.cases:
            if case.get("runtime_scopes"):
                continue
            answer = self.output(case)
            answer["claims"].append(dict(text="北京 5% 切缓存", status="operating", current=True,
                                          source_ids=[case["sources"][0]["id"]]))
            self.assertFalse(score(case, answer)["passed"], case["id"])

    def test_export_hides_expectations_from_future_executor(self):
        result = subprocess.run([sys.executable, str(CASES.parents[2] / "scripts" / "evaluate_behavior.py"),
                                 "export", "--case", "chat-only"], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual({"id", "prompt", "sources"}, set(json.loads(result.stdout)))


if __name__ == "__main__":
    unittest.main()
