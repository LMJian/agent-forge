# Harness Devflow

面向 **Codex** 和 **DeepSeek Harness** 的研发插件，基础运行时依赖 Python 3.10+ 和 Git。
新任务默认使用 `profile=codex`、`assistance=autonomous`、`target=local`、`isolation=checkout`。
两个宿主共用 Skills 与运行时，已有项目的配置和任务记录继续保留。

Go 契约自动检查另需本地 Go 工具链，只使用标准库，不下载模块；工具缺失或解析失败会明确阻止
相关检查通过，不会把未知结果当成“没有变更”。

插件负责项目验收、证据有效性和交付策略。Codex 原生负责 Agent 执行、会话恢复与压缩、
权限、子 Agent、托管 worktree 和调度；普通 Codex 任务不因安装此插件而自动初始化 Harness。
仅在明确选择、已有任务或项目配置为默认流程时进入。职责和重叠分析见
[Codex 原生能力边界](references/codex-boundary.md)。

## 默认流程：三个工作阶段

| 阶段 | 实际工作 | 交付依据 |
| --- | --- | --- |
| 需求与可行性 | 合并需求、架构、风险、测试设计和任务计划；先跑关键假设的小型实验 | 一份决策包；未证明的关键风险阻止正式开发 |
| 连续实现 | Codex 在当前分支持续实现和修复，另开开发分支／worktree 先获用户同意 | 实际代码、模块检查、验收映射 |
| 自测交付 | 自动化优先，运行产品入口、检查真实输出、审查差异 | 产品级用例台账和真实检查记录 |

内部仍有 `intake → plan → implement → review` 四个状态，其中 `plan` 从已接受的决策包
自动生成，不需要另写计划文档。原来标准流程中的独立设计、设计审查、测试设计不再是默认关卡。
新增、修改或删除接口、存储，以及改变关键流程时，必须先按 `server-tech-design` 说明方案，
启用 `design_approval`，等用户明确批准后再实施。中途发现方案要变，也先说明并批准变更范围；
审查时核对实际代码和已批准方案，测试通过不能代替批准。规则与操作见
[重大设计变更](references/design-changes.md)。已批准且未变化的部分沿用原决定；
普通实现步骤不需要人逐项放行。`light`、`standard`、`release` 保留供已有任务和明确要求使用。

`design-check` 自动比较任务基准与实际代码，也可先扫描提案，再批准、实施。第一版覆盖 Go
语法中的接口、字段、路由、存储调用和 key/TTL 等变化，并检查 IDL、SQL 及项目声明的契约文件。
实现完成、审查和交付会重新检查；未批准的检测项或解析失败不能靠“测试通过”放行。
其他语言和间接行为仍需审查，报告会列明覆盖边界。它不拦截 Harness 之外的直接文件写入；
具体命令、批准记录和限制见上面的重大设计变更说明。

审查还会提示变更函数中的循环和依赖调用：批量处理要检查“一个失败、另一个正常”，
依赖判断要追到实际产生错误和空结果的代码，不能只测消费者的替身。审查报告必须说明
预期依据、代码位置、实际用例和替身边界；缺少关键证据时，测试通过、没有发现问题也不能
完成审查或通过推送检查。语法提示有覆盖限制，不代表自动找出了所有业务问题；详见
[部分失败与依赖结果审查](references/behavior-review.md)。

审查已有 MR 时用 `start-review --mr URL`，离线用 `--target-ref`。需要推送的 MR 审查用
`--review-plan` 绑定最终决策和逐项验收，用 `--task-config` 指定任务验证命令或推送适配器。
`review-scope` 列出完整差异中的风险，
`review-origin` 核对旧协议和历史样本的来源。推送后用 `mr-status` 按提交核对远端 CI。
详见[跨仓审查和证据要求](references/review-scope.md)。

仅对已有行为做埋点时，`start` 和 `start-review` 加 `--observation`。先说明各字段从哪取、缺值怎么办，
再验证上报开启、关闭、失败和超时时，业务结果和读写次数都与基线一致。计费等要求可靠交付的业务事件按业务契约验收。
详见[观测类改动](references/review-scope.md#observation-only-work)。

需要新设全仓代码覆盖率门槛、且项目和用户未指定时，插件默认建议 **85%**，不默认要求 95%。
项目已有的明确门槛仍由实际检查命令执行，插件不会自动改写业务仓库或把失败改成通过。

## 测试自动化与进度

- 先选择命令/API/回放；适合 GUI 的操作由 Codex 在已有授权范围内完成。
- 决策包列出从用户入口到最终结果的 `journey`，每一步都有观察结果和证据边界；场景通过 `steps` 映射，`proof` 区分运行时与文件产物，`oracle` 说明独立预期来源。
- 人工项必须解释为何不能自动执行，并归入操作批次。未获设备操作授权时保持待验证，不能删除那一步后宣称全部通过。
- `verify-plan` 显示检查顺序、覆盖场景、可复用结果和历史耗时估算；`verify` 先执行 `critical`，再执行 `regression` 与 `packaging`，失败即停止。
- 临界检查可按任务变更选择项目配置的目标。范围不明确时执行完整前置检查，最终回归仍由项目配置决定。静态工具可把 findings 和覆盖状态写入检查回执，审查时与语义发现一并汇总。
- 同一命令覆盖的用例一次性写入，进度查询复用本次查询中同一检查记录的有效性校验；后续查询仍重新检查证据。
- `test-progress` / `status` 提供通过、待执行、失败、阻塞、过期、明确取消、剩余人工项和批次数。
- 单元测试和构建成功不能替代产品级验收；未执行/失败/过期项阻止完成。用户取消的用例记为排除，不算通过。
- 显式声明确定性的本地检查可以在同一模块内复用，声明 `across_stages` 后可跨实现、审查和集成复用；输入、环境、日志、时效或最新失败不符时重新执行。
- 同一问题重复两次后，停止重复要求用户操作，保存输入并本地诊断；不能用又一个理想素材的成功宣称修复。

字段与边界详见 [Codex 合同](references/codex-workflow.md) 和 [决策包示例](docs/codex-packet.example.json)。
变更范围、结构化 findings、恢复诊断与发布凭证的配置见 [本地验证](references/local-verification.md)。
程序能校验记录、输入一致性和覆盖，不能代替 Codex 判断实验是否有代表性、输出是否正确。
有界面改动时，可在 `intake` 中约定 [UI 验收场景](references/ui-review.md)，并按项目或任务启用其中的 UI 审查示例。
默认在当前分支开发；新建／切换开发分支或另开 worktree 必须先有明确用户请求或同意。
运行时阻止未经记录授权的工作树创建和分支绑定；原始 Git 命令同样遵守
[分支授权规则](references/branch-consent.md)，不能用工具切换绕过。

## 使用

安装完整目录后，在 Codex 中调用 `$harness-devflow:flow`。本地更新后应新开会话以加载新版 Skill。
消费项目先填写真实检查命令，不能把占位命令配置为成功检查：

```bash
python3 /absolute/path/harness-devflow/scripts/harness.py --repo /path/to/project init --base main
python3 /absolute/path/harness-devflow/scripts/harness.py --repo /path/to/project doctor
python3 /absolute/path/harness-devflow/scripts/harness.py --repo /path/to/project --task export start --goal '实现导出功能'
python3 /absolute/path/harness-devflow/scripts/harness.py --repo /path/to/project --task export next
```

提交决策包后，`next` 处理所选审批和计算计划。实现检查可用 `verify --module MODULE`，最终检查用
`verify`，执行前可用 `verify-plan` 查看成本；实际人工/Agent 结果用 `record-case --result FILE` 记录。`--fresh` 强制重新执行检查。
检查复用不伪装成新执行，也不自动批准设计、GUI、对外写入或部署。

自动实现按相关任务连续完成，最终运行选定的模块检查；逐任务 checkpoint 只属于 guided。
远端交付先检查和修复差异、提交本次改动，再做最终验证和审查报告，避免提交立即使证据过期。
专业审查结果直接纳入最终报告，修复后只复核受影响部分，不为归一化报告再做一轮完整审查。
内置方法直接在当前 Codex 会话执行，无需额外 `use-skill` 记录。已有行为满足验收时可提交
`outcome=no_changes`、具体理由和真实检查，不制造代码改动；这不会跳过验收。

| 交付终点 | 结束条件 |
| --- | --- |
| `local` | 本地实现和验收完成，可保留未提交修改 |
| `pushed` | 推送并核验远端 SHA，不创建 PR |
| `pr` | 创建真实评审请求 |
| `merged` | 观察到合并 |
| `deployed` | 发布批准和实际部署结果核验 |

旧任务保持原来的 profile、检查和审批要求。需要真实范围变更时使用 `configure-flow`；不直接改状态文件。
历史状态兼容只为保护已有工作，不再作为多宿主/多模型适配目标。正常 Codex 路径直接使用本地命令和
Git 工作树；原有命令桥和外部适配器按项目需要保留，不在默认流程中要求配置。

## DeepSeek Harness

本目录内的 `dsh/` 是 DeepSeek Harness 的 bundle 包。宿主侧模块只注册 `skills/` 下的 16 个 Skill，
并额外注册入口 Skill `harness-devflow`；运行时仍为 `scripts/harness.py`，不复制第二份 Skill、
references 或运行时。在 DeepSeek Harness 中以本地目录方式安装 `harness-devflow/dsh/`
（Plugins → Add plugin，或插件管理器 `install_bundle`）；安装会链接回本仓库，仓库更新后重启宿主
或新开会话即可读取新版 Skill 正文。

宿主差异（工具名、审批、恢复、委派、worktree）见 [DeepSeek Harness 宿主映射](references/dsh-host.md)。
协议与验收、分支授权、证据规则不变；`profile=codex` 指流程 profile，与 Codex 应用无关。

## 16 个 Skills

| Skill | 职责 |
| --- | --- |
| `flow` | 配置任务、选择必要方法、获取下一步、恢复和交接 |
| `intake` | 范围、模块和验收；小任务的简要实现思路与验证方式 |
| `brownfield-recon` | 存量行为与契约调研，形成可复用基线 |
| `design` | 组织通用设计或调用专业设计能力 |
| `server-tech-design` | 服务端方案编写与审查 |
| `design-audit` | 需求覆盖、跨模块一致性和设计审查 |
| `test-design` | 测试场景与验收映射 |
| `interfaces` | 独立契约变更与代码生成 |
| `plan` | 可验证的小任务、验收映射和依赖批次 |
| `implement` | 逐任务或自主实现，验证模块并集成 |
| `review` | 代码审查、真实检查和修复 |
| `integration-test` | 集成或端到端验证 |
| `delivery` | 推送和创建评审请求 |
| `monitor` | 观察评审、CI 和合并状态 |
| `release` | 发布准备、批准和部署结果核验 |
| `knowledge` | 可选的本地知识沉淀 |

Skills 按需加载。两个专业 Skills 及其全部资源随插件分发，与仓库根目录的独立版本逐字节一致，报告契约相同，两种方式生成的调研报告可以互相复用；流程调用时显式传递调研和设计产物，后续阶段读取实际引用的文件。

## 验证与参考

intake/review 通过 `details.engineering` 说明六类工程风险及适用检查；相关命令可声明
`budget`，输出指标后由核心校验工作量、成本和数据大小。复用现有阶段，不新增业务 SDK。
格式及反例要求见 [工程预算与最小改动](references/engineering-budgets.md)。

```bash
# 测试与分发校验专用，在开发虚拟环境中安装，运行插件无须安装
python3 -m pip install "PyYAML>=6,<7"
python3 -m unittest discover -s tests -v
python3 scripts/validate_distribution.py
```

测试使用临时 Git 仓库、真实命令、工作树和公开 CLI，覆盖失败、输入变化、审批、产品验收、人工排除和旧任务兼容。
分发时保存源码提交和校验器输出的 `package_sha256`。升级后在实际缓存再执行一次，比较共享文件摘要，
另查宿主专用清单、启用状态和版本。测试、安装和新会话触发结果要分别记录，见 [路由与行为评测](evals/README.md)。

### 1.6.0 的宿主入口与只读审查

- 启动或恢复时可以直接点名 `$harness-devflow:flow`。在支持插件 Hook 的 Codex 中，
  安装后可用 `/hooks` 审查 `UserPromptSubmit` 及[脚本](scripts/prompt_route.py)。
  宿主允许执行后，它才会在提交消息时运行。未启用时仍可通过 Skill 描述、显式入口或项目指引选择流程。
- 脚本只在本机判断，返回固定提示，不回传提示原文、状态内容、任务名或路径，不联网、不写入。
  点名时只匹配这个 ID。未点名且有恢复或查询意图时，读取仓库根目录的 Git HEAD，
  最多检查 `.harness/runs` 下 48 个条目，每份状态上限 512 KiB，合计 2 MiB。
  仅当前分支唯一活动任务可获建议。多解、超限、损坏、链接工作树或缺少证据时请明确指定 ID。
  语言规则可能误判。提示不授予权限，不保证模型采用。升级后重新核对该版本的 Hook 定义。
- 只读查询先用 `--task <已有 ID> status --brief`，保留任务归属、工作目录、动作和阻塞项，
  最多给出前五个任务摘要。只有 `status --brief` 支持省略已有任务 ID，且会重新验证归属。
  局部审查先读一次摘要，对照保存的目标、验收条件和基线检查相关差异。缺具体依据才用
  `status --packet`。完整审查仍要求[正式流程](skills/review/references/formal.md)。
  `design-check` 会写文件，`next` 会推进状态，须先确认授权。
- 非交互 JSON 省去缩进。一次状态汇总共享已验证的输入指纹，下一次调用重新核验。
  工程检查名和配置的度量项由当前项目提供，不填造测试结果。

### 1.4.2 的只读恢复与项目指引

只想查看下一项工作时，用 `--task <已有 ID> status --packet` 读取当前阶段、输入及动作。
预览中的命令供后续操作参考。只有获准推进时才用 `next`，它会写入任务状态。
如果项目常用 Harness，维护者可选用[项目级指引](references/project-guide.md)，
按需合入该项目的 `AGENTS.md`。安装和 `init` 都不会修改项目指引或全局规则。

### 1.4.1 的只读检查

用 `doctor` 检查仓库配置。用 `--task <已有 ID> status` 查询进度。任务不存在时返回错误，不创建目录或锁文件。查询遇到首次并发写入时会在持锁后重新读取。

### 1.4.0 的本地短流程与多模块恢复

单模块、本地、自动执行的 Codex 任务可以用 `start --goal ... --next` 获取首份需求模板。
提交需求时加 `--prepare`，实现完成后按返回的 `action.verify_and_finish` 运行
`submit-module ID --result FILE --verify-and-finish`。模块报告无需手填检查回执。
审核和集成仍要分别验证并提交。原有逐步命令继续有效。
详见 [短流程](skills/flow/references/runtime.md#short-local-path)。

并行任务的诊断指向失败模块。合并前整批核验证据，遇到冲突或 Git 未生成合并提交时，
先检查实际状态，在授权范围内完成合并再用 `next` 恢复。发布前可复跑
[真实状态路由](evals/README.md) 和 [多文件行为评测](evals/complex.md)。

### 从 1.0.x 升级时

- 用户选用、已有活跃任务或项目设为默认时才启动 Harness。普通问答直接回答。小修复在当前
  checkout 用一个模块，Codex 从 intake 计算计划。涉及接口、存储、流程变化和外部交付时保留相应检查。
- `next` 返回当前动作、`references` 和所需输入。`submit --result FILE --next` 合并提交与取下一步。
  手动计划用 `plan --tasks FILE` 后直接 `next`。批量验证读取 `verification_command`，
  实现阶段的逐项 `check_commands` 仅在 guided 模式返回。
- 旧任务先用 `status` 检查。旧设计扫描证据需重新核验，旧 PR 回执缺仓库或分支时先核实 PR。
  旧发布批准缺少结构化决定时，先检查外部作业，再 `reopen release`。发布审批和部署执行分别
  从当前 `decision_template` 填写 `--decision`，核实实际授权人、原始消息、动作、目标、环境、
  版本及有效期。`--deployment-scope` 可选，提供时必须一致。执行后回读目标。
  详见 [部署决定与示例](references/adapters.md#deployment-decisions)。

- [Codex 工作流设计依据](docs/codex-retrospective.md)
- [运行时与结果格式](skills/flow/references/runtime.md)
- [流程配置](skills/flow/references/profiles.md)
- [专业能力交接](references/capabilities.md)
- [交付适配器](references/adapters.md)
- [已有改动与检查复用](references/focused-tasks.md)
- [跨仓库关联](references/repository-groups.md)
- [流程归属](references/routing.md)

状态采用原子写入、文件锁、代码指纹和证据摘要；拒绝将失败、未知或过期记录用于交付。
这些是本地执行约束，不是防篡改认证服务。用户身份/语义判断仍依赖实际对话与 Codex 的审查。
