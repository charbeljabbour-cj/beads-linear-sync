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
from .conflict_resolver import resolve_conflict
from .exceptions import LinearSyncError
from .linear_client import LinearAPIError, LinearClient, LinearIssue
from .logger import get_logger
from .status_mapping import beads_status_to_linear_state_with_fallback, linear_state_to_beads_status
from .sync_state import SyncState


@dataclass
class SyncResult:
    """Result of a sync operation."""

    created: list[str] = field(default_factory=lambda: [])  # Beads IDs of created issues
    updated: list[str] = field(default_factory=lambda: [])  # Beads IDs of updated issues
    skipped: list[str] = field(default_factory=lambda: [])  # Beads IDs skipped (no changes)
    failed: list[tuple[str, str]] = field(default_factory=lambda: [])  # (Beads ID, error)
    pulled: list[str] = field(default_factory=lambda: [])  # Beads IDs pulled from Linear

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
        if self.pulled:
            lines.insert(2, f"Pulled: {len(self.pulled)}")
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
        force: bool = False,
    ) -> None:
        """Initialize the sync engine.

        Args:
            beads_store: BeadsStore instance for reading/writing Beads issues
            linear_client: LinearClient instance for Linear API calls
            sync_state: SyncState instance for tracking sync state
            dry_run: If True, don't make any actual changes
            force: If True, force sync even if no changes detected
        """
        self.beads_store = beads_store
        self.linear_client = linear_client
        self.sync_state = sync_state
        self.dry_run = dry_run
        self.force = force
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
        if not self.force and self.sync_state.should_skip_push(beads_issues):
            self.logger.info("No changes detected since last push, skipping sync")
            self.logger.info("Use --force to sync anyway")
            for issue in beads_issues:
                result.skipped.append(issue.get("id", "unknown"))
            return result

        if self.force:
            self.logger.info("Force mode enabled - syncing all issues")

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

    def pull(self) -> SyncResult:
        """Pull changes from Linear to Beads (Phase 2).

        For each Linear issue that has been updated:
        1. Find matching Beads issue via external_ref mapping
        2. Use conflict resolution to determine if Linear or Beads wins
        3. If Linear wins, update Beads issue with Linear's data
        4. Update sync state after successful pull

        Returns:
            SyncResult with counts of pulled, skipped, and failed issues
        """
        result = SyncResult()

        # Load sync state
        self.sync_state.load()

        # Get last sync timestamp
        last_sync = self.sync_state.get_last_sync()
        if last_sync is None:
            # First sync - use epoch as starting point
            last_sync = datetime.fromtimestamp(0, tz=UTC)
            self.logger.info("No previous sync found, fetching all Linear issues")
        else:
            self.logger.info(f"Fetching Linear issues updated since {last_sync.isoformat()}")

        # Fetch Linear issues updated since last sync
        try:
            linear_issues = self.linear_client.fetch_issues_updated_since(last_sync)
            self.logger.info(f"Found {len(linear_issues)} Linear issues to process")
        except Exception as e:
            self.logger.error(f"Failed to fetch Linear issues: {e}")
            raise LinearSyncError(f"Failed to fetch Linear issues: {e}") from e

        # Build reverse mapping: linear_id -> beads_id
        beads_issues = self.beads_store.read_issues()
        linear_to_beads: dict[str, str] = {}
        for beads_issue in beads_issues:
            external_ref = beads_issue.get("external_ref")
            linear_id = self._extract_linear_id(external_ref)
            if linear_id:
                beads_id = beads_issue.get("id", "")
                if beads_id:
                    linear_to_beads[linear_id] = beads_id

        self.logger.debug(f"Built reverse mapping for {len(linear_to_beads)} Linear issues")

        # Process each Linear issue
        for linear_issue in linear_issues:
            linear_id = linear_issue["id"]
            linear_identifier = linear_issue["identifier"]

            # Find matching Beads issue
            beads_id = linear_to_beads.get(linear_id)
            if not beads_id:
                self.logger.debug(
                    f"Linear issue {linear_identifier} has no matching Beads issue, skipping"
                )
                continue

            # Get Beads issue
            beads_issue = self.beads_store.get_issue_by_id(beads_id)
            if not beads_issue:
                self.logger.warning(
                    f"Beads issue {beads_id} not found (mapped from Linear {linear_identifier})"
                )
                result.failed.append((beads_id, "Beads issue not found"))
                continue

            try:
                self._pull_issue(beads_issue, linear_issue, result)
            except Exception as e:
                self.logger.error(f"Failed to pull issue {beads_id} from Linear: {e}")
                result.failed.append((beads_id, str(e)))

        # Update sync state
        if not self.dry_run and len(result.pulled) > 0:
            self.sync_state.set_last_sync(datetime.now(UTC))
            self.sync_state.save()
            self.logger.info("Sync state saved after pull")

        self.logger.info(f"Pull complete: {result.summary()}")
        return result

    def _pull_issue(
        self, beads_issue: BeadsIssue, linear_issue: LinearIssue, result: SyncResult
    ) -> None:
        """Pull a single Linear issue to Beads if Linear wins conflict resolution.

        Args:
            beads_issue: Beads issue to potentially update
            linear_issue: Linear issue data
            result: SyncResult to update
        """
        beads_id = beads_issue.get("id", "unknown")
        linear_identifier = linear_issue["identifier"]

        # Get timestamps for conflict resolution
        beads_updated_at = beads_issue.get("updated_at")
        linear_updated_at = linear_issue["updatedAt"]

        # Resolve conflict
        winner = resolve_conflict(beads_updated_at, linear_updated_at)

        if winner == "beads":
            self.logger.debug(
                f"Beads issue {beads_id} is newer than Linear {linear_identifier}, skipping pull"
            )
            result.skipped.append(beads_id)
            return

        # Linear wins - update Beads
        self.logger.info(
            f"Linear issue {linear_identifier} is newer, updating Beads issue {beads_id}"
        )

        if self.dry_run:
            self.logger.info(
                f"[DRY-RUN] Would update Beads issue {beads_id} from Linear {linear_identifier}"
            )
            result.pulled.append(beads_id)
            return

        # Update Beads issue with Linear data
        beads_issue["title"] = linear_issue["title"]
        beads_issue["description"] = linear_issue.get("description") or ""
        beads_issue["updated_at"] = linear_updated_at

        # Map Linear state to Beads status
        linear_state_name = linear_issue["state"]["name"]
        beads_status = linear_state_to_beads_status(linear_state_name)

        if beads_status:
            beads_issue["status"] = beads_status
        else:
            self.logger.warning(
                f"Unknown Linear state '{linear_state_name}' for issue {linear_identifier}, "
                f"keeping Beads status as '{beads_issue.get('status', 'open')}'"
            )

        # Write updated issue back to Beads
        try:
            self.beads_store.write_issue(beads_issue)
            self.logger.info(f"Updated Beads issue {beads_id} from Linear {linear_identifier}")
            result.pulled.append(beads_id)

            # Update issue hash in sync state
            current_hash = self.sync_state.compute_issue_hash(beads_issue)
            self.sync_state.set_issue_hash(beads_id, current_hash)

        except Exception as e:
            raise LinearSyncError(f"Failed to write Beads issue {beads_id}") from e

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

    def _update_linear_issue(self, issue: BeadsIssue, linear_id: str, result: SyncResult) -> bool:
        """Update an existing Linear issue if Beads content changed.

        If the Linear issue was deleted, clears the mapping and re-creates it.

        Args:
            issue: Beads issue to sync
            linear_id: Linear issue ID to update
            result: SyncResult to update

        Returns:
            True if updated/created, False if skipped (no changes)
        """
        beads_id = issue.get("id", "unknown")

        # Check if issue has changed since last sync (skip if force mode)
        if not self.force and not self.sync_state.has_changed(beads_id, issue):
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

        except LinearAPIError as e:
            # Check if the issue was deleted from Linear (404 or similar error)
            error_msg = str(e).lower()
            if "not found" in error_msg or "404" in error_msg or "entity not found" in error_msg:
                self.logger.warning(
                    f"Linear issue {linear_id} not found (may have been deleted). "
                    f"Re-creating for Beads issue {beads_id}..."
                )
                # Clear the old mapping and external_ref
                self.sync_state.remove_linear_mapping(beads_id)
                issue.pop("external_ref", None)
                # Create a new Linear issue
                return self._create_linear_issue(issue, result)
            else:
                raise LinearSyncError(f"Failed to update Linear issue {linear_id}") from e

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
    force: bool = False,
    linear_client: LinearClient | None = None,
) -> SyncEngine:
    """Factory function to create a configured SyncEngine.

    Args:
        beads_jsonl: Path to Beads JSONL file (auto-detects if None)
        state_file: Path to sync state file (defaults to .beads/linear_sync_state.json)
        dry_run: If True, don't make actual changes
        force: If True, force sync even if no changes detected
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
        force=force,
    )
