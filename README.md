# beads-linear-sync

[![PyPI version](https://badge.fury.io/py/beads-linear-sync.svg)](https://badge.fury.io/py/beads-linear-sync)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Bidirectional sync between [Beads](https://github.com/steveyegge/beads) issue tracking and [Linear](https://linear.app).

## Overview

- **Beads**: Local, repo-backed issue graph used by AI agents (source of truth for execution)
- **Linear**: Team/client-facing tracker (source of truth for project visibility)

This tool keeps both systems in sync, allowing AI agents to work with local Beads issues while keeping your team's Linear board up to date.

## Installation

### Using pip

```bash
pip install beads-linear-sync
```

### Using pipx (recommended for CLI tools)

```bash
pipx install beads-linear-sync
```

### Using uv

```bash
uv tool install beads-linear-sync
```

### From source

```bash
git clone https://github.com/Techify/beads-linear-sync
cd beads-linear-sync
uv sync --all-extras
```

## Quick Start

### Interactive Setup (Recommended)

The easiest way to get started is the interactive setup wizard:

```bash
cd your-beads-project
bls init
```

This will:
1. Prompt for your Linear API key (hidden input)
2. Verify the API key works
3. Show your Linear teams and let you select one
4. Optionally let you select a project
5. Save configuration to `.beads/linear_sync.toml`
6. Install Claude Code hooks for automatic sync

### Manual Setup

Alternatively, configure manually:

1. **Set your Linear API key:**

   ```bash
   bls config set linear_api_key YOUR_API_KEY
   ```

2. **Set your Linear team:**

   ```bash
   # Using team key (e.g., "ENG")
   bls config set linear_team_key ENG

   # Or using team ID
   bls config set linear_team_id YOUR_TEAM_ID
   ```

3. **Push Beads issues to Linear:**

   ```bash
   bls push
   ```

## Commands

### `push` - One-way sync (Beads -> Linear)

Push local Beads issues to Linear. Creates new Linear issues for untracked Beads issues and updates existing ones.

```bash
beads-linear-sync push
beads-linear-sync push --dry-run  # Preview changes without applying
```

### `pull` - One-way sync (Linear -> Beads)

Pull Linear issues to local Beads. Updates local issues with changes from Linear.

```bash
beads-linear-sync pull
beads-linear-sync pull --dry-run
```

### `sync` - Two-way sync

Performs a pull followed by a push, syncing changes in both directions.

```bash
beads-linear-sync sync
beads-linear-sync sync --dry-run
```

### `status` - Show sync status

Display sync statistics and status information.

```bash
beads-linear-sync status
```

### `init` - Interactive Setup

Interactive setup wizard for configuring Linear integration.

```bash
bls init                # Interactive setup (prompts for API key, team, project)
bls init --check        # Check current configuration
bls init --force        # Reconfigure existing project
bls init --no-hooks     # Config only, skip Claude Code hooks
```

The wizard:
- Prompts for your Linear API key (hidden input for security)
- Verifies the API key by authenticating with Linear
- Shows your available teams and lets you select one
- Shows available projects and lets you optionally select one
- Saves configuration to `.beads/linear_sync.toml` (not committed to git)

### `config` - Manage configuration

View and modify configuration settings.

```bash
beads-linear-sync config list                    # List all settings
beads-linear-sync config get linear_api_key      # Get a specific setting
beads-linear-sync config set linear_team_key ENG # Set a value
beads-linear-sync config path                    # Show config file paths
beads-linear-sync config keys                    # List available keys
```

## Configuration

Configuration is loaded from multiple sources with the following priority (highest to lowest):

1. Environment variables
2. Project config (`.beads/linear_sync.toml`)
3. Global config (`~/.config/beads-linear-sync/config.toml`)

### Configuration Keys

| Key | Environment Variable | Description |
|-----|---------------------|-------------|
| `linear_api_key` | `LINEAR_API_KEY` | Linear API key (required) |
| `linear_team_id` | `LINEAR_TEAM_ID` | Linear team UUID |
| `linear_team_key` | `LINEAR_TEAM_KEY` | Linear team key (e.g., "ENG") |
| `linear_project_id` | `LINEAR_PROJECT_ID` | Linear project UUID (optional) |
| `beads_jsonl_path` | `BEADS_JSONL_PATH` | Path to issues.jsonl |
| `sync_state_file` | `BEADS_SYNC_STATE_FILE` | Path to sync state file |
| `sync_mode` | `BLS_SYNC_MODE` | Default sync mode ("push" or "sync") |
| `dry_run` | `BLS_DRY_RUN` | Default dry-run setting |

### Example Configuration File

```toml
# .beads/linear_sync.toml (project-level)
linear_team_key = "ENG"
linear_project_id = "abc123"
sync_mode = "push"
```

```toml
# ~/.config/beads-linear-sync/config.toml (global)
linear_api_key = "lin_api_..."
```

## Claude Code Integration

beads-linear-sync integrates with [Claude Code](https://claude.ai/code) via hooks to automatically sync after each AI session.

### Automatic Setup

```bash
bls init
```

The interactive setup creates:
- `.beads/linear_sync.toml` - Configuration (API key, team, project)
- `.claude/hooks/beads_linear_sync.sh` - Hook script
- `.claude/settings.local.json` - Hook configuration

**Note:** The config file contains your API key and is automatically added to `.beads/.gitignore`.

### Manual Setup

Add to your `.claude/settings.local.json`:

```json
{
  "hooks": {
    "Stop": [
      {
        "type": "command",
        "command": "beads-linear-sync push"
      }
    ]
  }
}
```

## Short Alias

For convenience, you can use `bls` instead of `beads-linear-sync`:

```bash
bls push
bls sync --dry-run
bls config list
```

## Common Flags

| Flag | Description |
|------|-------------|
| `--dry-run` | Preview changes without applying them |
| `--verbose`, `-v` | Enable verbose output |
| `--beads-jsonl PATH` | Custom path to issues.jsonl |
| `--state-file PATH` | Custom path to sync state file |

## Status Mapping

| Beads Status | Linear State |
|--------------|--------------|
| `open` | Backlog |
| `in_progress` | In Progress |
| `done` | Done |
| `blocked` | Backlog |
| `cancelled` | Canceled |

## Development

```bash
# Clone and install
git clone https://github.com/Techify/beads-linear-sync
cd beads-linear-sync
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
