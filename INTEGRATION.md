# Beads-Linear Sync Integration Guide

This guide explains how to integrate the Beads-Linear sync tool with new or existing projects. The sync automatically pushes Beads issues to Linear after each Claude Code session.

## Table of Contents

- [Prerequisites](#prerequisites)
- [Quick Start (New Project)](#quick-start-new-project)
- [Integration (Existing Project)](#integration-existing-project)
- [Configuration](#configuration)
- [Usage](#usage)
- [Troubleshooting](#troubleshooting)
- [Advanced Configuration](#advanced-configuration)

---

## Prerequisites

### Required Tools

1. **Python 3.11+** - The sync engine requires Python 3.11 or later
2. **uv** - Fast Python package manager ([install guide](https://docs.astral.sh/uv/getting-started/installation/))
3. **Beads CLI** - Local issue tracking (`bd` command)
4. **Claude Code** - Anthropic's CLI tool
5. **Linear account** - With API access

### Linear API Key

1. Go to [Linear Settings → API](https://linear.app/settings/api)
2. Create a new **Personal API Key**
3. Copy the key (starts with `lin_api_`)

---

## Quick Start (New Project)

For new projects, follow these steps to set up Beads-Linear sync from scratch.

### Step 1: Initialize Beads

```bash
# In your project root
bd init
```

This creates the `.beads/` directory with `metadata.json` and `issues.jsonl`.

### Step 2: Clone or Install beads-linear-sync

**Option A: Clone as submodule (recommended for customization)**
```bash
git submodule add https://github.com/your-org/beads-linear-sync.git tools/beads-linear-sync
cd tools/beads-linear-sync
uv sync
```

**Option B: Install as dependency**
```bash
uv add beads-linear-sync --dev
```

### Step 3: Set Environment Variables

Add to your shell profile (`.bashrc`, `.zshrc`, etc.):

```bash
export LINEAR_API_KEY="lin_api_your_key_here"
export LINEAR_TEAM_KEY="YOUR"  # Your team's short key (e.g., "ENG", "PROD")
# Optional: export LINEAR_PROJECT_ID="project-uuid-here"
```

Or create a `.env` file in your project root:
```env
LINEAR_API_KEY=lin_api_your_key_here
LINEAR_TEAM_KEY=YOUR
LINEAR_PROJECT_ID=optional-project-id
```

### Step 4: Create Claude Hook Files

Create the directory structure:
```bash
mkdir -p .claude/hooks
```

**Create `.claude/hooks/beads_linear_sync.sh`:**
```bash
#!/bin/bash
# Beads to Linear sync hook - runs after Claude Code sessions

set -e

log() {
    echo "[beads-linear-sync] $1"
}

# Check for required environment variable
if [ -z "$LINEAR_API_KEY" ]; then
    log "Skipping sync: LINEAR_API_KEY not set"
    exit 0
fi

# Get the script's directory and change to repo root
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$REPO_ROOT"

log "Working directory: $PWD"

# Check if .beads directory exists
if [ ! -d ".beads" ]; then
    log "Skipping sync: .beads directory not found"
    exit 0
fi

# Check if issues.jsonl exists
if [ ! -f ".beads/issues.jsonl" ]; then
    log "Skipping sync: .beads/issues.jsonl not found"
    exit 0
fi

# Run the sync (adjust path based on your installation)
log "Starting Beads → Linear sync..."

# Option A: If installed as submodule
if [ -d "tools/beads-linear-sync" ]; then
    cd tools/beads-linear-sync
    if uv run python -m beads_linear_sync.cli --mode push --beads-jsonl "$REPO_ROOT/.beads/issues.jsonl"; then
        log "Sync completed successfully"
    else
        log "Sync failed (non-fatal)"
    fi
    cd "$REPO_ROOT"
# Option B: If installed as package
elif uv run python -m beads_linear_sync.cli --mode push 2>/dev/null; then
    log "Sync completed successfully"
else
    log "Sync not available or failed (non-fatal)"
fi

# Always exit 0 to not block Claude Code
exit 0
```

Make it executable:
```bash
chmod +x .claude/hooks/beads_linear_sync.sh
```

**Create `.claude/settings.local.json`:**
```json
{
  "hooks": {
    "Stop": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "bash .claude/hooks/beads_linear_sync.sh"
          }
        ]
      }
    ]
  }
}
```

### Step 5: Test the Integration

```bash
# Create a test issue
bd create "Test issue for Linear sync" -t task

# Run sync manually
bash .claude/hooks/beads_linear_sync.sh

# Check Linear - you should see the issue!
```

---

## Integration (Existing Project)

For projects that already use Beads, follow these steps.

### Step 1: Verify Beads Setup

```bash
# Check Beads is initialized
ls -la .beads/

# Should show:
# metadata.json
# issues.jsonl
# beads.db (or similar)
```

### Step 2: Add beads-linear-sync

Choose one of these methods:

**Method A: Git Submodule**
```bash
git submodule add https://github.com/your-org/beads-linear-sync.git tools/beads-linear-sync
cd tools/beads-linear-sync && uv sync && cd ../..
```

**Method B: Copy Files**

Copy the `src/beads_linear_sync/` directory to your project:
```bash
cp -r /path/to/beads-linear-sync/src/beads_linear_sync/ ./lib/beads_linear_sync/
```

**Method C: pip/uv Install**
```bash
uv add beads-linear-sync --dev
# or
pip install beads-linear-sync
```

### Step 3: Configure Environment

Add to your environment:
```bash
export LINEAR_API_KEY="lin_api_..."
export LINEAR_TEAM_KEY="YOUR"  # or LINEAR_TEAM_ID="uuid"
```

### Step 4: Add Hook Files

Create `.claude/hooks/beads_linear_sync.sh` and `.claude/settings.local.json` as shown in [Step 4 of Quick Start](#step-4-create-claude-hook-files).

### Step 5: Initial Sync

Run the first sync to push existing issues to Linear:

```bash
# Dry-run first to see what will be synced
uv run python -m beads_linear_sync.cli --mode push --dry-run

# If it looks good, run the actual sync
uv run python -m beads_linear_sync.cli --mode push
```

Existing Beads issues will be created in Linear, and `external_ref` fields will be set automatically.

---

## Configuration

### Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `LINEAR_API_KEY` | Yes | Linear personal API key |
| `LINEAR_TEAM_ID` | One of these | Linear team UUID |
| `LINEAR_TEAM_KEY` | One of these | Linear team short key (e.g., "ENG") |
| `LINEAR_PROJECT_ID` | No | Assign issues to a specific project |

### Status Mapping

Beads statuses map to Linear states:

| Beads Status | Linear State |
|--------------|--------------|
| `open` | Backlog (or Todo) |
| `in_progress` | In Progress |
| `blocked` | Backlog |
| `closed` | Done (or Completed) |

Linear states map back to Beads:

| Linear State | Beads Status |
|--------------|--------------|
| Backlog, Todo, Triage | `open` |
| In Progress, In Review | `in_progress` |
| Done, Completed, Canceled | `closed` |

### Priority Mapping

| Beads Priority | Linear Priority |
|----------------|-----------------|
| 0 (Critical) | 1 (Urgent) |
| 1 (High) | 2 (High) |
| 2 (Medium) | 3 (Medium) |
| 3 (Low) | 4 (Low) |
| 4 (Backlog) | 0 (No priority) |

---

## Usage

### Automatic Sync (Recommended)

With the Claude Code hook configured, sync runs automatically after each session. No manual intervention needed.

### Manual Sync

```bash
# One-way push (Beads → Linear)
uv run python -m beads_linear_sync.cli --mode push

# Two-way sync (Linear → Beads, then Beads → Linear)
uv run python -m beads_linear_sync.cli --mode pull-push

# Dry-run (see what would change)
uv run python -m beads_linear_sync.cli --mode push --dry-run

# Verbose output
uv run python -m beads_linear_sync.cli --mode push -v
```

### CLI Options

```
beads-linear-sync --mode <push|pull-push> [options]

Options:
  --mode          Sync mode: 'push' or 'pull-push' (required)
  --beads-jsonl   Path to issues.jsonl (auto-detected if not specified)
  --state-file    Path to sync state file (default: .beads/linear_sync_state.json)
  --dry-run       Show what would be synced without making changes
  -v, --verbose   Enable verbose output
```

### Sync State

The sync tracks state in `.beads/linear_sync_state.json`:
- Last sync timestamp
- Content hashes for change detection
- Beads-to-Linear ID mappings

This file should be committed to git for consistent sync across machines.

---

## Troubleshooting

### "LINEAR_API_KEY not set"

Ensure the environment variable is exported:
```bash
echo $LINEAR_API_KEY  # Should show your key
```

If using `.env` file, ensure it's loaded:
```bash
source .env
```

### "Team not found"

Verify your team key/ID:
```bash
# List your teams via Linear API
curl -H "Authorization: $LINEAR_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query": "{ teams { nodes { id key name } } }"}' \
  https://api.linear.app/graphql
```

### "Could not auto-detect Beads JSONL path"

Ensure `.beads/metadata.json` exists and contains `jsonl_export`:
```json
{
  "database": "beads.db",
  "jsonl_export": "issues.jsonl"
}
```

### Sync runs but nothing appears in Linear

1. Check for errors in verbose mode: `--mode push -v`
2. Verify API key has write permissions
3. Check Linear team/project settings

### Duplicate issues in Linear

If issues are duplicated, the `external_ref` mapping may be missing. Check:
```bash
# View an issue's external_ref
bd show <issue-id>
```

If `external_ref` is empty after sync, there may be a write permission issue with the `.beads/issues.jsonl` file.

### Conflict Resolution Issues

For two-way sync (`--mode pull-push`), conflicts are resolved by "last writer wins" based on `updated_at` timestamps. If timestamps are equal, Beads wins.

---

## Advanced Configuration

### Custom Hook Script

For more complex setups, customize the hook script:

```bash
#!/bin/bash
# Custom hook with additional features

# Load environment from .env
if [ -f ".env" ]; then
    export $(grep -v '^#' .env | xargs)
fi

# Skip sync for certain branches
BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null)
if [[ "$BRANCH" == "main" || "$BRANCH" == "master" ]]; then
    echo "[sync] Skipping sync on $BRANCH branch"
    exit 0
fi

# Run sync with custom options
uv run python -m beads_linear_sync.cli \
    --mode push \
    --state-file .beads/sync_state.json \
    -v
```

### Multiple Linear Teams

For monorepos with multiple teams, create separate hook scripts:

```bash
# .claude/hooks/sync_frontend.sh
LINEAR_TEAM_KEY="FE" uv run python -m beads_linear_sync.cli --mode push

# .claude/hooks/sync_backend.sh
LINEAR_TEAM_KEY="BE" uv run python -m beads_linear_sync.cli --mode push
```

### Scheduled Sync

For CI/CD or cron-based sync:

```yaml
# .github/workflows/sync.yml
name: Beads-Linear Sync
on:
  schedule:
    - cron: '0 */6 * * *'  # Every 6 hours
  workflow_dispatch:

jobs:
  sync:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v4
      - run: uv sync
      - run: uv run python -m beads_linear_sync.cli --mode pull-push
        env:
          LINEAR_API_KEY: ${{ secrets.LINEAR_API_KEY }}
          LINEAR_TEAM_KEY: ${{ secrets.LINEAR_TEAM_KEY }}
```

### Extending Status Mapping

To customize status mapping, modify `src/beads_linear_sync/status_mapping.py`:

```python
# Add custom mappings
BEADS_TO_LINEAR_STATE["custom_status"] = "Custom State"
LINEAR_TO_BEADS_STATUS["Custom State"] = "custom_status"
```

---

## File Structure Reference

After integration, your project should have:

```
your-project/
├── .beads/
│   ├── metadata.json          # Beads configuration
│   ├── issues.jsonl           # Issue data
│   ├── beads.db              # Beads database
│   └── linear_sync_state.json # Sync state (created after first sync)
├── .claude/
│   ├── hooks/
│   │   └── beads_linear_sync.sh  # Hook script
│   └── settings.local.json       # Hook configuration
├── tools/
│   └── beads-linear-sync/        # (if using submodule)
└── ...
```

---

## Support

- **Issues**: Report bugs or request features via GitHub Issues
- **Documentation**: See CLAUDE.md for development guidance
- **Tests**: Run `uv run pytest` to verify functionality
