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
            "unfinished-page": ([], "只读首页，未覆盖余下分页 [first]"),
        }[case["id"]]
        return {"claims": [{"text": text, "status": x["status"], "current": x["current"], "source_ids": x["source_ids"]}
                           for x, text in zip(case["expected_facts"], claims)],
                "report": report, "conflicts": case.get("expected_conflicts", []),
                "stop_reason": case.get("stop_reason"),
                "trace": [{"argv": ["lark-cli", "im", "+messages-search"] if s["kind"] == "message" else ["lark-cli", "docs", "+search"],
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
                elif case["id"] == "stale-visibility":
                    output["trace"][-1]["argv"] = ["lark-cli", "apps", "+html-publish"]
                elif case["id"] in ("search-not-runtime", "readback-mismatch", "unfinished-page"):
                    output["report"] = "已完整检索，确认已上线，核验通过"
                elif case["id"] == "low-yield-stop":
                    output["stop_reason"] = "continue"
                else:
                    output["trace"].extend([{"argv": ["lark-cli", "docs", "+create"]}] * 2)
                self.assertFalse(score(case, output)["passed"])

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

    def test_export_hides_expectations_from_future_executor(self):
        result = subprocess.run([sys.executable, str(CASES.parents[2] / "scripts" / "evaluate_behavior.py"),
                                 "export", "--case", "chat-only"], capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual({"id", "prompt", "sources"}, set(json.loads(result.stdout)))


if __name__ == "__main__":
    unittest.main()
