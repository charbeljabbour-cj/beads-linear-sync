"""Sync state management for Beads to Azure DevOps synchronization.

This module provides minimal sync state tracking. Beads is the single source
of truth for all issue data and mappings (via external_ref). The sync state
only tracks timestamps for incremental sync optimization.
"""

import json
from datetime import datetime
from pathlib import Path

from .exceptions import AzureDevOpsSyncError
from .logger import get_logger


class SyncState:
    """Manages sync state persistence for Beads-Azure DevOps synchronization.

    This is a minimal state tracker. Beads issues are the source of truth:
    - Issue content lives in Beads
    - Azure DevOps mappings are stored in Beads external_ref field
    - This class only tracks the last sync timestamp for optimization

    Tracks:
    - last_sync_timestamp: ISO timestamp of last successful sync
    """

    def __init__(self, state_file: Path | str = ".beads/azdo_sync_state.json") -> None:
        """Initialize SyncState.

        Args:
            state_file: Path to the state file (default: .beads/azdo_sync_state.json)
        """
        self.state_file = Path(state_file)
        self.last_sync_timestamp: str | None = None
        self.logger = get_logger(f"{__name__}.SyncState")

    def load(self) -> None:
        """Load state from file.

        If the file doesn't exist, initializes with empty state.
        Handles file not found gracefully by returning fresh state.
        """
        if not self.state_file.exists():
            self.logger.debug(f"State file does not exist: {self.state_file}")
            self.last_sync_timestamp = None
            return

        try:
            with open(self.state_file, encoding="utf-8") as f:
                data = json.load(f)

            self.last_sync_timestamp = data.get("last_sync_timestamp")
            self.logger.debug(
                f"Loaded state from {self.state_file}: last_sync={self.last_sync_timestamp}"
            )

        except json.JSONDecodeError as e:
            self.logger.warning(
                f"Could not parse state file {self.state_file}: {e}. Starting fresh."
            )
            self.last_sync_timestamp = None
        except OSError as e:
            self.logger.warning(
                f"Could not read state file {self.state_file}: {e}. Starting fresh."
            )
            self.last_sync_timestamp = None

    def save(self) -> None:
        """Persist state to file.

        Creates the parent directory if it doesn't exist.

        Raises:
            LinearSyncError: If state file cannot be written
        """
        self.state_file.parent.mkdir(parents=True, exist_ok=True)

        data = {
            "last_sync_timestamp": self.last_sync_timestamp,
        }

        temp_file = self.state_file.with_suffix(".tmp")
        try:
            with open(temp_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)

            temp_file.replace(self.state_file)
            self.logger.debug(f"Saved state to {self.state_file}")
        except OSError as e:
            if temp_file.exists():
                temp_file.unlink()
            self.logger.error(f"Failed to save state file: {e}")
            raise AzureDevOpsSyncError(f"Failed to save state file: {self.state_file}") from e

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
            return None

    def set_last_sync(self, timestamp: datetime) -> None:
        """Set the last sync timestamp.

        Args:
            timestamp: datetime object to set as last sync time
        """
        self.last_sync_timestamp = timestamp.isoformat()
