# Beads-Azure DevOps Sync Integration Guide

This guide explains how to integrate the Beads-Azure DevOps sync tool with new or existing projects. The sync automatically pushes Beads issues to Azure DevOps after each Claude Code session.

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
5. **Azure DevOps account** - With API access

### Azure DevOps Personal Access Token (PAT)

1. Go to Azure DevOps → User Settings → Personal Access Tokens
2. Click **+ New Token**
3. Set the following permissions:
   - **Work Items**: Read, Write, & Manage
   - **Project and Team**: Read
4. Copy the generated PAT (it won't be shown again)

---

## Quick Start (New Project)

For new projects, follow these steps to set up Beads-Azure DevOps sync from scratch.

### Step 1: Initialize Beads

```bash
# In your project root
bd init
```

This creates the `.beads/` directory with `metadata.json` and `issues.jsonl`.

### Step 2: Clone or Install beads-azdo-sync

**Option A: Clone as submodule (recommended for customization)**
```bash
git submodule add https://github.com/your-org/beads-azdo-sync.git tools/beads-azdo-sync
cd tools/beads-azdo-sync
uv sync
```

**Option B: Install as dependency**
```bash
uv add beads-azdo-sync --dev
```

### Step 3: Set Environment Variables

Add to your shell profile (`.bashrc`, `.zshrc`, etc.):

**Option A: Interactive Setup (Recommended)**
```bash
beads-azdo-sync init
```
This walks you through configuration interactively and saves to `.beads/azdo_sync.toml`.

**Option B: Environment Variables**
```bash
export AZURE_DEVOPS_PAT="your-pat-here"
export AZURE_DEVOPS_ORG="your-organization"  # e.g., "mycompany"
export AZURE_DEVOPS_PROJECT="your-project"   # e.g., "MyProject"
```

### Step 4: Create Claude Hook Files

Create the directory structure:
```bash
mkdir -p .claude/hooks
```

**Create `.claude/hooks/beads_azdo_sync.sh`:**
```bash
#!/bin/bash
# Beads to Azure DevOps sync hook - runs after Claude Code sessions

set -e

log() {
    echo "[beads-azdo-sync] $1"
}

# Check for required environment variables
if [ -z "$AZURE_DEVOPS_PAT" ]; then
    log "Skipping sync: AZURE_DEVOPS_PAT not set"
    exit 0
fi

if [ -z "$AZURE_DEVOPS_ORG" ] || [ -z "$AZURE_DEVOPS_PROJECT" ]; then
    log "Skipping sync: AZURE_DEVOPS_ORG or AZURE_DEVOPS_PROJECT not set"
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
log "Starting Beads → Azure DevOps sync..."

# Option A: If installed as submodule
if [ -d "tools/beads-azdo-sync" ]; then
    cd tools/beads-azdo-sync
    if uv run python -m beads_azdo_sync.cli push --beads-jsonl "$REPO_ROOT/.beads/issues.jsonl"; then
        log "Sync completed successfully"
    else
        log "Sync failed (non-fatal)"
    fi
    cd "$REPO_ROOT"
# Option B: If installed as package
elif uv run beads-azdo-sync push 2>/dev/null; then
    log "Sync completed successfully"
else
    log "Sync not available or failed (non-fatal)"
fi

# Always exit 0 to not block Claude Code
exit 0
```

Make it executable:
```bash
chmod +x .claude/hooks/beads_azdo_sync.sh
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
            "command": "bash .claude/hooks/beads_azdo_sync.sh"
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
bd create "Test issue for Azure DevOps sync" -t task

# Run sync manually
bash .claude/hooks/beads_azdo_sync.sh

# Check Azure DevOps - you should see the work item!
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

### Step 2: Add beads-azdo-sync

Choose one of these methods:

**Method A: Git Submodule**
```bash
git submodule add https://github.com/your-org/beads-azdo-sync.git tools/beads-azdo-sync
cd tools/beads-azdo-sync && uv sync && cd ../..
```

**Method B: Copy Files**

Copy the `src/beads_azdo_sync/` directory to your project:
```bash
cp -r /path/to/beads-azdo-sync/src/beads_azdo_sync/ ./lib/beads_azdo_sync/
```

**Method C: pip/uv Install**
```bash
uv add beads-azdo-sync --dev
# or
pip install beads-azdo-sync
```

### Step 3: Configure Environment

Add to your environment:
```bash
export AZURE_DEVOPS_PAT="your-pat-here"
export AZURE_DEVOPS_ORG="your-organization"
export AZURE_DEVOPS_PROJECT="your-project"
```

### Step 4: Add Hook Files

Create `.claude/hooks/beads_azdo_sync.sh` and `.claude/settings.local.json` as shown in [Step 4 of Quick Start](#step-4-create-claude-hook-files).

### Step 5: Initial Sync

Run the first sync to push existing issues to Azure DevOps:

```bash
# Dry-run first to see what will be synced
uv run beads-azdo-sync push --dry-run

# If it looks good, run the actual sync
uv run beads-azdo-sync push
```

Existing Beads issues will be created as Azure DevOps work items, and `external_ref` fields will be set automatically.

---

## Configuration

### Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `AZURE_DEVOPS_PAT` | Yes | Azure DevOps Personal Access Token |
| `AZURE_DEVOPS_ORG` | Yes | Azure DevOps organization name |
| `AZURE_DEVOPS_PROJECT` | Yes | Azure DevOps project name |
| `BEADS_JSONL_PATH` | No | Custom path to issues.jsonl |
| `BEADS_SYNC_STATE_FILE` | No | Custom path to sync state file |

### Status Mapping

Beads statuses map to Azure DevOps states:

| Beads Status | Azure DevOps State |
|--------------|-------------------|
| `open` | New |
| `in_progress` | Active |
| `blocked` | New |
| `closed` | Closed |

Azure DevOps states map back to Beads:

| Azure DevOps State | Beads Status |
|-------------------|--------------|
| New, Proposed | `open` |
| Active, Committed, In Progress | `in_progress` |
| Resolved, Closed, Done, Completed | `closed` |

### Priority Mapping

| Beads Priority | Azure DevOps Priority |
|----------------|-----------------------|
| 0 (Critical) | 1 |
| 1 (High) | 2 |
| 2 (Medium) | 3 |
| 3 (Low) | 4 |
| 4 (Backlog) | 4 |

---

## Usage

### Automatic Sync (Recommended)

With the Claude Code hook configured, sync runs automatically after each session. No manual intervention needed.

### Manual Sync

```bash
# One-way push (Beads → Azure DevOps)
uv run beads-azdo-sync push

# Two-way sync (Azure DevOps → Beads, then Beads → Azure DevOps)
uv run beads-azdo-sync sync

# Dry-run (see what would change)
uv run beads-azdo-sync push --dry-run

# Verbose output
uv run beads-azdo-sync push -v
```

### CLI Options

```
beads-azdo-sync <push|sync> [options]

Commands:
  push            One-way sync: Beads → Azure DevOps
  sync            Two-way sync: Azure DevOps ↔ Beads
  init            Interactive configuration setup

Options:
  --beads-jsonl   Path to issues.jsonl (auto-detected if not specified)
  --state-file    Path to sync state file (default: .beads/azdo_sync_state.json)
  --dry-run       Show what would be synced without making changes
  -v, --verbose   Enable verbose output
```

### Sync State

The sync tracks state in `.beads/azdo_sync_state.json`:
- Last sync timestamp
- Content hashes for change detection
- Beads-to-Azure DevOps ID mappings

This file should be committed to git for consistent sync across machines.

---

## Troubleshooting

### "AZURE_DEVOPS_PAT not set"

Run the interactive setup to configure:
```bash
beads-azdo-sync init
```

Or ensure the environment variables are exported:
```bash
echo $AZURE_DEVOPS_PAT         # Should show your PAT
echo $AZURE_DEVOPS_ORG         # Should show your organization
echo $AZURE_DEVOPS_PROJECT     # Should show your project
```

### "Organization or Project not found"

Verify your organization and project names:
```bash
# Test Azure DevOps connection
curl -u ":$AZURE_DEVOPS_PAT" \
  "https://dev.azure.com/$AZURE_DEVOPS_ORG/_apis/projects?api-version=7.1"
```

### "Could not auto-detect Beads JSONL path"

Ensure `.beads/metadata.json` exists and contains `jsonl_export`:
```json
{
  "database": "beads.db",
  "jsonl_export": "issues.jsonl"
}
```

### Sync runs but nothing appears in Azure DevOps

1. Check for errors in verbose mode: `push -v`
2. Verify PAT has Work Items (Read, Write, & Manage) permissions
3. Check Azure DevOps project settings and work item process

### Duplicate work items in Azure DevOps

If work items are duplicated, the `external_ref` mapping may be missing. Check:
```bash
# View an issue's external_ref
bd show <issue-id>
```

If `external_ref` is empty after sync, there may be a write permission issue with the `.beads/issues.jsonl` file.

### Conflict Resolution Issues

For two-way sync (`sync` command), conflicts are resolved by "last writer wins" based on `updated_at` timestamps. If timestamps are equal, Beads wins.

---

## Advanced Configuration

### Custom Hook Script

For more complex setups, customize the hook script:

```bash
#!/bin/bash
# Custom hook with additional features
# Config is loaded from .beads/azdo_sync.toml (run 'beads-azdo-sync init' to configure)

# Skip sync for certain branches
BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null)
if [[ "$BRANCH" == "main" || "$BRANCH" == "master" ]]; then
    echo "[sync] Skipping sync on $BRANCH branch"
    exit 0
fi

# Run sync with custom options
beads-azdo-sync push --state-file .beads/sync_state.json -v
```

### Multiple Azure DevOps Projects

For monorepos with multiple projects, create separate hook scripts:

```bash
# .claude/hooks/sync_frontend.sh
AZURE_DEVOPS_PROJECT="FrontendProject" uv run beads-azdo-sync push

# .claude/hooks/sync_backend.sh
AZURE_DEVOPS_PROJECT="BackendProject" uv run beads-azdo-sync push
```

### Scheduled Sync

For CI/CD or cron-based sync:

```yaml
# .github/workflows/sync.yml
name: Beads-Azure DevOps Sync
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
      - run: uv run beads-azdo-sync sync
        env:
          AZURE_DEVOPS_PAT: ${{ secrets.AZURE_DEVOPS_PAT }}
          AZURE_DEVOPS_ORG: ${{ secrets.AZURE_DEVOPS_ORG }}
          AZURE_DEVOPS_PROJECT: ${{ secrets.AZURE_DEVOPS_PROJECT }}
```

### Extending Status Mapping

To customize status mapping, modify `src/beads_azdo_sync/status_mapping.py`:

```python
# Add custom mappings
BEADS_TO_AZDO_STATE["custom_status"] = "Custom State"
AZDO_TO_BEADS_STATUS["Custom State"] = "custom_status"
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
│   └── azdo_sync_state.json  # Sync state (created after first sync)
├── .claude/
│   ├── hooks/
│   │   └── beads_azdo_sync.sh    # Hook script
│   └── settings.local.json       # Hook configuration
├── tools/
│   └── beads-azdo-sync/          # (if using submodule)
└── ...
```

---

## Support

- **Issues**: Report bugs or request features via GitHub Issues
- **Documentation**: See CLAUDE.md for development guidance
- **Tests**: Run `uv run pytest` to verify functionality
