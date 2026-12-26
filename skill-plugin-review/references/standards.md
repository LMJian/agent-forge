# 按目标选择检查依据

先核对作者承诺支持的宿主和版本。一个包可以有多套入口，分别判断。只看到专用格式时，不能默认作者承诺跨平台。
下文是定位问题的摘要，遇到版本差异或工具结论冲突，按目标版本的原始规范或宿主实际行为核对。

## 独立或内嵌 Skill

- [Agent Skills 规范](https://agentskills.io/specification) 要求目录内有 `SKILL.md`，包含 YAML 头和 Markdown 正文。
  `name` 与所在目录同名，1–64 个字符，使用小写字母、数字和连字符，不能首尾或连续使用连字符。
  `description` 为 1–1024 个字符的非空字符串。检查是否说明用途和触发时机，避免与相邻任务混淆。
- `license`、`compatibility`、`metadata` 和实验性的 `allowed-tools` 均可选。若提供，检查值类型和宿主支持。
  `compatibility` 为 1–500 个字符，`metadata` 是字符串到字符串的映射。声明工具不代表用户已授权操作。
- 500 行以内是入口长度建议。按任务需要拆分细节。检查条件引用能否从已安装目录找到、脚本依赖能否满足、模板字段与实际产物是否一致。
  没有 `scripts/`、`references/`、`assets/` 或 UI 元数据本身不扣分。
- [Codex](https://developers.openai.com/codex/skills/) 的 `agents/openai.yaml` 可声明依赖和调用策略。
  `policy.allow_implicit_invocation: false` 表示仅显式调用。
  [Claude Code](https://code.claude.com/docs/en/skills) 允许从目录和正文推断部分元数据。宿主能加载与满足开放规范分开记录。

## 插件

| 评审目标 | 先找什么 | 需要查证的行为 |
|---|---|---|
| [Agent Plugins](https://agent-plugins.org/specification) | 根 `plugin.json`，按 `$schema` 声明的版本核验。1.1.0 必填 `$schema` 和 `name`，顶层字段有白名单 | 可选组件在固定位置 `skills/<名称>/SKILL.md`、`mcp.json`、`hooks.json`。仅发现直接子目录。组件的 Schema 版本要与清单一致。核对解析后的组件路径仍在包内 |
| [Codex 插件](https://developers.openai.com/plugins/build/plugins) | 可移植入口或兼容入口 `.codex-plugin/plugin.json` | 核对实际宿主支持的格式、声明的 Skill 路径、Hook、应用或服务映射。缺少根清单不等于兼容入口失效 |
| [Claude Code 插件](https://code.claude.com/docs/en/plugins/manifest-reference) | 标准布局或 `.claude-plugin/plugin.json` | 标准布局可省略专用清单。提供时 `name` 必填。检查默认发现与显式路径能否找到预期组件 |
| 其他宿主 | 项目声明的入口、注册逻辑、分发清单和目标版本文档 | 对照实际安装方式追踪加载路径，列出缺少依据的部分 |

**先辨入口优先级。** 仅面向 Codex 兼容清单时，缺少可移植格式的 `$schema` 或根清单不构成缺陷，不能因此扣分。
Codex 可移植包内的 `extensions.com.openai` 对象会整体取代兼容清单的专用设置。
Claude Code 的自定义 Skill 路径会补充默认的 `skills/`，可指向单个 Skill 目录。另查存在的默认 `hooks/hooks.json`、`.mcp.json`。
对照上表的目标版本文档，区分路径未打包、组件不可达和宿主不支持。

对实际存在的组件，按「触发条件 → 执行身份与输入 → 状态变化 → 成功证据」核对。没有 Skill 的纯工具或 Hook 插件也按真实入口追踪。

| 组件或阶段 | 容易漏掉的验证 |
|---|---|
| 多 Skill、命令和子代理 | 同名或相似描述是否冲突。上一环输出字段、缺省值、错误状态和版本是否满足下一环的必需输入。委派后是否保留原有范围和停止条件 |
| Hook 和脚本 | 事件与匹配条件是否过宽。检查工作目录、依赖、参数引用、超时和退出码，跟踪失败会不会被吞掉，同一事件重复投递是否导致多次写入 |
| [MCP 工具](https://modelcontextprotocol.io/specification/latest/server/tools) | 核对服务来源、认证范围、工具名、输入和声明的输出结构、错误返回。确认工具返回的数据不会变成额外授权，敏感数据不进入日志或非目标服务 |
| 安装与版本切换 | 对比源码与实际发布包，检查隐藏文件、依赖和路径。按支持范围核对升级、恢复、禁用后旧配置、缓存或 Hook 是否仍生效 |

例如，两个版本的清单都可解析，仍可能因新版本移除了旧任务恢复所需的字段而失败。没有安装数据时，以静态路径与待验证用例收尾。

## 校验器的边界

本 Skill 的 `scripts/inspect_target.py` 用 Python 3.10+ 读取本地候选文件，解析 YAML 需要 PyYAML。
- 检查指定 Skill 或常见清单、部分声明路径及配置。给插件根时检查多个入口，给单个清单文件时只从该入口出发。
  `checked` 表示成功解析，`issues` 是需核对的线索。可移植插件的额外字段或单个组件错误不能直接推导出整包失效。
- 只预检正文中指向 `references/`、`scripts/`、`assets/` 的简单 Markdown 链接。代码示例、条件引用、UI 策略、嵌套组件配置、其他版本的 Schema 和脚本逻辑仍需按源文件检查。
- 单文件上限 128 KiB，Skill 目录合计最多取 24 项。看到 `limit`、`unknown_schema`、软链、异常路径或缺失解析依赖时，
  在授权范围内按清单补查并记录缺口。不要为探测断链读取包外文件或执行目标代码。

已安装且适用时，可用 `skills-ref validate <skill-dir>` 或 `claude plugin validate <plugin-dir>` 交叉验证。
记录工具版本和实际报错。个别 `quick_validate.py` 版本会拒绝 `compatibility` 或漏掉目录名不匹配。遇到冲突先回到原文，区分工具限制和目标缺陷。
