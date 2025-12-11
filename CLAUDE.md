# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

**Note**: This project uses [bd (beads)](https://github.com/steveyegge/beads) for issue tracking. Use `bd` commands instead of markdown TODOs. See the Issue Tracking section below.

## Project Overview

This repository implements a **Python-based sync between Beads and Linear**:
- **Beads**: Local, repo-backed issue graph used by AI agents (source of truth for execution)
- **Linear**: Team/client-facing tracker (source of truth for project visibility)

The sync runs automatically via Claude Code's `Stop` hook after each agent session.

## Architecture

### Two-Phase Implementation

**Phase 1 - One-way sync (Beads → Linear)**
- Triggered via Claude `Stop` hook → shell script → Python sync engine
- Creates/updates Linear issues based on Beads state
- Stores Linear mapping in Beads via `external_ref` field

**Phase 2 - Two-way sync (Beads ↔ Linear)**
- Polls Linear for changes (no webhooks)
- Uses "last writer wins" conflict resolution via timestamps
- `--mode pull-push` fetches Linear changes, then pushes Beads changes

### Key Files (To Be Created)

```
.claude/
├── hooks/
│   ├── beads_linear_sync.sh    # Shell hook script
│   └── beads_linear_sync.py    # Python sync engine
└── settings.local.json          # Hook configuration
.beads/
├── issues.jsonl                 # Beads issue storage
└── linear_sync_state.json       # Sync state (timestamps, hashes)
```

### Data Mapping

- `external_ref = "linear:<LinearIssueID>"` links Beads issues to Linear
- Status mapping defined in Python: `BEADS_TO_LINEAR_STATE` / `LINEAR_TO_BEADS_STATUS`
- Linear states fetched at startup and mapped by name → ID

## Development Tools

- **Package manager**: uv (not pip)
- **Linting**: Ruff
- **Type checking**: Pyright

```bash
# Install dependencies
uv sync

# Run linter
uv run ruff check .

# Run formatter
uv run ruff format .

# Run type checker
uv run pyright
```

## Environment Variables

Required:
- `LINEAR_API_KEY` - Linear personal API key

Optional:
- `LINEAR_TEAM_ID` or `LINEAR_TEAM_KEY` - Target Linear team
- `LINEAR_PROJECT_ID` - Target Linear project
- `BEADS_JSONL_PATH` - Custom path to issues.jsonl
- `BEADS_SYNC_STATE_FILE` - Custom path to sync state file

## Commands

### Python Sync Script
```bash
# Phase 1: One-way push
python3 .claude/hooks/beads_linear_sync.py --mode push

# Phase 2: Two-way sync
python3 .claude/hooks/beads_linear_sync.py --mode pull-push

# With custom paths
python3 .claude/hooks/beads_linear_sync.py --mode push \
  --beads-jsonl .beads/issues.jsonl \
  --state-file .beads/linear_sync_state.json
```

### Beads CLI
```bash
bd ready             # Show unblocked issues ready to work on
bd list              # View all issues
bd show <id>         # View issue details
bd create "title" -t task|bug|feature -p 0-4  # Create issue
bd update <id> --status in_progress           # Claim work
bd update <id> --status done                  # Update status
bd update <id> --external-ref "linear:<id>"   # Set Linear mapping
bd close <id> --reason "Done"                 # Complete issue
bd sync              # Sync with git remote
```

## Issue Tracking with bd

**IMPORTANT**: Use `bd` for ALL task tracking. Do NOT use markdown TODOs.

### Workflow
1. `bd ready` - Check for unblocked work
2. `bd update <id> --status in_progress` - Claim task
3. Work on implementation
4. `bd close <id> --reason "Done"` - Complete task
5. `bd sync` - Sync at end of session

### Issue Types & Priorities
- **Types**: `bug`, `feature`, `task`, `epic`, `chore`
- **Priorities**: `0` (critical) → `4` (backlog), default `2`

### Linking Discovered Work
```bash
bd create "Found bug" -p 1 --deps discovered-from:<parent-id>
```

## Linear GraphQL API

- Endpoint: `https://api.linear.app/graphql`
- Auth: `Authorization: <LINEAR_API_KEY>` header
- Key mutations: `issueCreate`, `issueUpdate`
- Query team states at startup to build `state.name` → `state.id` mapping

## Out of Scope

- Linear webhooks
- Comment/attachment syncing
- Multi-tenant/multi-workspace support
