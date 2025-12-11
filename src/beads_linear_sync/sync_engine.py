"""Sync engine for Beads to Linear synchronization.

This module implements Phase 1: one-way push from Beads to Linear.
- Creates new Linear issues for unmapped Beads issues
- Updates existing Linear issues when Beads content changes
- Writes external_ref back to Beads after successful sync
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .beads_store import BeadsIssue, BeadsStore
from .exceptions import LinearSyncError
from .linear_client import LinearClient
from .logger import get_logger
from .status_mapping import beads_status_to_linear_state_with_fallback
from .sync_state import SyncState


@dataclass
class SyncResult:
    """Result of a sync operation."""

    created: list[str] = field(default_factory=lambda: [])  # Beads IDs of created issues
    updated: list[str] = field(default_factory=lambda: [])  # Beads IDs of updated issues
    skipped: list[str] = field(default_factory=lambda: [])  # Beads IDs skipped (no changes)
    failed: list[tuple[str, str]] = field(default_factory=lambda: [])  # (Beads ID, error)

    @property
    def total_processed(self) -> int:
        """Total number of issues processed."""
        return len(self.created) + len(self.updated) + len(self.skipped) + len(self.failed)

    @property
    def success_count(self) -> int:
        """Number of successfully synced issues."""
        return len(self.created) + len(self.updated)

    def summary(self) -> str:
        """Return a human-readable summary."""
        lines = [
            f"Created: {len(self.created)}",
            f"Updated: {len(self.updated)}",
            f"Skipped: {len(self.skipped)}",
            f"Failed: {len(self.failed)}",
        ]
        return ", ".join(lines)


class SyncEngine:
    """Engine for syncing Beads issues to Linear.

    This implements Phase 1: one-way push sync from Beads to Linear.
    """

    def __init__(
        self,
        beads_store: BeadsStore,
        linear_client: LinearClient,
        sync_state: SyncState,
        dry_run: bool = False,
    ) -> None:
        """Initialize the sync engine.

        Args:
            beads_store: BeadsStore instance for reading/writing Beads issues
            linear_client: LinearClient instance for Linear API calls
            sync_state: SyncState instance for tracking sync state
            dry_run: If True, don't make any actual changes
        """
        self.beads_store = beads_store
        self.linear_client = linear_client
        self.sync_state = sync_state
        self.dry_run = dry_run
        self.logger = get_logger(f"{__name__}.SyncEngine")

        # Cache workflow states on first use
        self._workflow_states: dict[str, str] | None = None

    @property
    def workflow_states(self) -> dict[str, str]:
        """Get cached workflow states from Linear."""
        if self._workflow_states is None:
            self.logger.debug("Fetching Linear workflow states")
            self._workflow_states = self.linear_client.get_workflow_states()
            self.logger.info(f"Loaded {len(self._workflow_states)} workflow states")
        return self._workflow_states

    def push(self) -> SyncResult:
        """Push Beads issues to Linear (Phase 1).

        For each Beads issue:
        1. Check if it has an external_ref (already mapped to Linear)
        2. If mapped, check if content changed and update Linear if needed
        3. If not mapped, create new Linear issue and set external_ref

        Returns:
            SyncResult with counts of created, updated, skipped, and failed issues
        """
        result = SyncResult()

        # Load sync state
        self.sync_state.load()

        # Read all Beads issues
        beads_issues = self.beads_store.read_issues()
        self.logger.info(f"Found {len(beads_issues)} Beads issues to process")

        # Check if we can skip the entire push (no changes)
        if self.sync_state.should_skip_push(beads_issues):
            self.logger.info("No changes detected since last push, skipping sync")
            for issue in beads_issues:
                result.skipped.append(issue.get("id", "unknown"))
            return result

        # Process each issue
        for issue in beads_issues:
            beads_id = issue.get("id")
            if not beads_id:
                self.logger.warning("Skipping issue without ID")
                continue

            try:
                synced = self._sync_issue(issue, result)
                if synced:
                    # Update the hash for this issue
                    current_hash = self.sync_state.compute_issue_hash(issue)
                    self.sync_state.set_issue_hash(beads_id, current_hash)
            except Exception as e:
                self.logger.error(f"Failed to sync issue {beads_id}: {e}")
                result.failed.append((beads_id, str(e)))

        # Update sync state
        if not self.dry_run and result.success_count > 0:
            self.sync_state.set_last_sync(datetime.now(UTC))
            self.sync_state.update_push_hash(beads_issues)
            self.sync_state.save()
            self.logger.info("Sync state saved")

        self.logger.info(f"Push complete: {result.summary()}")
        return result

    def _sync_issue(self, issue: BeadsIssue, result: SyncResult) -> bool:
        """Sync a single Beads issue to Linear.

        Args:
            issue: Beads issue to sync
            result: SyncResult to update

        Returns:
            True if issue was synced (created or updated), False if skipped
        """
        beads_id = issue.get("id", "unknown")
        title = issue.get("title", "Untitled")
        external_ref = issue.get("external_ref")

        self.logger.debug(f"Processing issue {beads_id}: {title}")

        # Check if already mapped to Linear
        linear_id = self._extract_linear_id(external_ref)

        if linear_id:
            # Issue already mapped - check if needs update
            return self._update_linear_issue(issue, linear_id, result)
        else:
            # New issue - create in Linear
            return self._create_linear_issue(issue, result)

    def _extract_linear_id(self, external_ref: str | None) -> str | None:
        """Extract Linear issue ID from external_ref.

        Args:
            external_ref: External reference string (e.g., "linear:abc123")

        Returns:
            Linear issue ID or None if not a Linear reference
        """
        if not external_ref:
            return None

        if external_ref.startswith("linear:"):
            return external_ref[7:]  # Strip "linear:" prefix

        return None

    def _create_linear_issue(self, issue: BeadsIssue, result: SyncResult) -> bool:
        """Create a new Linear issue for a Beads issue.

        Args:
            issue: Beads issue to create in Linear
            result: SyncResult to update

        Returns:
            True if created successfully
        """
        beads_id = issue.get("id", "unknown")
        title = issue.get("title", "Untitled")
        description = issue.get("description", "")
        status = issue.get("status", "open")
        priority = issue.get("priority", 2)

        # Map Beads status to Linear state ID
        state_id = beads_status_to_linear_state_with_fallback(status, self.workflow_states)

        self.logger.info(f"Creating Linear issue for Beads {beads_id}: {title}")

        if self.dry_run:
            self.logger.info(f"[DRY-RUN] Would create Linear issue: {title}")
            result.created.append(beads_id)
            return True

        try:
            # Create issue in Linear
            linear_issue = self.linear_client.create_issue(
                title=title,
                description=self._format_description(description, beads_id),
                state_id=state_id,
                priority=self._map_priority(priority),
            )

            linear_id = linear_issue["id"]
            linear_identifier = linear_issue["identifier"]

            self.logger.info(f"Created Linear issue {linear_identifier} (ID: {linear_id})")

            # Update Beads issue with external_ref
            self._update_beads_external_ref(issue, linear_id)

            # Track mapping in sync state
            self.sync_state.set_linear_mapping(beads_id, linear_id)

            result.created.append(beads_id)
            return True

        except Exception as e:
            raise LinearSyncError(f"Failed to create Linear issue for {beads_id}") from e

    def _update_linear_issue(
        self, issue: BeadsIssue, linear_id: str, result: SyncResult
    ) -> bool:
        """Update an existing Linear issue if Beads content changed.

        Args:
            issue: Beads issue to sync
            linear_id: Linear issue ID to update
            result: SyncResult to update

        Returns:
            True if updated, False if skipped (no changes)
        """
        beads_id = issue.get("id", "unknown")

        # Check if issue has changed since last sync
        if not self.sync_state.has_changed(beads_id, issue):
            self.logger.debug(f"Issue {beads_id} unchanged, skipping")
            result.skipped.append(beads_id)
            return False

        title = issue.get("title", "Untitled")
        description = issue.get("description", "")
        status = issue.get("status", "open")
        priority = issue.get("priority", 2)

        # Map Beads status to Linear state ID
        state_id = beads_status_to_linear_state_with_fallback(status, self.workflow_states)

        self.logger.info(f"Updating Linear issue {linear_id} from Beads {beads_id}")

        if self.dry_run:
            self.logger.info(f"[DRY-RUN] Would update Linear issue {linear_id}: {title}")
            result.updated.append(beads_id)
            return True

        try:
            self.linear_client.update_issue(
                issue_id=linear_id,
                title=title,
                description=self._format_description(description, beads_id),
                state_id=state_id,
                priority=self._map_priority(priority),
            )

            self.logger.info(f"Updated Linear issue {linear_id}")
            result.updated.append(beads_id)
            return True

        except Exception as e:
            raise LinearSyncError(f"Failed to update Linear issue {linear_id}") from e

    def _update_beads_external_ref(self, issue: BeadsIssue, linear_id: str) -> None:
        """Update Beads issue with Linear external_ref.

        Args:
            issue: Beads issue to update
            linear_id: Linear issue ID to set as external_ref
        """
        beads_id = issue.get("id", "unknown")
        external_ref = f"linear:{linear_id}"

        self.logger.debug(f"Setting external_ref for {beads_id}: {external_ref}")

        # Update the issue dict
        issue["external_ref"] = external_ref

        # Write back to Beads store
        self.beads_store.write_issue(issue)

        self.logger.info(f"Updated Beads issue {beads_id} with external_ref: {external_ref}")

    def _format_description(self, description: str, beads_id: str) -> str:
        """Format description with Beads reference.

        Args:
            description: Original description
            beads_id: Beads issue ID

        Returns:
            Formatted description with Beads reference footer
        """
        footer = f"\n\n---\n_Synced from Beads: `{beads_id}`_"

        if description:
            return description + footer
        return "_No description_" + footer

    def _map_priority(self, beads_priority: int) -> int:
        """Map Beads priority to Linear priority.

        Beads uses 0-4 (0=critical, 4=backlog)
        Linear uses 0-4 (0=no priority, 1=urgent, 2=high, 3=medium, 4=low)

        We map directly since the scales are similar.

        Args:
            beads_priority: Beads priority (0-4)

        Returns:
            Linear priority (0-4)
        """
        # Beads 0 (critical) → Linear 1 (urgent)
        # Beads 1 (high) → Linear 2 (high)
        # Beads 2 (medium) → Linear 3 (medium)
        # Beads 3 (low) → Linear 4 (low)
        # Beads 4 (backlog) → Linear 0 (no priority)

        if beads_priority == 0:
            return 1  # Urgent
        elif beads_priority == 4:
            return 0  # No priority (backlog)
        else:
            return beads_priority + 1  # Shift by 1


def create_sync_engine(
    beads_jsonl: Path | None = None,
    state_file: Path | None = None,
    dry_run: bool = False,
    linear_client: LinearClient | None = None,
) -> SyncEngine:
    """Factory function to create a configured SyncEngine.

    Args:
        beads_jsonl: Path to Beads JSONL file (auto-detects if None)
        state_file: Path to sync state file (defaults to .beads/linear_sync_state.json)
        dry_run: If True, don't make actual changes
        linear_client: Optional pre-configured LinearClient (created if None)

    Returns:
        Configured SyncEngine instance

    Raises:
        ConfigurationError: If Beads path cannot be detected or Linear API key missing
    """
    from .exceptions import ConfigurationError

    logger = get_logger(__name__)

    # Setup BeadsStore
    if beads_jsonl:
        beads_dir = beads_jsonl.parent
    else:
        detected = BeadsStore.detect_jsonl_path()
        if not detected:
            raise ConfigurationError("Could not auto-detect Beads JSONL path")
        beads_dir = detected.parent
        logger.debug(f"Auto-detected Beads directory: {beads_dir}")

    beads_store = BeadsStore(beads_dir)

    # Setup LinearClient (required even for dry-run to fetch workflow states)
    if linear_client is None:
        linear_client = LinearClient()

    # Setup SyncState
    state_path = state_file or Path(".beads/linear_sync_state.json")
    sync_state = SyncState(state_path)

    return SyncEngine(
        beads_store=beads_store,
        linear_client=linear_client,
        sync_state=sync_state,
        dry_run=dry_run,
    )
