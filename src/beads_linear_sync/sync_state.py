"""Sync state management for Beads to Linear synchronization."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from .exceptions import LinearSyncError
from .logger import get_logger


class SyncState:
    """Manages sync state persistence for Beads-Linear synchronization.

    Tracks:
    - last_sync_timestamp: ISO timestamp of last successful sync
    - issue_hashes: dict mapping beads_id -> SHA256 hash of issue content
    - linear_mappings: dict mapping beads_id -> linear_issue_id (backup of external_ref)
    - last_beads_push_hash: Combined hash of all Beads issues from last push (for no-change detection)
    """

    def __init__(self, state_file: Path | str = ".beads/linear_sync_state.json") -> None:
        """Initialize SyncState.

        Args:
            state_file: Path to the state file (default: .beads/linear_sync_state.json)
        """
        self.state_file = Path(state_file)
        self.last_sync_timestamp: str | None = None
        self.issue_hashes: dict[str, str] = {}
        self.linear_mappings: dict[str, str] = {}
        self.last_beads_push_hash: str | None = None
        self.logger = get_logger(f"{__name__}.SyncState")

    def load(self) -> None:
        """Load state from file.

        If the file doesn't exist, initializes with empty state.
        Handles file not found gracefully by returning fresh state.
        """
        if not self.state_file.exists():
            # Initialize with empty state
            self.logger.debug(f"State file does not exist: {self.state_file}")
            self.last_sync_timestamp = None
            self.issue_hashes = {}
            self.linear_mappings = {}
            self.last_beads_push_hash = None
            return

        try:
            with open(self.state_file, encoding="utf-8") as f:
                data = json.load(f)

            self.last_sync_timestamp = data.get("last_sync_timestamp")
            self.issue_hashes = data.get("issue_hashes", {})
            self.linear_mappings = data.get("linear_mappings", {})
            self.last_beads_push_hash = data.get("last_beads_push_hash")

            self.logger.debug(
                f"Loaded state from {self.state_file}: "
                f"{len(self.issue_hashes)} issue hashes, "
                f"{len(self.linear_mappings)} mappings"
            )

        except json.JSONDecodeError as e:
            # If file is corrupted or unreadable, start with fresh state
            self.logger.warning(
                f"Could not parse state file {self.state_file}: {e}. Starting with fresh state."
            )
            self.last_sync_timestamp = None
            self.issue_hashes = {}
            self.linear_mappings = {}
            self.last_beads_push_hash = None
        except OSError as e:
            # If file is unreadable, start with fresh state
            self.logger.warning(
                f"Could not read state file {self.state_file}: {e}. Starting with fresh state."
            )
            self.last_sync_timestamp = None
            self.issue_hashes = {}
            self.linear_mappings = {}
            self.last_beads_push_hash = None

    def save(self) -> None:
        """Persist state to file.

        Creates the parent directory if it doesn't exist.

        Raises:
            LinearSyncError: If state file cannot be written
        """
        # Ensure parent directory exists
        self.state_file.parent.mkdir(parents=True, exist_ok=True)

        data = {
            "last_sync_timestamp": self.last_sync_timestamp,
            "issue_hashes": self.issue_hashes,
            "linear_mappings": self.linear_mappings,
            "last_beads_push_hash": self.last_beads_push_hash,
        }

        # Write atomically by writing to temp file then renaming
        temp_file = self.state_file.with_suffix(".tmp")
        try:
            with open(temp_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

            # Atomic rename
            temp_file.replace(self.state_file)
            self.logger.debug(f"Saved state to {self.state_file}")
        except OSError as e:
            # Clean up temp file if something went wrong
            if temp_file.exists():
                temp_file.unlink()
            self.logger.error(f"Failed to save state file: {e}")
            raise LinearSyncError(f"Failed to save state file: {self.state_file}") from e

    def get_issue_hash(self, beads_id: str) -> str | None:
        """Get the stored hash for a Beads issue.

        Args:
            beads_id: Beads issue ID

        Returns:
            SHA256 hash string or None if not found
        """
        return self.issue_hashes.get(beads_id)

    def set_issue_hash(self, beads_id: str, hash_value: str) -> None:
        """Set the hash for a Beads issue.

        Args:
            beads_id: Beads issue ID
            hash_value: SHA256 hash string
        """
        self.issue_hashes[beads_id] = hash_value

    def compute_issue_hash(self, issue_dict: Mapping[str, Any]) -> str:
        """Compute SHA256 hash of relevant issue fields.

        Only includes fields that matter for sync to avoid false positives
        from metadata changes.

        Args:
            issue_dict: Beads issue dictionary

        Returns:
            SHA256 hash as hex string
        """
        # Extract only the fields that matter for sync
        relevant_fields = {
            "id": issue_dict.get("id", ""),
            "title": issue_dict.get("title", ""),
            "status": issue_dict.get("status", ""),
            "description": issue_dict.get("description", ""),
            "priority": issue_dict.get("priority", 2),  # Default priority is 2
            # Don't include updated_at or other metadata that changes frequently
            # but doesn't affect sync content
        }

        # Convert to stable JSON string for hashing
        # Sort keys for deterministic output
        stable_json = json.dumps(relevant_fields, sort_keys=True, ensure_ascii=False)

        # Compute SHA256 hash
        hash_obj = hashlib.sha256(stable_json.encode("utf-8"))
        return hash_obj.hexdigest()

    def has_changed(self, beads_id: str, issue_dict: Mapping[str, Any]) -> bool:
        """Check if issue has changed since last sync.

        Compares current hash vs stored hash.

        Args:
            beads_id: Beads issue ID
            issue_dict: Current Beads issue dictionary

        Returns:
            True if issue has changed or no previous hash exists, False otherwise
        """
        stored_hash = self.get_issue_hash(beads_id)
        if stored_hash is None:
            # No previous hash - treat as changed
            return True

        current_hash = self.compute_issue_hash(issue_dict)
        return current_hash != stored_hash

    def get_last_sync(self) -> datetime | None:
        """Get the last sync timestamp.

        Returns:
            datetime object or None if never synced
        """
        if self.last_sync_timestamp is None:
            return None

        try:
            return datetime.fromisoformat(self.last_sync_timestamp)
        except (ValueError, TypeError):
            # Invalid timestamp format
            return None

    def set_last_sync(self, timestamp: datetime) -> None:
        """Set the last sync timestamp.

        Args:
            timestamp: datetime object to set as last sync time
        """
        self.last_sync_timestamp = timestamp.isoformat()

    def get_linear_mapping(self, beads_id: str) -> str | None:
        """Get the Linear issue ID for a Beads issue.

        Args:
            beads_id: Beads issue ID

        Returns:
            Linear issue ID or None if not mapped
        """
        return self.linear_mappings.get(beads_id)

    def set_linear_mapping(self, beads_id: str, linear_issue_id: str) -> None:
        """Set the Linear issue mapping for a Beads issue.

        Args:
            beads_id: Beads issue ID
            linear_issue_id: Linear issue ID
        """
        self.linear_mappings[beads_id] = linear_issue_id

    def remove_linear_mapping(self, beads_id: str) -> None:
        """Remove the Linear issue mapping for a Beads issue.

        Args:
            beads_id: Beads issue ID
        """
        self.linear_mappings.pop(beads_id, None)

    def compute_combined_hash(self, beads_issues: Sequence[Mapping[str, Any]]) -> str:
        """Compute a combined hash of all Beads issues.

        This is used to detect if any issues have changed since the last push,
        allowing us to skip the sync entirely if nothing has changed.

        Args:
            beads_issues: List of Beads issue dictionaries

        Returns:
            SHA256 hash as hex string representing the combined state of all issues
        """
        # Sort issues by ID for deterministic ordering
        sorted_issues = sorted(beads_issues, key=lambda issue: issue.get("id", ""))

        # Compute individual hashes and combine them
        individual_hashes = [self.compute_issue_hash(issue) for issue in sorted_issues]

        # Join all hashes and hash the result
        combined_hash_input = "".join(individual_hashes)
        hash_obj = hashlib.sha256(combined_hash_input.encode("utf-8"))
        return hash_obj.hexdigest()

    def should_skip_push(self, beads_issues: Sequence[Mapping[str, Any]]) -> bool:
        """Check if push operation should be skipped due to no changes.

        Compares the combined hash of current issues with the stored hash
        from the last successful push.

        Args:
            beads_issues: List of current Beads issue dictionaries

        Returns:
            True if no changes detected and push can be skipped, False otherwise
        """
        # If no previous push hash exists, we must push
        if self.last_beads_push_hash is None:
            return False

        # Compute current combined hash
        current_hash = self.compute_combined_hash(beads_issues)

        # Compare with stored hash
        return current_hash == self.last_beads_push_hash

    def update_push_hash(self, beads_issues: Sequence[Mapping[str, Any]]) -> None:
        """Update the stored push hash after a successful push.

        Args:
            beads_issues: List of Beads issue dictionaries that were pushed
        """
        self.last_beads_push_hash = self.compute_combined_hash(beads_issues)
