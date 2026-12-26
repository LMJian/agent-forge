#!/usr/bin/env bash
# 把 agent-forge 的 Skill 与规则同步到本机 DeepSeek Harness / Codex 安装位置。
#
#   scripts/sync-deepseek.sh          更新 Skill，保留个人规则，冲突时停止
#   scripts/sync-deepseek.sh --check  只比较差异，不写文件；有差异时退出码 1
#
# 可用环境变量覆盖位置：
#   DSH_HOME                 默认 ~/.dsh（检查优先规则与插件链接）
#   DSH_SKILLS_DIR           默认 ~/.agents/skills
#   DSH_AGENTS_DIR           默认 ~/.agents（其 AGENTS.md 是 DSH 用户级指令链）
#   CODEX_HOME               默认 ~/.codex
#   AGENT_FORGE_BACKUP_DIR   默认 ~/.local/share/agent-forge/backups
#
# harness-devflow 的 DSH 插件以本地链接方式安装，仓库即生效源，无需复制；
# 脚本只检查安装状态，并提示需要重启或新开会话才会重新读取 Skill 正文。
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILLS_DIR="${DSH_SKILLS_DIR:-$HOME/.agents/skills}"
AGENTS_DIR="${DSH_AGENTS_DIR:-$HOME/.agents}"
CODEX_HOME_DIR="${CODEX_HOME:-$HOME/.codex}"
BACKUP_ROOT="${AGENT_FORGE_BACKUP_DIR:-$HOME/.local/share/agent-forge/backups}"
SKILLS=(brownfield-recon lark-context-explore server-tech-design skill-plugin-review)
CHECK=0
RULE_MODE=safe
RULE_BASE=""
case "$#:${1:-}" in
  0:) ;;
  1:--check) CHECK=1 ;;
  1:--replace-rules) RULE_MODE=replace ;;
  2:--merge-rules) RULE_MODE=merge; RULE_BASE=$2 ;;
  *) echo "用法：$0 [--check | --merge-rules OLD_TEMPLATE | --replace-rules]" >&2; exit 2 ;;
esac

for directory in "$BACKUP_ROOT" "${DSH_HOME:-$HOME/.dsh}" "$SKILLS_DIR" "$AGENTS_DIR" "$CODEX_HOME_DIR"; do
  [[ "$directory" == /* ]] || { echo "同步目标必须是绝对路径：$directory" >&2; exit 2; }
done

BACKUP_DIR=""
DRIFT=0
CHANGED=()

install_entry() (
  local source="$1" target="$2" backup="$3" parent staging original="${4:-}"
  parent="$(dirname "$target")"
  mkdir -p "$parent"
  staging="$(mktemp -d "$parent/.agent-forge-sync.XXXXXX")"

  cleanup() {
    local status=$?
    if (( status )) && [[ -e "$staging/original" || -L "$staging/original" ]]; then
      if [[ -e "$target" || -L "$target" ]] || ! mv "$staging/original" "$target"; then
        echo "无法恢复 ${target}，原件位于 ${staging}/original" >&2
        return "$status"
      fi
    fi
    rm -rf "$staging"
  }

  trap cleanup EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM
  if [[ -n "$original" ]]; then
    cp -pP "$source" "$staging/replacement"
  else
    cp -RP "$source" "$staging/replacement"
  fi
  # 仅清理新副本，不改源码和原件备份。
  if [[ -d "$source" ]]; then
    find "$staging/replacement" \( -name __pycache__ -o -name '*.py[co]' -o -name .DS_Store \) \
      -prune -exec rm -rf {} +
  fi
  if [[ -n "$backup" ]]; then
    mkdir -p "$(dirname "$backup")"
    cp -RP "$target" "$backup"
    if [[ -n "$original" ]] && { [[ -L "$target" ]] || ! cmp -s "$original" "$target"; }; then
      echo "准备期间规则文件已修改，保留原件：$target" >&2
      exit 2
    fi
    mv "$target" "$staging/original"
  fi
  if [[ -e "$target" || -L "$target" ]]; then
    echo "同步期间目标出现，请核对 ${target}" >&2
    exit 2
  fi
  mv "$staging/replacement" "$target"
)

sync_entry() {
  local source="$1" target="$2" label="$3" status=0 differences backup
  if [[ ! -e "$target" && ! -L "$target" ]]; then
    if (( CHECK )); then
      echo "[缺失] ${label} -> ${target}"
      DRIFT=1
      return
    fi
    install_entry "$source" "$target" ""
    echo "[新增] ${label} -> ${target}"
    CHANGED+=("$label")
    return
  fi
  differences="$(diff -rq -x __pycache__ -x '*.py[co]' -x .DS_Store "$source" "$target" |
    awk 'NR <= 20 { print "    " $0 }')" || status=$?
  if (( status == 0 )); then
    echo "[一致] ${label}"
    return
  fi
  if (( status != 1 )); then
    echo "比较失败：${label} -> ${target}（退出码 ${status}）" >&2
    return "$status"
  fi
  if (( CHECK )); then
    echo "[差异] ${label} -> ${target}"
    if [[ -n "$differences" ]]; then
      printf '%s\n' "$differences"
    fi
    DRIFT=1
    return
  fi
  if [[ -z "$BACKUP_DIR" ]]; then
    mkdir -p "$BACKUP_ROOT"
    BACKUP_DIR="$(mktemp -d "$BACKUP_ROOT/$(date +%Y%m%d-%H%M%S).XXXXXX")"
  fi
  backup="$BACKUP_DIR/$label"
  install_entry "$source" "$target" "$backup" "${4:-}"
  echo "[更新] ${label} -> ${target}（备份：${backup}）"
  CHANGED+=("$label")
}

echo "仓库：${REPO_ROOT}"
echo "Skill 目录：${SKILLS_DIR}"
echo "用户级规则：${AGENTS_DIR}/AGENTS.md（DSH）、${CODEX_HOME_DIR}/AGENTS.md（Codex）"

# 两个目标都先做冲突检查，不能因发现得太晚而先替换另一个目标。
RULE_TMP=""
if (( ! CHECK )); then
  RULE_TMP="$(mktemp -d)"
  trap 'status=$?; rm -rf "$RULE_TMP"; exit "$status"' EXIT
fi
rule_plan() {
  python3 -B - "$REPO_ROOT/codex-agent-rules/AGENTS.md" "$RULE_MODE" "$RULE_BASE" "$RULE_TMP" "$@" <<'PYTHON'
from pathlib import Path
import stat
import sys

source, mode, old, tmp, label, path = sys.argv[1:]
target = Path(path)
if target.is_symlink() or (target.exists() and not target.is_file()):
    sys.exit(f"规则路径非普通文件，需手工核对：{target}")
if mode == "merge":
    template = Path(old)
    if not template.is_file() or (target.exists() and template.samefile(target)):
        sys.exit(f"请提供独立保存的原模板，不能使用生效文件：{target}")
if not target.exists():
    print("missing")
    sys.exit()
base = Path(source).read_bytes()
current = target.read_bytes()
if current == base:
    print("current")
    sys.exit()
if current.startswith(base) and mode != "replace":
    print("extended")
    sys.exit()
if not tmp:
    print("changed")
    sys.exit()
if mode == "safe":
    sys.exit(f"个人规则存在差异，未覆盖 {target}。请手动合并，或用 --merge-rules 指定原模板。")
if mode == "merge":
    previous = Path(old).read_bytes()
    if (not previous.startswith(b"# Personal execution rules\n") or not previous.endswith(b"\n")
            or not current.startswith(previous) or previous.count(b"\n## ") < 4):
        sys.exit(f"原模板与规则不匹配，请手工合并：{target}")
    base += current[len(previous):]
candidate = Path(tmp) / label
candidate.write_bytes(base)
candidate.chmod(stat.S_IMODE(target.stat().st_mode) & 0o777)
candidate.with_suffix(".before").write_bytes(current)
print("update")
PYTHON
}

codex_plan="$(rule_plan codex "$CODEX_HOME_DIR/AGENTS.md")"
if [[ "$CODEX_HOME_DIR" == "$AGENTS_DIR" || "$CODEX_HOME_DIR" -ef "$AGENTS_DIR" ]]; then
  dsh_plan=shared
else
  dsh_plan="$(rule_plan dsh "$AGENTS_DIR/AGENTS.md")"
fi
priority="${DSH_HOME:-$HOME/.dsh}/AGENTS.md"
if [[ -e "$priority" || -L "$priority" ]] && [[ ! "$priority" -ef "$AGENTS_DIR/AGENTS.md" && ! "$priority" -ef "$CODEX_HOME_DIR/AGENTS.md" ]]; then
  echo "[优先规则] ${priority}，需在 DSH 新会话核对实际加载"
  if [[ ! -f "$priority" ]] || ! cmp -s "$priority" "$REPO_ROOT/codex-agent-rules/AGENTS.md"; then
    echo "[差异] DSH 优先规则可能影响指令，未修改该路径"
    DRIFT=1
  fi
fi

sync_rules() {
  local plan="$1" label="$2" target="$3"
  case "$plan" in
    shared) echo "[共用] $target" ;;
    current) echo "[一致] $label/AGENTS.md" ;;
    extended) echo "[保留个人扩展] ${target}（模板一致）" ;;
    changed) echo "[差异] ${target}（请先核对个人规则）"; DRIFT=1 ;;
    missing)
      if [[ -e "$target" || -L "$target" ]]; then
        echo "目标已出现：$target" >&2
        return 2
      fi
      sync_entry "$REPO_ROOT/codex-agent-rules/AGENTS.md" "$target" "$label/AGENTS.md" ;;
    update) sync_entry "$RULE_TMP/$label" "$target" "$label/AGENTS.md" "$RULE_TMP/$label.before" ;;
    *) return 2 ;;
  esac
}

for name in "${SKILLS[@]}"; do
  sync_entry "$REPO_ROOT/$name" "$SKILLS_DIR/$name" "$name"
done
sync_rules "$codex_plan" codex "$CODEX_HOME_DIR/AGENTS.md"
sync_rules "$dsh_plan" dsh "$AGENTS_DIR/AGENTS.md"

# 各 profile 独立安装。断链或链接到其他 checkout 都不会加载当前仓库改动。
PLUGIN_TARGET="$REPO_ROOT/harness-devflow/dsh"
PLUGIN_FOUND=0
for candidate in "${DSH_HOME:-$HOME/.dsh}"/profiles/*/node_modules/@local/harness-devflow-dsh; do
  [[ -L "$candidate" || -e "$candidate" ]] || continue
  PLUGIN_FOUND=1
  if [[ "$candidate" -ef "$PLUGIN_TARGET" ]]; then
    echo "[已安装] harness-devflow DSH 插件：${candidate}"
    echo "          链接目标：${PLUGIN_TARGET}（仓库改动需重启 DSH 或新开会话后重新读取 Skill 正文）"
  else
    echo "[链接异常] ${candidate} 未指向当前仓库，请在对应 DSH profile 中核对安装目录 ${PLUGIN_TARGET}"
    DRIFT=1
  fi
done

if (( ! PLUGIN_FOUND )); then
  echo "[未安装] harness-devflow DSH 插件"
  echo "          在 DeepSeek Harness 中执行：plugin_manager install_bundle target=${PLUGIN_TARGET}"
  echo "          或使用 Plugins → Add plugin 选择该目录"
fi

if (( CHECK )); then
  if (( DRIFT )); then
    echo "检查结果：存在差异，请区分个人规则、优先路径和插件链接"
    exit 1
  fi
  echo "检查结果：模板及 Skill 一致，宿主实际加载需另行验证"
  exit 0
fi

if (( ${#CHANGED[@]} == 0 )); then
  echo "同步完成：无需更新的副本"
else
  echo "同步完成：已更新 ${#CHANGED[@]} 项"
fi
