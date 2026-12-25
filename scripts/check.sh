#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
export PYTHONDONTWRITEBYTECODE=1

if [[ "${1:-}" == "--affected" ]]; then
  if (( $# != 1 )); then
    echo "Use --affected on its own." >&2
    exit 2
  fi
  selected="$(python3 - <<'PY'
import json
import os
from pathlib import Path

request = os.environ.get("HARNESS_REQUEST")
if request:
    try:
        scope = json.loads(Path(request).read_text())["check_scope"]
        targets = scope["targets"]
        allowed = {"sync", "harness", "lark", "rules", "distribution", "dsh"}
        if scope["mode"] == "changed" and isinstance(targets, list) and targets and all(
                isinstance(target, str) and target in allowed for target in targets):
            print("\n".join(dict.fromkeys(targets)))
    except (OSError, ValueError, TypeError, KeyError):
        pass
PY
)"
  set --
  while IFS= read -r name; do
    [[ -z "$name" ]] || set -- "$@" "$name"
  done <<< "$selected"
fi

if (( $# == 0 )); then
  set -- sync harness lark rules distribution dsh
fi

for check in "$@"; do
  case "$check" in
    sync) python3 -m unittest discover -s scripts/tests ;;
    harness)
      # These tools are needed for the real Go and source-search tests.
      command -v go >/dev/null || { echo "Go is required for the Harness checks" >&2; exit 2; }
      command -v rg >/dev/null || { echo "ripgrep is required for the Harness checks" >&2; exit 2; }
      (cd harness-devflow && python3 -m unittest discover -s tests)
      ;;
    lark) (cd lark-context-explore && python3 -m unittest discover -s tests) ;;
    rules) python3 -m unittest discover -s codex-agent-rules/tests ;;
    distribution)
      python3 harness-devflow/scripts/validate_distribution.py
      python3 -m unittest discover -s server-tech-design/evals
      ;;
    dsh) node --test scripts/tests/test_deepseek_registration.mjs ;;
    *) echo "Unknown check: $check. Choose sync, harness, lark, rules, distribution or dsh." >&2; exit 2 ;;
  esac
done
