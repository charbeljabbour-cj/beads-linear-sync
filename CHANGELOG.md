# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- **BREAKING: Migrated from Linear to Azure DevOps**: Complete migration from Linear API to Azure DevOps REST API
  - Replaced Linear GraphQL client with Azure DevOps REST API client
  - Updated authentication from Linear API keys to Azure DevOps Personal Access Tokens (PAT)
  - Changed configuration from `LINEAR_*` environment variables to `AZURE_DEVOPS_*` variables
  - Updated external reference format from `linear:<issueId>` to `azdo:<WorkItemId>`
  - Migrated work item type mapping to support Azure DevOps work item types (Epic, Feature, User Story, Task, Bug)
  - Updated status mapping to use Azure DevOps workflow states (New, Active, Resolved, Closed, Removed)

### Added

- **Azure DevOps REST API client**: Full support for Azure DevOps Work Items API v7.1
  - PAT-based authentication with Basic auth
  - Work item creation, updates, and querying via REST API
  - Dynamic work item state fetching and mapping
  - Support for all Azure DevOps process templates (Agile, Scrum, Basic, CMMI)
- **Environment variable configuration**:
  - `AZURE_DEVOPS_PAT` - Personal Access Token for authentication
  - `AZURE_DEVOPS_ORG` - Organization name
  - `AZURE_DEVOPS_PROJECT` - Project name

### Migration Notes

To migrate from the Linear-based version:
1. Update environment variables from `LINEAR_*` to `AZURE_DEVOPS_*`
2. Update external references in `.beads/issues.jsonl` from `linear:` to `azdo:` format
3. Run `beads-azdo-sync init` to set up new hooks
4. Existing sync state will be reset during first sync

## [0.1.0] - 2024-12-13

### Added

- **CLI with subcommands**: Modern CLI interface with `push`, `pull`, `sync`, `status`, `init`, and `config` commands
- **Two-way sync**: Bidirectional synchronization between Beads and Azure DevOps with "last writer wins" conflict resolution
- **Push sync**: One-way sync from Beads to Azure DevOps, creating and updating issues
- **Pull sync**: One-way sync from Azure DevOps to Beads, updating local issues with remote changes
- **Project initialization**: `init` command to set up Claude Code hooks for automatic syncing
- **Hierarchical configuration**: Config system with environment variables, project config, and global config support
- **Config management**: `config` command with get/set/list/path/keys subcommands
- **Status reporting**: `status` command showing sync statistics and configuration
- **Dry-run mode**: Preview changes without applying them using `--dry-run` flag
- **Short alias**: `bls` command alias for convenience
- **Azure DevOps API client**: REST API client for Azure DevOps with issue CRUD operations
- **State tracking**: Sync state persistence with timestamps and hashes for incremental updates
- **Status mapping**: Automatic mapping between Beads statuses and Azure DevOps workflow states
- **Backward compatibility**: Support for legacy `--mode push` and `--mode pull-push` flags

### Technical

- Python 3.11+ support with full type hints
- Strict type checking with Pyright
- Linting with Ruff
- 70+ unit tests with pytest
- MIT license

[Unreleased]: https://github.com/Techify/beads-linear-sync/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Techify/beads-linear-sync/releases/tag/v0.1.0
