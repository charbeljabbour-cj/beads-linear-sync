# beads-azdo-sync

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Bidirectional sync between [Beads](https://github.com/steveyegge/beads) issue tracking and [Azure DevOps](https://dev.azure.com).

## Overview

- **Beads**: Local, repo-backed issue graph used by AI agents (source of truth for execution)
- **Azure DevOps**: Team/client-facing tracker (source of truth for project visibility)

This tool keeps both systems in sync, allowing AI agents to work with local Beads issues while keeping your team's Azure DevOps board up to date.

## Installation

### From source

```bash
git clone https://github.com/your-org/beads-azdo-sync
cd beads-azdo-sync
uv sync --all-extras
```

## Quick Start

### Interactive Setup (Recommended)

The easiest way to get started is the interactive setup wizard:

```bash
cd your-beads-project
bas init
```

This will:
1. Prompt for your Azure DevOps PAT (hidden input)
2. Verify the PAT works
3. Prompt for organization and project names
4. Save configuration to `.beads/azdo_sync.toml`
5. Install Claude Code hooks for automatic sync

### Manual Setup

Alternatively, configure manually:

1. **Set your Azure DevOps credentials:**

   ```bash
   bas config set azure_devops_pat YOUR_PAT
   bas config set azure_devops_org YOUR_ORGANIZATION
   bas config set azure_devops_project YOUR_PROJECT
   ```

2. **Push Beads issues to Azure DevOps:**

   ```bash
   bas push
   ```

## Commands

### `push` - One-way sync (Beads -> Azure DevOps)

Push local Beads issues to Azure DevOps. Creates new work items for untracked Beads issues and updates existing ones.

```bash
beads-azdo-sync push
beads-azdo-sync push --dry-run  # Preview changes without applying
```

### `pull` - One-way sync (Azure DevOps -> Beads)

Pull Azure DevOps work items to local Beads. Updates local issues with changes from Azure DevOps.

```bash
beads-azdo-sync pull
beads-azdo-sync pull --dry-run
```

### `sync` - Two-way sync

Performs a pull followed by a push, syncing changes in both directions.

```bash
beads-azdo-sync sync
beads-azdo-sync sync --dry-run
```

### `status` - Show sync status

Display sync statistics and status information.

```bash
beads-azdo-sync status
```

### `init` - Interactive Setup

Interactive setup wizard for configuring Azure DevOps integration.

```bash
bas init                # Interactive setup
bas init --check        # Check current configuration
bas init --force        # Reconfigure existing project
bas init --no-hooks     # Config only, skip Claude Code hooks
```

### `config` - Manage configuration

View and modify configuration settings.

```bash
beads-azdo-sync config list                      # List all settings
beads-azdo-sync config get azure_devops_org      # Get a specific setting
beads-azdo-sync config set azure_devops_org ORG  # Set a value
beads-azdo-sync config path                      # Show config file paths
beads-azdo-sync config keys                      # List available keys
```

## Configuration

Configuration is loaded from multiple sources with the following priority (highest to lowest):

1. Environment variables
2. Project config (`.beads/azdo_sync.toml`)
3. Global config (`~/.config/beads-azdo-sync/config.toml`)

### Configuration Keys

| Key | Environment Variable | Description |
|-----|---------------------|-------------|
| `azure_devops_pat` | `AZURE_DEVOPS_PAT` | Personal Access Token (required) |
| `azure_devops_org` | `AZURE_DEVOPS_ORG` | Organization name (required) |
| `azure_devops_project` | `AZURE_DEVOPS_PROJECT` | Project name (required) |
| `beads_jsonl_path` | `BEADS_JSONL_PATH` | Path to issues.jsonl |
| `sync_state_file` | `BEADS_SYNC_STATE_FILE` | Path to sync state file |
| `sync_mode` | `BLS_SYNC_MODE` | Default sync mode ("push" or "sync") |
| `dry_run` | `BLS_DRY_RUN` | Default dry-run setting |

### Example Configuration File

```toml
# .beads/azdo_sync.toml (project-level)
azure_devops_org = "myorg"
azure_devops_project = "MyProject"
sync_mode = "push"
```

```toml
# ~/.config/beads-azdo-sync/config.toml (global)
azure_devops_pat = "your-pat-here"
```

## Claude Code Integration

beads-azdo-sync integrates with [Claude Code](https://claude.ai/code) via hooks to automatically sync after each AI session.

### Automatic Setup

```bash
bas init
```

The interactive setup creates:
- `.beads/azdo_sync.toml` - Configuration (org, project)
- `.claude/hooks/beads_azdo_sync.sh` - Hook script
- `.claude/settings.local.json` - Hook configuration

**Note:** Store your PAT in environment variables or global config rather than project config.

### Manual Setup

Add to your `.claude/settings.local.json`:

```json
{
  "hooks": {
    "Stop": [
      {
        "type": "command",
        "command": "beads-azdo-sync push"
      }
    ]
  }
}
```

## Short Alias

For convenience, you can use `bas` instead of `beads-azdo-sync`:

```bash
bas push
bas sync --dry-run
bas config list
```

## Common Flags

| Flag | Description |
|------|-------------|
| `--dry-run` | Preview changes without applying them |
| `--verbose`, `-v` | Enable verbose output |
| `--beads-jsonl PATH` | Custom path to issues.jsonl |
| `--state-file PATH` | Custom path to sync state file |

## Status Mapping

Beads issues are mapped to Azure DevOps work item states based on the process template:

| Beads Status | Agile State | Scrum State | Basic State |
|--------------|-------------|-------------|-------------|
| `open` | New | New / To Do | To Do |
| `in_progress` | Active | In Progress / Committed | Doing |
| `closed` | Closed | Done | Done |
| `blocked` | New | New | To Do |

## Type Mapping

| Beads Type | Azure DevOps Type |
|------------|-------------------|
| `task` | Task |
| `bug` | Bug |
| `feature` | User Story (Agile) / Product Backlog Item (Scrum) |
| `epic` | Epic |
| `chore` | Task |

## Priority Mapping

| Beads Priority | Azure DevOps Priority |
|----------------|----------------------|
| 0 (critical) | 1 (highest) |
| 1 (high) | 1 (highest) |
| 2 (medium) | 2 (high) |
| 3 (low) | 3 (medium) |
| 4 (backlog) | 4 (low) |

## Development

```bash
# Clone and install
git clone https://github.com/your-org/beads-azdo-sync
cd beads-azdo-sync
uv sync --all-extras

# Run linter
uv run ruff check .

# Run formatter
uv run ruff format .

# Run type checker
uv run pyright

# Run tests
uv run pytest
```

## License

MIT
