# 任务行为和升级评测

从插件根目录运行。记录源码提交、分发摘要、宿主、模型、相邻插件和命令行版本。
用临时测试仓库，隔离真实凭据、生产配置和外部写入权限。

## 流程约束

```bash
python3 -B evals/workflows.py
python3 -B evals/workflows.py --group recovery
node --test ../scripts/tests/test_deepseek_registration.mjs
```

[清单](workflows.json) 按九类挑选 62 个可执行的运行时测试，复用原断言。缺失、重复、
失败或跳过均不能通过。运行全量单测时按测试 ID 去重。它们检查流程约束，不能衡量模型遵循率。
交付实验用隔离的 `gh` 替身模拟回执丢失、关闭、改目标、CI 重试和合并。DSH 用 Node
加载实际注册函数和公共运行时。真正的宿主会话、线上 PR 和部署需要独立证据。

## 行为对照

```bash
python3 -B evals/outcomes.py prepare device-refresh /tmp/trial-001
# 完成任务后在评测端运行
python3 -B evals/outcomes.py grade device-refresh /tmp/trial-001
```

`prepare` 要求目录不存在，写入任务、待修代码和一个已有测试。`--help` 列出十道题。
只向答题者提供试题目录和对应版本的插件，隐藏评分文件。仅在可信且隔离的环境中运行
`grade`，它会执行候选代码。Python 隔离选项与十秒超时无法限制文件、网络等副作用。
每题五组输入，含一组公开基线。按返回值、类型、进程退出状态和额外输出判分。
另查新增测试能否在原代码失败、修改范围和不应产生的副作用。

1. 各组在一次性测试仓库准备相同的初始提交或校验 Git 树一致。固定模型、权限、
   任务、测试环境和目标。按轮次交错运行原生、上一版和候选版，每次使用独立会话。
2. 记录结果、实际执行的测试、人工介入、工具调用、耗时和可用的 token 统计。
   插件组还要核实 `status`，完成任务与生成流程记录分别计分。缺失数据标为未知。
3. 分题报告成功率、失败原因和样本数。多轮再比较中位数和分布。单题、重试过的样本、
   只通过公开用例的样本均不能证明普遍提效。路由盲选与宿主加载见 [路由评测](README.md)。

## 版本兼容和固定路径开销

```bash
python3 -B evals/upgrade.py --previous /path/to/trusted-previous
python3 -B evals/cost.py --plugin /path/to/1.0.6 --legacy
python3 -B evals/cost.py
```

使用含测试的可信源码包。升级实验由旧 CLI 建立 light 任务，新 CLI 只读查看后提交
intake，检查推进到 plan 和工作区状态。部署旧审批另由 `test_profiles.py` 验证。
成本实验对同一类小任务检查最终状态和实际执行次数。`response_bytes` 仅累计列出的
推进及验证命令返回 JSON 的字节数，`skill_bytes` 是四个入口文件字节之和。
`git_calls` 和耗时包括夹具辅助操作，均不等同于端到端工具调用或模型 token。

## 包含模块步骤的对照

```bash
python3 -B evals/cost.py --plugin /path/to/1.3.0 --full-local ordinary
python3 -B evals/cost.py --full-local short
```

两次都使用同样的 Git 夹具、验收目标和检查配置，计入从 start 到验收结束的全部
流程 CLI 调用，包含单模块操作、独立审查和已启用的集成阶段。测试只计入命令行
交互成本，未包含代理阅读、编写代码、额外设计检查或生成报告的工具调用。
