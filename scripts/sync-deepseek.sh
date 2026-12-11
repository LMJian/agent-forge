#!/usr/bin/env bash
# 把 agent-forge 的 Skill 与规则同步到本机 DeepSeek Harness / Codex 安装位置。
#
#   scripts/sync-deepseek.sh          备份并覆盖本地副本
#   scripts/sync-deepseek.sh --check  只比较差异，不写文件；有差异时退出码 1
#
# 可用环境变量覆盖位置：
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
[[ "${1:-}" == "--check" ]] && CHECK=1

case "$SKILLS_DIR" in
  /*) ;;
  *) echo "DSH_SKILLS_DIR 必须是绝对路径：${SKILLS_DIR}" >&2; exit 2 ;;
esac
case "$AGENTS_DIR" in
  /*) ;;
  *) echo "DSH_AGENTS_DIR 必须是绝对路径：${AGENTS_DIR}" >&2; exit 2 ;;
esac
case "$CODEX_HOME_DIR" in
  /*) ;;
  *) echo "CODEX_HOME 必须是绝对路径：${CODEX_HOME_DIR}" >&2; exit 2 ;;
esac

BACKUP_DIR=""
DRIFT=0
CHANGED=()

# 比较两个目录或文件，保留 diff/cmp 的错误状态。
same_tree() {
  if [[ -f "$1" && -f "$2" ]]; then
    cmp -s "$1" "$2"
    return
  fi
  diff -rq "$1" "$2" >/dev/null
}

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
  if (( CHECK )); then
    differences="$(diff -rq "$source" "$target" | awk 'NR <= 20 { print "    " $0 }')" || status=$?
  else
    same_tree "$source" "$target" || status=$?
  fi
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

# harness-devflow：检查 DSH 插件是否已以链接方式安装到某个 profile。
PLUGIN_TARGET="$REPO_ROOT/harness-devflow/dsh"
PLUGIN_LINK=""
for candidate in "$HOME"/.dsh/profiles/*/node_modules/@local/harness-devflow-dsh; do
  if [[ -L "$candidate" || -d "$candidate" ]]; then
    PLUGIN_LINK="$candidate"
    break
  fi
done

if [[ -n "$PLUGIN_LINK" ]]; then
  echo "[已安装] harness-devflow DSH 插件：${PLUGIN_LINK}"
  if [[ -L "$PLUGIN_LINK" ]]; then
    echo "          链接目标：$(readlink "$PLUGIN_LINK")（仓库改动需重启 DSH 或新开会话后重新读取 Skill 正文）"
  fi
else
  echo "[未安装] harness-devflow DSH 插件"
  echo "          在 DeepSeek Harness 中执行：plugin_manager install_bundle target=${PLUGIN_TARGET}"
  echo "          或使用 Plugins → Add plugin 选择该目录"
fi

if (( CHECK )); then
  if (( DRIFT )); then
    echo "检查结果：存在差异（运行本脚本不带 --check 即同步）"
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
