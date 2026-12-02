#!/usr/bin/env bash
# Install crossborder-product-selection skill for AI coding agents.
# Usage:
#   ./install.sh --target claude|codex|agents|cursor|all [--mode symlink|copy] [--project <repo_dir>]
set -euo pipefail

SKILL_NAME="crossborder-product-selection"
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET="all"
MODE="copy"
PROJECT_DIR=""

usage() {
  cat <<EOF
Usage: $0 [options]

Options:
  --target <name>     Target agent(s): claude, codex, agents, cursor, all (default: all)
  --mode <mode>       Install mode: copy (default) or symlink
  --project <dir>     Install as project-level skill inside <dir> instead of user home
  -h, --help          Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --target)
      if [[ $# -ge 2 ]] && [[ -n "$2" ]]; then
        TARGET="$2"; shift 2
      else
        echo "Error: --target requires a value (claude|codex|agents|cursor|all)." >&2
        usage >&2
        exit 1
      fi
      ;;
    --mode)
      if [[ $# -ge 2 ]] && [[ -n "$2" ]]; then
        MODE="$2"; shift 2
      else
        echo "Error: --mode requires a value (copy|symlink)." >&2
        usage >&2
        exit 1
      fi
      ;;
    --project)
      if [[ $# -ge 2 ]] && [[ -n "$2" ]]; then
        PROJECT_DIR="$2"; shift 2
      else
        echo "Error: --project requires a directory path." >&2
        usage >&2
        exit 1
      fi
      ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

install_to() {
  local dest="$1"
  local src_real dest_real bak
  src_real=$(cd "$SRC_DIR" && pwd -P)
  if [[ -e "$dest" ]]; then
    dest_real=$(cd "$dest" 2>/dev/null && pwd -P || true)
    if [[ -n "$dest_real" && "$dest_real" == "$src_real" ]]; then
      echo "[SKIP] $dest 就是本仓库"
      return 0
    fi
  fi
  mkdir -p "$(dirname "$dest")"
  if [[ -L "$dest" ]]; then
    rm -f "$dest"
  elif [[ -d "$dest" ]]; then
    bak="$dest.bak-$(date +%s)"
    mv "$dest" "$bak"
    echo "[INFO] Backed up existing directory -> $bak"
  elif [[ -e "$dest" ]]; then
    bak="$dest.bak-$(date +%s)"
    mv "$dest" "$bak"
    echo "[INFO] Backed up existing file -> $bak"
  fi
  if [[ "$MODE" == "symlink" ]]; then
    ln -s "$SRC_DIR" "$dest"
    echo "[OK] Linked $dest -> $SRC_DIR"
  else
    mkdir -p "$dest"
    for item in SKILL.md README.md LICENSE requirements.txt references scripts examples; do
      if [[ -e "$SRC_DIR/$item" ]]; then
        cp -R "$SRC_DIR/$item" "$dest/$item"
      fi
    done
    find "$dest" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
    find "$dest" -name '.DS_Store' -delete 2>/dev/null || true
    echo "[OK] Installed $SKILL_NAME -> $dest"
  fi
}

install_cursor_rule() {
  local base="$1"
  local rule_dir="$base/.cursor/rules"
  mkdir -p "$rule_dir"
  cat > "$rule_dir/${SKILL_NAME}.mdc" <<EOF
---
description: Cross-border e-commerce trend-driven product selection workflow (2-layer funnel + 3-line scoring + boom forecasting + settlement).
globs:
alwaysApply: false
---

Follow the full workflow and commands in \`.agents/skills/${SKILL_NAME}/SKILL.md\`.
EOF
  echo "[OK] Wrote Cursor rule -> $rule_dir/${SKILL_NAME}.mdc"
}

if [[ -n "$PROJECT_DIR" ]]; then
  if [[ ! -d "$PROJECT_DIR" ]]; then
    echo "Error: --project directory does not exist: $PROJECT_DIR" >&2
    exit 1
  fi
  PROJECT_DIR="$(cd "$PROJECT_DIR" && pwd)"
  case "$TARGET" in
    claude) install_to "$PROJECT_DIR/.claude/skills/$SKILL_NAME" ;;
    codex|agents) install_to "$PROJECT_DIR/.agents/skills/$SKILL_NAME" ;;
    cursor)
      install_to "$PROJECT_DIR/.agents/skills/$SKILL_NAME"
      install_cursor_rule "$PROJECT_DIR"
      ;;
    all)
      install_to "$PROJECT_DIR/.claude/skills/$SKILL_NAME"
      install_to "$PROJECT_DIR/.agents/skills/$SKILL_NAME"
      install_cursor_rule "$PROJECT_DIR"
      ;;
    *) echo "Invalid target: $TARGET" >&2; exit 1 ;;
  esac
else
  case "$TARGET" in
    claude) install_to "$HOME/.claude/skills/$SKILL_NAME" ;;
    codex)
      install_to "$HOME/.agents/skills/$SKILL_NAME"
      install_to "$HOME/.codex/skills/$SKILL_NAME"
      ;;
    agents) install_to "$HOME/.agents/skills/$SKILL_NAME" ;;
    cursor)
      install_to "$HOME/.agents/skills/$SKILL_NAME"
      echo "[INFO] For Cursor, pass --project <repo> to also generate .cursor/rules/${SKILL_NAME}.mdc"
      ;;
    all)
      install_to "$HOME/.claude/skills/$SKILL_NAME"
      install_to "$HOME/.agents/skills/$SKILL_NAME"
      ;;
    *) echo "Invalid target: $TARGET" >&2; exit 1 ;;
  esac
fi

echo ""
echo "Next steps:"
echo "  1. Create a virtual environment (optional for STL seasonal decomposition):"
echo "     python3 -m venv ~/.venvs/select && ~/.venvs/select/bin/pip install -r requirements.txt"
echo "  2. Run the synthetic end-to-end demo:"
echo "     python3 -I scripts/init_demo.py --run-all"
