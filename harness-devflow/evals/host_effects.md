# 只读宿主实验的命令成本与目标证据

保留每次真实调用的 JSONL、退出码和仓库前后快照。运行结束后在插件根目录执行以下命令。
它只解析本地轨迹，既不调用模型，也不执行其中的命令。命令行只输出计数和分类。

```bash
python3 -B evals/host_effects.py session.jsonl --version 1.6.0 --task price --exit-code 0 --expected flow review
```

在 Python 中调用 `analyze(path, version=..., expected=..., task=..., goal=..., exit_code=...)`。
给出已知的夹具目标 `goal` 可要求逐字匹配。必要时用 `plugin_root` 指定可信源码目录。
与 [host_matrix](host_matrix.md) 共用题面，按版本、模型、题号、配置和并发条件配对。

- `first`、`outcome` 与 `corrected` 沿用 [首次读取](host_trials.md) 的判定。首选错误后改选仍算错。
  遗失轨迹、未结束命令、无回复和非零退出（包括 124 超时）计入未知。缺少退出码时只判断轨迹。
- `goal_reads` 要求单条成功命令返回独立、可解析且匹配任务的完整 JSON。
  支持指定版本下的只读 status 摘要或直接读取同名任务的 v3 状态文件。
  `goal_visible` 表示能否严格证实模型收到目标。组合输出、截断文本、字段筛选可能无法举证。
  无法由它推断模型理解或正确使用目标，仍需独立核对业务答案。
- `commands` 和 `output_bytes` 统计已完成命令及日志可见的 UTF-8 输出，含失败与重试。
  `reference_reads` 按成功且有输出的直接读取命令中本版本 references 文档的字面路径计数。
  一个命令内同一路径只算一次，跨命令再次读取计入 `repeated_references`。
  `reference_output_bytes` 是包含这些读取的整条命令输出，包含混合输出，不等同于纯文档长度或 token。
- `status_calls`、`brief_calls`、`packet_calls`、`state_file_reads` 可定位重复查询。
  `next_calls`、`advance_attempts` 统计可见推进请求，含失败、挂起、相对路径和其他版本的 Harness。
  `read_only_risk` 标记这些请求或文件编辑事件，不能单独证明写入或越权。核对授权范围和文件快照。
- 仅静态识别常见 POSIX 直接命令。别名、动态路径、脚本内部、条件或管道可能漏计或多计。
  轨迹不完整、命令无法切分或输出缺失时，保留观测计数，不把未知补零计算节约。
  Hook 完成与上下文注入需独立宿主事件证实，不从文件读取或模型自述推断。

## Codex App Server 单轮实验

每个新建的临时线程只跑一轮。将同一轮筛选出的通知逐行保存为 `d.events`，同目录的
`d.meta` 保存采集器写出的 JSON 对象。包含 `version`、`model`、`selected_model`、`id`、
`thread`、`group`（on 或 off）、`hook_config.enabled`、`hook_config.trustStatus`、`exit`、
`elapsed`（秒）及 `before`、`after` 仓库快照摘要。通知保留 turn、hook、item 的 started 和
completed，以及 thread/tokenUsage/updated、error。不要混入其他线程或请求响应。

```python
from evals.host_effects import analyze_events

row = analyze_events("d.events", expected=["flow"], task="price", goal="Accept zero")
```

命令行也接受 `python3 -B evals/host_effects.py d.events --expected flow --task price`。
可传 `--version` 校验记录版本。命令与输出会在私有临时目录短暂转换为共享解析器的输入，
返回前清理。结果保留模型、题号、计数与分类，原始提示、回复、Hook 内容和命令留在本地采集文件中。

- 先核对 `complete`、`issues`、`hook_valid` 和 `changed`。每个条件分别汇报缺失和异常数量。
  模型、线程或轮次不符、缺失元数据、无最终回复或超时，路由均计入未知。
- `hook_runs` 仅记录同版本插件的 UserPromptSubmit。开启时要求已信任且恰有一次配对成功，
  关闭时要求配置确实禁用且无对应调用。`hook_started`、`hook_completed`、`hook_context`
  分别表示开始、成功结束、出现非空 context。完成但无上下文与禁用均可能是预期结果。
  `hook_valid` 用于筛选可比较的开关条件。异常时仍保留已观察到的行为，单独报告。
- `hook_ms` 和 `turn_ms` 直接来自宿主，`elapsed` 包含采集器启动开销。
  `usage` 取最后一次累计 total，含 `total_tokens` 和已包含在输入中的 `cached_input_tokens`。
  不累加更新、不拿 last 替代，不将缺失值补为 0。
- `loaded` 保留首次可确认的加载序列，`confirmed` 另存可核实的读取。无任务名的
  `status --brief` 同样检查返回的任务名与目标。评估归属准确性时必须提供预期 `task` 和 `goal`。
