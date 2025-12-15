#!/usr/bin/env bash
# beads-azdo-sync hook for Claude Code
# This script runs after each Claude Code session to sync Beads with Azure DevOps
set -euo pipefail

cd "$CLAUDE_PROJECT_DIR"

LOCK=".beads/.azdo-sync.lock"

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

# Require Azure DevOps PAT; if missing, skip to avoid noisy failures
if [ "${AZURE_DEVOPS_PAT:-}" = "" ]; then
  echo "AZURE_DEVOPS_PAT not set; skipping Beads<->Azure DevOps sync" >&2
  exit 0
fi

# Run the sync (push mode by default, change to 'sync' for two-way)
beads-azdo-sync push || true
