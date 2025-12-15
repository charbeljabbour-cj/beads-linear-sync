# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

**Note**: This project uses [bd (beads)](https://github.com/steveyegge/beads) for issue tracking. Use `bd` commands instead of markdown TODOs. See the Issue Tracking section below.

## Project Overview

This repository implements a **Python-based sync between Beads and Azure DevOps**:
- **Beads**: Local, repo-backed issue graph used by AI agents (source of truth for execution)
- **Azure DevOps**: Team/client-facing tracker (source of truth for project visibility)

The sync runs automatically via Claude Code's `Stop` hook after each agent session.

## Architecture

### Two-Phase Implementation

**Phase 1 - One-way sync (Beads → Azure DevOps)**
- Triggered via Claude `Stop` hook → shell script → Python sync engine
- Creates/updates Azure DevOps work items based on Beads state
- Stores Azure DevOps mapping in Beads via `external_ref` field

**Phase 2 - Two-way sync (Beads ↔ Azure DevOps)**
- Polls Azure DevOps for changes (no webhooks)
- Uses "last writer wins" conflict resolution via timestamps
- `--mode pull-push` fetches Azure DevOps changes, then pushes Beads changes

### Key Files

```
.claude/
├── hooks/
│   └── beads_azdo_sync.sh      # Shell hook script
└── settings.local.json          # Hook configuration
src/beads_azdo_sync/             # Python sync engine
.beads/
├── issues.jsonl                 # Beads issue storage
└── azdo_sync_state.json         # Sync state (timestamps, hashes)
```

### Data Mapping

- `external_ref = "azdo:<WorkItemID>"` links Beads issues to Azure DevOps
- Status mapping defined in Python: `BEADS_TO_AZDO_STATE` / `AZDO_TO_BEADS_STATUS`
- Azure DevOps states fetched at startup and mapped by name → ID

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
- `AZURE_DEVOPS_PAT` - Azure DevOps Personal Access Token
- `AZURE_DEVOPS_ORG` - Azure DevOps organization name
- `AZURE_DEVOPS_PROJECT` - Azure DevOps project name

Optional:
- `BEADS_JSONL_PATH` - Custom path to issues.jsonl
- `BEADS_SYNC_STATE_FILE` - Custom path to sync state file

## Commands

### Python Sync Script
```bash
# Phase 1: One-way push
beads-azdo-sync push

# Phase 2: Two-way sync
beads-azdo-sync sync

# With custom paths
beads-azdo-sync push --beads-jsonl .beads/issues.jsonl
```

### Beads CLI
```bash
bd ready             # Show unblocked issues ready to work on
bd list              # View all issues
bd show <id>         # View issue details
bd create "title" -t task|bug|feature -p 0-4  # Create issue
bd update <id> --status in_progress           # Claim work
bd update <id> --status done                  # Update status
bd update <id> --external-ref "azdo:<id>"     # Set Azure DevOps mapping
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

## Azure DevOps REST API

- Base URL: `https://dev.azure.com/{organization}/{project}/_apis/`
- Auth: Basic auth with PAT (`:PAT` base64 encoded)
- Create work item: `POST /_apis/wit/workitems/${type}?api-version=7.1`
- Update work item: `PATCH /_apis/wit/workitems/{id}?api-version=7.1`
- Query work items: `POST /_apis/wit/wiql?api-version=7.1`

### Work Item Types (Process-dependent)
- **Agile**: Epic, Feature, User Story, Task, Bug
- **Scrum**: Epic, Feature, Product Backlog Item, Task, Bug
- **Basic**: Epic, Issue, Task
- **CMMI**: Epic, Feature, Requirement, Task, Bug

## Out of Scope

- Azure DevOps webhooks
- Comment/attachment syncing
- Multi-tenant/multi-organization support
