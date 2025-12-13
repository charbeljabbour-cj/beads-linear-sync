#!/usr/bin/env bash
# beads-linear-sync hook for Claude Code
# This script runs after each Claude Code session to sync Beads with Linear
set -euo pipefail

cd "$CLAUDE_PROJECT_DIR"

LOCK=".beads/.linear-sync.lock"

# Prevent parallel runs: if lock dir exists, exit silently
if ! mkdir -p "$(dirname "$LOCK")" 2>/dev/null; then
  # best-effort; directory might already exist
  :
fi

if ! mkdir "$LOCK" 2>/dev/null; then
  exit 0
fi
trap 'rmdir "$LOCK"' EXIT

# Ensure Beads local state is synced
if command -v bd >/dev/null 2>&1; then
  bd sync || true
fi

# Require Linear API key; if missing, skip to avoid noisy failures
if [ "${LINEAR_API_KEY:-}" = "" ]; then
  echo "LINEAR_API_KEY not set; skipping Beads<->Linear sync" >&2
  exit 0
fi

# Run the sync (push mode by default, change to 'sync' for two-way)
beads-linear-sync push || true
