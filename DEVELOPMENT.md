# Development Guide

This document explains how beads-azdo-sync works internally and how to test it.

## Architecture Overview

```
beads-azdo-sync/
├── src/beads_azdo_sync/
│   ├── __init__.py           # Package version
│   ├── cli.py                # CLI dispatcher with subcommand routing
│   ├── commands/             # Subcommand implementations
│   │   ├── base.py           # BaseCommand class and shared utilities
│   │   ├── push.py           # Beads → Azure DevOps sync
│   │   ├── pull.py           # Azure DevOps → Beads sync
│   │   ├── sync.py           # Two-way sync (pull then push)
│   │   ├── status.py         # Show sync status
│   │   ├── init.py           # Initialize hooks in a project
│   │   └── config.py         # Manage configuration
│   ├── config.py             # Hierarchical configuration system
│   ├── project.py            # Project detection (.beads/ finder)
│   ├── templates.py          # Hook script templates
│   ├── beads_store.py        # Beads JSONL read/write
│   ├── azdo_client.py        # Azure DevOps REST API client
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
1. Environment variables (AZURE_DEVOPS_PAT, AZURE_DEVOPS_ORG, AZURE_DEVOPS_PROJECT)
2. Project config (.beads/azdo_sync.toml)
3. Global config (~/.config/beads-azdo-sync/config.toml)
```

The `Config` class in `config.py` handles this hierarchy:

```python
from beads_azdo_sync.config import get_config

config = get_config()
pat = config.get_azure_devops_pat()  # Checks env → project → global
```

### 2. Sync Flow

#### Push (Beads → Azure DevOps)

```
1. Load Beads issues from .beads/issues.jsonl
2. Load sync state from .beads/azdo_sync_state.json
3. For each Beads issue:
   a. Check if already linked (has external_ref)
   b. If linked: check if content changed (hash comparison)
   c. If new: create Azure DevOps work item
   d. If changed: update Azure DevOps work item
4. Write external_ref back to Beads
5. Save sync state with new hashes
```

#### Pull (Azure DevOps → Beads)

```
1. Load sync state to get last pull timestamp
2. Fetch Azure DevOps work items updated since last pull
3. For each Azure DevOps work item:
   a. Find corresponding Beads issue by external_ref
   b. Compare timestamps (last writer wins)
   c. If Azure DevOps is newer: update Beads issue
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

Beads and Azure DevOps use different status names:

| Beads Status | Azure DevOps State |
|--------------|-------------------|
| `open` | New |
| `in_progress` | Active |
| `done` | Closed |
| `blocked` | New |
| `cancelled` | Removed |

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
├── test_azdo_client.py      # Azure DevOps API client (mocked)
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
from beads_azdo_sync.sync_engine import SyncEngine

@pytest.fixture
def mock_azdo_client(mocker):
    """Create a mocked Azure DevOps client."""
    client = mocker.MagicMock()
    client.get_work_item_states.return_value = {
        "New": "state-1",
        "Active": "state-2",
        "Closed": "state-3",
    }
    return client

def test_push_creates_issue(mock_azdo_client, tmp_path):
    """Test that push creates a new Azure DevOps work item."""
    # Setup
    beads_jsonl = tmp_path / "issues.jsonl"
    beads_jsonl.write_text('{"id": "beads-123", "title": "Test"}\n')

    # Execute
    engine = SyncEngine(
        beads_jsonl=beads_jsonl,
        azdo_client=mock_azdo_client,
    )
    result = engine.push()

    # Verify
    assert result.created == 1
    mock_azdo_client.create_work_item.assert_called_once()
```

## Manual Testing

### Testing Without Azure DevOps API

For local testing without a real Azure DevOps account:

```bash
# Use dry-run mode
beads-azdo-sync push --dry-run

# Check status (no API calls)
beads-azdo-sync status

# Test configuration
beads-azdo-sync config list
beads-azdo-sync config keys
```

### Testing With Azure DevOps API

1. **Get an Azure DevOps Personal Access Token (PAT):**
   - Go to Azure DevOps → User Settings → Personal Access Tokens
   - Create a new token with Work Items (Read & Write) permissions

2. **Configure using interactive setup (recommended):**
   ```bash
   cd your-project-with-beads
   beads-azdo-sync init
   ```
   This will:
   - Prompt for your PAT (hidden input)
   - Verify it works
   - Prompt for organization and project names
   - Save config to `.beads/azdo_sync.toml`

3. **Or configure manually:**
   ```bash
   beads-azdo-sync config set azure_devops_pat YOUR_PAT --global
   beads-azdo-sync config set azure_devops_org YOUR_ORG
   beads-azdo-sync config set azure_devops_project YOUR_PROJECT
   ```

4. **Test sync:**
   ```bash
   # Check current status
   beads-azdo-sync status

   # Dry-run to preview changes
   beads-azdo-sync push --dry-run

   # Actually push (creates work items in Azure DevOps)
   beads-azdo-sync push
   ```

### Testing the Init Command

```bash
# Create a test project
mkdir test-project
cd test-project
mkdir .beads
echo '{"id": "test-1", "title": "Test Issue"}' > .beads/issues.jsonl

# Test init check (should show issues)
beads-azdo-sync init --check

# Run interactive init
beads-azdo-sync init
# - Enter your PAT when prompted
# - Enter organization name
# - Enter project name
# - Config is saved to .beads/azdo_sync.toml

# Verify files created
cat .beads/azdo_sync.toml      # PAT, org, project
cat .beads/.gitignore          # Should include azdo_sync.toml
ls -la .claude/hooks/          # Hook script
cat .claude/settings.local.json # Hook config

# Test reconfiguration
beads-azdo-sync init --force

# Test without hooks
beads-azdo-sync init --force --no-hooks
```

### Testing Installation Methods

```bash
# Test with uv (development)
uv run beads-azdo-sync --version

# Build and test locally
uv build
pip install dist/beads_azdo_sync-0.1.0-py3-none-any.whl
beads-azdo-sync --version

# Test with pipx (isolated)
pipx install dist/beads_azdo_sync-0.1.0-py3-none-any.whl
beads-azdo-sync --version
```

## Debugging

### Enable Verbose Logging

```bash
beads-azdo-sync push --verbose
```

### Check Configuration Sources

```bash
# See where each config value comes from
beads-azdo-sync config list

# Output shows source for each value:
# azure_devops_pat: ***...xyz (from global)
# azure_devops_org: MyOrg (from project)
# azure_devops_project: MyProject (from project)
```

### Inspect Sync State

```bash
cat .beads/azdo_sync_state.json | python -m json.tool
```

### Test Azure DevOps API Connection

```python
from beads_azdo_sync.azdo_client import AzureDevOpsClient

client = AzureDevOpsClient()
states = client.get_work_item_states()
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

### "Azure DevOps PAT not provided"

```bash
# Use interactive setup (recommended)
beads-azdo-sync init

# Or set via environment
export AZURE_DEVOPS_PAT=your_pat_here

# Or via config
beads-azdo-sync config set azure_devops_pat YOUR_PAT --global
```

### "Could not auto-detect Beads JSONL path"

Make sure you're in a directory with `.beads/` or specify the path:

```bash
beads-azdo-sync push --beads-jsonl /path/to/.beads/issues.jsonl
```

### "Organization or project not configured"

Verify your Azure DevOps organization and project names:

```bash
beads-azdo-sync config set azure_devops_org YOUR_ORG
beads-azdo-sync config set azure_devops_project YOUR_PROJECT
```

### Tests Failing with Import Errors

Make sure dev dependencies are installed:

```bash
uv sync --all-extras
```
