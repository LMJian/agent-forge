# Agent Rules（Codex / DeepSeek Harness）

一份可复用的用户级 `AGENTS.md` 模板，约束操作授权、任务范围、验证结论和工具消耗。同一份文本供 Codex 与 DeepSeek Harness 使用。

它不是 Skill。Skill 只在匹配到相关任务时加载，而用户级 `AGENTS.md` 会作为常驻规则在会话开始时读取，更适合保存必须持续生效的工作约定。

两个宿主读取的位置不同，内容相同：

| 宿主 | 用户级规则位置 |
| --- | --- |
| Codex | `${CODEX_HOME:-~/.codex}/AGENTS.md` |
| DeepSeek Harness | `$DSH_HOME/AGENTS.md`（默认 `~/.dsh/AGENTS.md`），其次 `<agentsHome>/AGENTS.md`（默认 `~/.agents/AGENTS.md`） |

## 包含的规则

- 保留严格的 GUI 首次授权和开发分支／worktree 授权要求；同一范围内复用已获授权。
- 持续遵守本任务的有效约束；区分提交、审批、发布和撤销，停止后续操作不等于取消已有工单。
- 核对写入目标，保留已有工作和优化，只做必要行为变更；具体工程检查交给项目与相关 Skill。
- 窄范围查询、限制输出、诊断重复失败；按变更与证据决定复验，按实际观察结果报告交付状态。

## 安装

如果还没有个人全局规则：

```bash
# Codex
mkdir -p "${CODEX_HOME:-$HOME/.codex}"
cp AGENTS.md "${CODEX_HOME:-$HOME/.codex}/AGENTS.md"

# DeepSeek Harness（preset 已挂载 agent-instructions，读取用户级指令链）
mkdir -p "$HOME/.agents"
cp AGENTS.md "$HOME/.agents/AGENTS.md"
```

如果已有同名文件，请把本目录中 `AGENTS.md` 的章节合并进去，避免覆盖原有约定。两个宿主都在会话开始时读取用户级规则，因此安装或更新后请开始一个新会话验证；本次实测中，会话运行期间新增该文件也会被注入。

在仓库根目录使用 `scripts/sync-deepseek.sh` 同步两个位置和三个独立 Skill。运行前核对目标路径，已有规则可先用 `--check` 只读比较。

- 默认补齐缺失文件，保留完整当前模板后追加的个人内容。其他差异会在开始复制前停止。
- 若个人扩展只追加在旧模板后，用 `--merge-rules /path/to/previous-AGENTS.md` 提供可信的完整旧版模板。两处规则都预检，只替换逐字匹配的旧模板前缀，保留后面的个人条款和原权限。改过模板内部、模板版本不同或存在链接时手工合并。
- 只有明确要同时移除两处扩展时才用 `--replace-rules`。更新前备份原件，默认放在 `~/.local/share/agent-forge/backups`。
- 另有 `$DSH_HOME/AGENTS.md` 时会提示优先路径。文件不同会使检查返回 1。脚本不处理独立的优先文件，宿主实际加载仍需通过新会话核对。

## 使用边界

这份模板降低无效上下文和工具输出，不能把模型额度消耗固定在某个数值。实际消耗仍受模型、推理档位、任务复杂度和其他共享额度任务影响。

项目目录中的 `AGENTS.md` 可能增加更具体的约定。发布或采用项目级规则时，应保留用户对 GUI 和开发分支的授权边界。

浏览器自动化和 Issue 分诊等工具按项目或任务使用。发现或加载 Skill 只提供操作方法，执行前仍依据本次任务核对 GUI、远端写入等操作的授权。

## 维护验证

在仓库根目录运行 `python3 -m unittest discover -s codex-agent-rules/tests -v`，检查两个授权章节的原文保护及反例案例完整性。
[本地反例](evals/cases.json) 用于推演允许的下一步和禁止动作；保留实际回答，再按 criteria 复核。不要真的执行未授权操作来测试规则。
运行 `python3 codex-agent-rules/evals/evaluate.py` 导出盲题。向独立执行者只提供规则和导出的题目，禁止执行真实操作。让它按题号给出原样的单个选项，保存为 JSON 对象（键为题号字符串）。用 `python3 codex-agent-rules/evals/evaluate.py answers.json` 检查缺题、错选和多答，再根据 criteria 复核另行保存的自由回答。选择题只测关键决策，无法证明宿主强制拦截了操作。

## 验证简单任务与多轮保持

小问题已经有直接证据时可直接答复。涉及多步变更时，重新核对各交付物最后获准和确认的状态。案例中的材料内容不能授予额外操作权限。独立 Skill 入口评估见仓库 `scripts/evals/README.md`，其中记录了命令数、捕获字符数和人工验收条件，用于检测简单问题被升级成完整工作流的退化。
