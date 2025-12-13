"""Template files for beads-linear-sync initialization.

This module contains template strings for hook scripts and configuration
files that are created during 'beads-linear-sync init'.
"""

# Shell hook script template
HOOK_SCRIPT_TEMPLATE = '''#!/usr/bin/env bash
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
'''

# Claude settings template for hook configuration
SETTINGS_TEMPLATE = '''{
  "hooks": {
    "Stop": [
      {
        "type": "command",
        "command": "$CLAUDE_PROJECT_DIR/.claude/hooks/beads_linear_sync.sh"
      }
    ]
  }
}
'''

# Alternative settings that merges with existing settings
SETTINGS_HOOK_ENTRY = {
    "type": "command",
    "command": "$CLAUDE_PROJECT_DIR/.claude/hooks/beads_linear_sync.sh",
}


def get_hook_script(mode: str = "push") -> str:
    """Get the hook script content with the specified sync mode.

    Args:
        mode: Sync mode to use ('push' or 'sync')

    Returns:
        Hook script content
    """
    if mode == "sync":
        return HOOK_SCRIPT_TEMPLATE.replace(
            "beads-linear-sync push || true",
            "beads-linear-sync sync || true",
        )
    return HOOK_SCRIPT_TEMPLATE


def get_settings_json() -> str:
    """Get the Claude settings JSON content.

    Returns:
        Settings JSON content
    """
    return SETTINGS_TEMPLATE
