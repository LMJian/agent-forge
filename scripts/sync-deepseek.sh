#!/usr/bin/env bash
# 把 agent-forge 的 Skill 与规则同步到本机 DeepSeek Harness / Codex 安装位置。
#
#   scripts/sync-deepseek.sh          备份并覆盖本地副本
#   scripts/sync-deepseek.sh --check  只比较差异，不写文件；有差异时退出码 1
#
# 可用环境变量覆盖位置：
#   DSH_HOME                 默认 ~/.dsh（只检查插件链接）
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
SKILLS=(brownfield-recon lark-context-explore server-tech-design)
CHECK=0
if (( $# == 1 )) && [[ "$1" == "--check" ]]; then
  CHECK=1
elif (( $# )); then
  echo "用法：$0 [--check]" >&2
  exit 2
fi

for directory in "$SKILLS_DIR" "$AGENTS_DIR" "$CODEX_HOME_DIR"; do
  [[ "$directory" == /* ]] || { echo "同步目标必须是绝对路径：$directory" >&2; exit 2; }
done

BACKUP_DIR=""
DRIFT=0
CHANGED=()

install_entry() (
  local source="$1" target="$2" backup="$3" parent staging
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
  cp -RP "$source" "$staging/replacement"
  # 仅清理新副本，不改源码和原件备份。
  if [[ -d "$source" ]]; then
    find "$staging/replacement" \( -name __pycache__ -o -name '*.py[co]' -o -name .DS_Store \) \
      -prune -exec rm -rf {} +
  fi
  if [[ -n "$backup" ]]; then
    mkdir -p "$(dirname "$backup")"
    cp -RP "$target" "$backup"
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
  install_entry "$source" "$target" "$backup"
  echo "[更新] ${label} -> ${target}（备份：${backup}）"
  CHANGED+=("$label")
}

echo "仓库：${REPO_ROOT}"
echo "Skill 目录：${SKILLS_DIR}"
echo "用户级规则：${AGENTS_DIR}/AGENTS.md（DSH）、${CODEX_HOME_DIR}/AGENTS.md（Codex）"

for name in "${SKILLS[@]}"; do
  sync_entry "$REPO_ROOT/$name" "$SKILLS_DIR/$name" "$name"
done

sync_entry "$REPO_ROOT/codex-agent-rules/AGENTS.md" "$CODEX_HOME_DIR/AGENTS.md" "codex/AGENTS.md"
# DeepSeek Harness 用户级指令链：$DSH_HOME/AGENTS.md 然后 <agentsHome>/AGENTS.md。
sync_entry "$REPO_ROOT/codex-agent-rules/AGENTS.md" "$AGENTS_DIR/AGENTS.md" "dsh/AGENTS.md"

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
    echo "检查结果：存在差异（运行本脚本不带 --check 可同步副本，DSH 插件链接需在宿主中核对）"
    exit 1
  fi
  echo "检查结果：本地副本与仓库一致"
  exit 0
fi

if (( ${#CHANGED[@]} == 0 )); then
  echo "同步完成：无需更新的副本"
else
  echo "同步完成：已更新 ${#CHANGED[@]} 项"
fi
