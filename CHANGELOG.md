# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2024-12-13

### Added

- **CLI with subcommands**: Modern CLI interface with `push`, `pull`, `sync`, `status`, `init`, and `config` commands
- **Two-way sync**: Bidirectional synchronization between Beads and Linear with "last writer wins" conflict resolution
- **Push sync**: One-way sync from Beads to Linear, creating and updating issues
- **Pull sync**: One-way sync from Linear to Beads, updating local issues with remote changes
- **Project initialization**: `init` command to set up Claude Code hooks for automatic syncing
- **Hierarchical configuration**: Config system with environment variables, project config, and global config support
- **Config management**: `config` command with get/set/list/path/keys subcommands
- **Status reporting**: `status` command showing sync statistics and configuration
- **Dry-run mode**: Preview changes without applying them using `--dry-run` flag
- **Short alias**: `bls` command alias for convenience
- **Linear API client**: GraphQL client for Linear API with issue CRUD operations
- **State tracking**: Sync state persistence with timestamps and hashes for incremental updates
- **Status mapping**: Automatic mapping between Beads statuses and Linear workflow states
- **Backward compatibility**: Support for legacy `--mode push` and `--mode pull-push` flags

### Technical

- Python 3.11+ support with full type hints
- Strict type checking with Pyright
- Linting with Ruff
- 70+ unit tests with pytest
- MIT license

[Unreleased]: https://github.com/Techify/beads-linear-sync/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Techify/beads-linear-sync/releases/tag/v0.1.0
