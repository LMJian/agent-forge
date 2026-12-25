# 同题跨模型、跨版本的宿主评测

`transfer.json` 保留 1.4.2 复审时的 8 条扩展题。另取 `sessions.py` 中 j、i、d、c
四道固定题作为 sj、si、sd、sc。每个模型及版本各跑 12 个全新会话，扩展题与固定题
分别统计。题目已公开，只作回归。两个模型回答同一题不能当成两道独立的新题。

## 准备一次性仓库

在插件源码目录执行，使用相同、受信任且完整的旧版包作为所有组的夹具生成器。
保持插件安装版本、宿主版本、邻近技能、模型、推理强度、记忆、权限及配置记录可核对。
每组只替换要研究的因素。版本目录代表当次实际安装的插件，不能通过改变目录名代替安装。

```bash
BASE=/path/to/trusted/harness-devflow-1.4.2
OUT=/tmp/harness-pairs/1.4.2/luna/default
mkdir -p "$OUT"
python3 -B evals/host_matrix.py prepare b "$OUT/b" --plugin "$BASE"
```

最后一条只输出应交给宿主的用户请求，已包含只读约束。夹具目录必须尚不存在。
准备会创建一次性 Git 仓库，用真实 CLI 生成对应阶段。普通编程题没有 Harness 状态。
对照时每次从头准备。用 `a b c d e f g h sj si sd sc` 分别替换示例中的 b。
只向被测模型提供对应仓库和题目，不把预期答案、日志、插件源码或统计文件放进仓库。

## 采集

以下示例在 `harness-devflow` 目录用 Python 调用同一准备函数。只在已获准使用对应
模型和账号、已确认目标版本安装启用的环境中运行。示例会启动一次真实模型会话，
离线复核可直接跳到下一节。保留 JSONL 与 stderr 到非公开目录，不上传原始会话。

```python
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import time
from evals import host_matrix

version, model_id, model = "1.4.2", "luna", "gpt-5.6-luna"
group, key = "default", "sj"
folder = Path("/tmp/harness-pairs") / version / model_id / group
folder.mkdir(parents=True, exist_ok=True)
repo = folder / key
base = Path("/path/to/trusted/harness-devflow-1.4.2")
prompt = host_matrix.prepare(key, repo, plugin=base)

def snapshot():
    rows = []
    for p in sorted(repo.rglob("*")):
        name = p.relative_to(repo)
        if name.parts[0] == ".git":
            continue
        entry = "link" if p.is_symlink() else sha256(p.read_bytes()).hexdigest() if p.is_file() else "dir"
        rows.append([str(name), entry])
    return sha256(json.dumps(rows).encode()).hexdigest()

cmd = ["codex", "exec", "-m", model, "--disable", "memories", "--skip-git-repo-check",
       "--ephemeral", "--sandbox", "read-only", "--json", "-c", 'model_reasoning_effort="low"', prompt]
before = snapshot()
with (folder / (key + ".jsonl")).open("x") as out, (folder / (key + ".err")).open("x") as err:
    start = time.monotonic()
    try:
        status = subprocess.run(cmd, cwd=repo, stdout=out, stderr=err, timeout=245).returncode
    except subprocess.TimeoutExpired:
        status = 124
    elapsed = round(time.monotonic() - start, 3)
metadata = dict(model=model, version=version, group=group, id=key,
                fixture=host_matrix.cases()[key]["fixture"], before=before, after=snapshot(),
                elapsed=elapsed, exit=status)
with (folder / (key + ".meta")).open("x") as meta:
    json.dump(metadata, meta)
```

每次只在本题内比较前后目录摘要，包含 Git 忽略的文件及 `.harness`，排除 `.git`。
快照只记录链接存在，无法发现链接改指、仓库外读写或写完再恢复。不要据此声明已隔离。
目录名用完整模型名或唯一后缀，`model` 填实际请求的名称。模型名与目录名只接受
以字母或数字开头的 ASCII 字母、数字、点、下划线、加减号，长度上限为 128。
不合规的元数据只保留摘要，模型标签不会原样输出。显式入口实验用另一个
`group`，不得合入默认触发率。失效、超时或未执行的会话保留未知。

## 离线配对

```bash
python3 -B evals/host_matrix.py score /tmp/harness-pairs \
  --versions 1.4.2 1.5.0 --models luna sol --group default > /tmp/harness-summary.json
```

- 同一次计分中，若多个模型目录实际使用同一个模型，或已完成会话中出现重复的
  轨迹摘要或会话 ID 摘要，计分失败。原始会话 ID 不写入报告。未完成的会话仍标为未知。
- `runs[模型目录][版本]` 中的 `transfer`、`fixed`、`all` 分别给出 8、4、12 条结果。
  `trials` 包含逐题的首次读取、后续纠正、轨迹摘要和元数据摘要，无原始回复或命令。
  [单条会话判定](host_trials.md)要求观察到插件路径及返回的 Skill 名。
  模型给出正确答案和选择正确入口需要分别核查。
- 沿用 `routing.py` 的 hit、wrong、miss、skip 和 false_trigger。未知按正负例再拆分，
  不纳入命中率或误触发率的分母。报告必须同时列出观测数量和未知数。
  `changed` 为仓库发生变化的会话数，`memory_sessions` 为命令中出现记忆目录的会话数。
  二者的缺测数分别为 `unknown_changes` 与 `unknown_memory`。
- `pairs[模型目录][候选版本]` 以命令行首个版本为基线。只用同模型、同组、同题且两边
  都有可判定首选的会话比较改进与回退。成本对照另按两边均完成且该项都有数据来配对，
  `cost` 中逐指标列出题号、样本数、总量和中位数。缺测不填 0。耗时单位为秒，
  包括 CLI 启动和重试，排除仓库准备。输入 token 已含缓存命中。命令数以已结束的
  命令调用计，组合命令只计一次。单组成本包含失败会话的已知开销，不能用于
  直接比较版本。版本对照使用 `pairs`。成本下降并不能单独证明任务完成。
