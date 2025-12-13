# Development Guide

This document explains how beads-linear-sync works internally and how to test it.

## Architecture Overview

```
beads-linear-sync/
├── src/beads_linear_sync/
│   ├── __init__.py           # Package version
│   ├── cli.py                # CLI dispatcher with subcommand routing
│   ├── commands/             # Subcommand implementations
│   │   ├── base.py           # BaseCommand class and shared utilities
│   │   ├── push.py           # Beads → Linear sync
│   │   ├── pull.py           # Linear → Beads sync
│   │   ├── sync.py           # Two-way sync (pull then push)
│   │   ├── status.py         # Show sync status
│   │   ├── init.py           # Initialize hooks in a project
│   │   └── config.py         # Manage configuration
│   ├── config.py             # Hierarchical configuration system
│   ├── project.py            # Project detection (.beads/ finder)
│   ├── templates.py          # Hook script templates
│   ├── beads_store.py        # Beads JSONL read/write
│   ├── linear_client.py      # Linear GraphQL API client
│   ├── sync_engine.py        # Core sync logic
│   ├── sync_state.py         # Sync state persistence
│   ├── mapper.py             # Status/field mapping
│   ├── exceptions.py         # Custom exceptions
│   └── logger.py             # Logging configuration
├── tests/                    # Unit tests
├── .github/workflows/        # CI and release workflows
└── pyproject.toml            # Package configuration
```

## How It Works

### 1. Configuration System

Configuration is loaded from three sources (highest to lowest priority):

```
1. Environment variables (LINEAR_API_KEY, LINEAR_TEAM_ID, etc.)
2. Project config (.beads/linear_sync.toml)
3. Global config (~/.config/beads-linear-sync/config.toml)
```

The `Config` class in `config.py` handles this hierarchy:

```python
from beads_linear_sync.config import get_config

config = get_config()
api_key = config.get_linear_api_key()  # Checks env → project → global
```

### 2. Sync Flow

#### Push (Beads → Linear)

```
1. Load Beads issues from .beads/issues.jsonl
2. Load sync state from .beads/linear_sync_state.json
3. For each Beads issue:
   a. Check if already linked (has external_ref)
   b. If linked: check if content changed (hash comparison)
   c. If new: create Linear issue
   d. If changed: update Linear issue
4. Write external_ref back to Beads
5. Save sync state with new hashes
```

#### Pull (Linear → Beads)

```
1. Load sync state to get last pull timestamp
2. Fetch Linear issues updated since last pull
3. For each Linear issue:
   a. Find corresponding Beads issue by external_ref
   b. Compare timestamps (last writer wins)
   c. If Linear is newer: update Beads issue
4. Save sync state with new timestamp
```

### 3. State Tracking

The `SyncState` class tracks:

```json
{
  "last_push": "2024-12-13T10:00:00Z",
  "last_pull": "2024-12-13T10:00:00Z",
  "issue_hashes": {
    "beads-abc123": "sha256:...",
    "beads-def456": "sha256:..."
  }
}
```

Hashes are computed from issue content to detect changes without timestamps.

### 4. Status Mapping

Beads and Linear use different status names:

| Beads Status | Linear State |
|--------------|--------------|
| `open` | Backlog |
| `in_progress` | In Progress |
| `done` | Done |
| `blocked` | Backlog |
| `cancelled` | Canceled |

The `mapper.py` module handles bidirectional conversion.

## Testing

### Prerequisites

```bash
# Install dev dependencies
uv sync --all-extras
```

### Running Tests

```bash
# Run all tests
uv run pytest

# Run with verbose output
uv run pytest -v

# Run specific test file
uv run pytest tests/test_sync_engine.py

# Run specific test
uv run pytest tests/test_sync_engine.py::test_push_creates_new_issue

# Run with coverage
uv run pytest --cov=beads_linear_sync --cov-report=html
```

### Linting and Type Checking

```bash
# Run linter
uv run ruff check .

# Auto-fix linting issues
uv run ruff check . --fix

# Run formatter
uv run ruff format .

# Check formatting without changes
uv run ruff format --check .

# Run type checker
uv run pyright
```

### Test Structure

```
tests/
├── test_beads_store.py      # Beads JSONL operations
├── test_linear_client.py    # Linear API client (mocked)
├── test_sync_engine.py      # Core sync logic
├── test_sync_state.py       # State persistence
├── test_mapper.py           # Status mapping
├── test_config.py           # Configuration system
├── test_cli.py              # CLI commands
└── conftest.py              # Shared fixtures
```

### Writing Tests

Tests use pytest fixtures for common setup:

```python
import pytest
from beads_linear_sync.sync_engine import SyncEngine

@pytest.fixture
def mock_linear_client(mocker):
    """Create a mocked Linear client."""
    client = mocker.MagicMock()
    client.get_workflow_states.return_value = {
        "Backlog": "state-1",
        "In Progress": "state-2",
        "Done": "state-3",
    }
    return client

def test_push_creates_issue(mock_linear_client, tmp_path):
    """Test that push creates a new Linear issue."""
    # Setup
    beads_jsonl = tmp_path / "issues.jsonl"
    beads_jsonl.write_text('{"id": "beads-123", "title": "Test"}\n')

    # Execute
    engine = SyncEngine(
        beads_jsonl=beads_jsonl,
        linear_client=mock_linear_client,
    )
    result = engine.push()

    # Verify
    assert result.created == 1
    mock_linear_client.create_issue.assert_called_once()
```

## Manual Testing

### Testing Without Linear API

For local testing without a real Linear account:

```bash
# Use dry-run mode
beads-linear-sync push --dry-run

# Check status (no API calls)
beads-linear-sync status

# Test configuration
beads-linear-sync config list
beads-linear-sync config keys
```

### Testing With Linear API

1. **Get a Linear API key:**
   - Go to Linear → Settings → API → Personal API keys
   - Create a new key

2. **Configure using interactive setup (recommended):**
   ```bash
   cd your-project-with-beads
   bls init
   ```
   This will:
   - Prompt for your API key (hidden input)
   - Verify it works
   - Show your teams and let you select one
   - Optionally select a project
   - Save config to `.beads/linear_sync.toml`

3. **Or configure manually:**
   ```bash
   bls config set linear_api_key YOUR_KEY --global
   bls config set linear_team_key YOUR_TEAM
   ```

4. **Test sync:**
   ```bash
   # Check current status
   bls status

   # Dry-run to preview changes
   bls push --dry-run

   # Actually push (creates issues in Linear)
   bls push
   ```

### Testing the Init Command

```bash
# Create a test project
mkdir test-project
cd test-project
mkdir .beads
echo '{"id": "test-1", "title": "Test Issue"}' > .beads/issues.jsonl

# Test init check (should show issues)
bls init --check

# Run interactive init
bls init
# - Enter your API key when prompted
# - Select a team from the list
# - Optionally select a project
# - Config is saved to .beads/linear_sync.toml

# Verify files created
cat .beads/linear_sync.toml    # API key, team, project
cat .beads/.gitignore          # Should include linear_sync.toml
ls -la .claude/hooks/          # Hook script
cat .claude/settings.local.json # Hook config

# Test reconfiguration
bls init --force

# Test without hooks
bls init --force --no-hooks
```

### Testing Installation Methods

```bash
# Test with uv (development)
uv run beads-linear-sync --version
uv run bls --version

# Build and test locally
uv build
pip install dist/beads_linear_sync-0.1.0-py3-none-any.whl
beads-linear-sync --version

# Test with pipx (isolated)
pipx install dist/beads_linear_sync-0.1.0-py3-none-any.whl
bls --version
```

## Debugging

### Enable Verbose Logging

```bash
beads-linear-sync push --verbose
```

### Check Configuration Sources

```bash
# See where each config value comes from
beads-linear-sync config list

# Output shows source for each value:
# linear_api_key: lin_...xyz (from global)
# linear_team_key: ENG (from project)
```

### Inspect Sync State

```bash
cat .beads/linear_sync_state.json | python -m json.tool
```

### Test Linear API Connection

```python
from beads_linear_sync.linear_client import LinearClient

client = LinearClient()
states = client.get_workflow_states()
print(states)  # Should print state name → ID mapping
```

## CI/CD

### GitHub Actions Workflows

- **ci.yml**: Runs on push/PR to main
  - Tests on Python 3.11, 3.12, 3.13
  - Linting, formatting, type checking, tests

- **release.yml**: Runs on tag push (v*)
  - Builds package
  - Publishes to PyPI using OIDC trusted publishing
  - Creates GitHub release

### Creating a Release

```bash
# Update version in pyproject.toml and __init__.py
# Update CHANGELOG.md

# Commit and tag
git add -A
git commit -m "chore: release v0.1.0"
git tag v0.1.0
git push && git push --tags
```

The release workflow will automatically:
1. Build the package
2. Publish to PyPI
3. Create a GitHub release with the built artifacts

## Common Issues

### "Linear API key not provided"

```bash
# Use interactive setup (recommended)
bls init

# Or set via environment
export LINEAR_API_KEY=lin_api_...

# Or via config
bls config set linear_api_key YOUR_KEY --global
```

### "Could not auto-detect Beads JSONL path"

Make sure you're in a directory with `.beads/` or specify the path:

```bash
beads-linear-sync push --beads-jsonl /path/to/.beads/issues.jsonl
```

### "Team with key 'X' not found"

Verify your team key in Linear (Settings → Teams) and ensure your API key has access to that team.

### Tests Failing with Import Errors

Make sure dev dependencies are installed:

```bash
uv sync --all-extras
```
