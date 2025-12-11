# beads-linear-sync

Bidirectional sync between [Beads](https://github.com/steveyegge/beads) issue tracking and [Linear](https://linear.app).

## Overview

- **Beads**: Local, repo-backed issue graph used by AI agents (source of truth for execution)
- **Linear**: Team/client-facing tracker (source of truth for project visibility)

The sync runs automatically via Claude Code's `Stop` hook after each agent session.

## Installation

```bash
uv sync
```

## Usage

```bash
# One-way push (Beads → Linear)
uv run beads-linear-sync --mode push

# Two-way sync (Beads ↔ Linear)
uv run beads-linear-sync --mode pull-push
```

## Environment Variables

- `LINEAR_API_KEY` (required) - Linear personal API key
- `LINEAR_TEAM_ID` or `LINEAR_TEAM_KEY` - Target Linear team
- `LINEAR_PROJECT_ID` - Target Linear project

## Development

```bash
# Install dev dependencies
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
