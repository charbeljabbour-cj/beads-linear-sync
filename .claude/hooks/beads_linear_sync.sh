#!/bin/bash
# Beads to Linear sync hook - runs after Claude Code sessions
#
# This script is triggered by Claude Code's Stop hook to sync Beads issues to Linear.
# It gracefully handles errors to avoid breaking Claude Code's workflow.

set -e  # Exit on error, but we'll catch errors below

# Function to log messages
log() {
    echo "[beads-linear-sync] $1"
}

# Check for required environment variable
if [ -z "$LINEAR_API_KEY" ]; then
    log "Skipping sync: LINEAR_API_KEY not set"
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

# Run the sync
log "Starting Beads → Linear sync..."
if uv run python -m beads_linear_sync.cli --mode push; then
    log "Sync completed successfully"
else
    SYNC_EXIT_CODE=$?
    log "Sync failed with exit code $SYNC_EXIT_CODE"
    log "Note: This is non-fatal - Claude Code will continue normally"
fi

# Always exit 0 to not block Claude Code
exit 0
