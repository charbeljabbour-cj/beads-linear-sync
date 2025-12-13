"""Sync engine for Beads to Linear synchronization.

Beads is the single source of truth:
- Issue content lives in Beads
- Linear mappings stored in Beads external_ref field
- Sync state only tracks last_sync_timestamp for optimization

Push: Beads → Linear
- Issues without external_ref: create in Linear
- Issues with external_ref updated after last_sync: update in Linear

Pull: Linear → Beads
- Fetch Linear issues updated since last_sync
- Use conflict resolution (last writer wins) to update Beads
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

    created: list[str] = field(default_factory=lambda: [])
    updated: list[str] = field(default_factory=lambda: [])
    skipped: list[str] = field(default_factory=lambda: [])
    failed: list[tuple[str, str]] = field(default_factory=lambda: [])
    pulled: list[str] = field(default_factory=lambda: [])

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

    Beads is the single source of truth. This engine:
    - Reads issue data from Beads
    - Uses external_ref for Linear mappings
    - Uses updated_at for change detection
    """

    # Mapping of Beads issue_type to Linear label colors
    ISSUE_TYPE_COLORS: dict[str, str] = {
        "bug": "#EF4444",      # Red
        "feature": "#10B981",  # Green
        "task": "#3B82F6",     # Blue
        "epic": "#8B5CF6",     # Purple
        "chore": "#6B7280",    # Gray
    }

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
            sync_state: SyncState instance for tracking sync timestamp
            dry_run: If True, don't make any actual changes
            force: If True, sync all issues regardless of updated_at
        """
        self.beads_store = beads_store
        self.linear_client = linear_client
        self.sync_state = sync_state
        self.dry_run = dry_run
        self.force = force
        self.logger = get_logger(f"{__name__}.SyncEngine")

        # Cache workflow states on first use
        self._workflow_states: dict[str, str] | None = None

        # Cache labels (name -> id) on first use
        self._label_cache: dict[str, str] | None = None

    def _get_label_id(self, issue_type: str) -> str | None:
        """Get or create label ID for an issue type."""
        if not issue_type:
            return None

        issue_type_lower = issue_type.lower()
        if issue_type_lower not in self.ISSUE_TYPE_COLORS:
            self.logger.debug(f"Unknown issue type '{issue_type}', skipping label")
            return None

        if self._label_cache is None:
            self._label_cache = {}
            labels = self.linear_client.get_labels()
            for label in labels:
                self._label_cache[label["name"].lower()] = label["id"]
            self.logger.debug(f"Loaded {len(self._label_cache)} labels into cache")

        if issue_type_lower in self._label_cache:
            return self._label_cache[issue_type_lower]

        color = self.ISSUE_TYPE_COLORS[issue_type_lower]
        label_id = self.linear_client.get_or_create_label(issue_type_lower, color)
        self._label_cache[issue_type_lower] = label_id
        return label_id

    @property
    def workflow_states(self) -> dict[str, str]:
        """Get cached workflow states from Linear."""
        if self._workflow_states is None:
            self.logger.debug("Fetching Linear workflow states")
            self._workflow_states = self.linear_client.get_workflow_states()
            self.logger.info(f"Loaded {len(self._workflow_states)} workflow states")
        return self._workflow_states

    def push(self) -> SyncResult:
        """Push Beads issues to Linear.

        For each Beads issue:
        - No external_ref: create in Linear
        - Has external_ref and updated after last_sync (or --force): update in Linear
        - Has external_ref and not updated: skip

        Epics are processed first so their Linear IDs are available
        when processing child issues.

        Returns:
            SyncResult with operation counts
        """
        result = SyncResult()

        self.sync_state.load()
        last_sync = self.sync_state.get_last_sync()

        beads_issues = self.beads_store.read_issues()
        self.logger.info(f"Found {len(beads_issues)} Beads issues to process")

        if self.force:
            self.logger.info("Force mode enabled - syncing all issues")

        # Build lookup map for epic parent resolution
        beads_id_to_issue: dict[str, BeadsIssue] = {
            issue.get("id", ""): issue for issue in beads_issues if issue.get("id")
        }

        # Separate epics and non-epics (process epics first)
        epics = [i for i in beads_issues if i.get("issue_type", "").lower() == "epic"]
        non_epics = [i for i in beads_issues if i.get("issue_type", "").lower() != "epic"]

        self.logger.debug(f"Processing {len(epics)} epics first, then {len(non_epics)} other issues")

        # Phase 1: Process epics
        for issue in epics:
            beads_id = issue.get("id")
            if not beads_id:
                self.logger.warning("Skipping issue without ID")
                continue

            try:
                self._sync_issue(issue, result, last_sync)
            except Exception as e:
                self.logger.error(f"Failed to sync epic {beads_id}: {e}")
                result.failed.append((beads_id, str(e)))

        # Phase 2: Process non-epics with parent resolution
        for issue in non_epics:
            beads_id = issue.get("id")
            if not beads_id:
                self.logger.warning("Skipping issue without ID")
                continue

            try:
                parent_linear_id = self._find_epic_parent(issue, beads_id_to_issue)
                self._sync_issue(issue, result, last_sync, parent_linear_id)
            except Exception as e:
                self.logger.error(f"Failed to sync issue {beads_id}: {e}")
                result.failed.append((beads_id, str(e)))

        # Update sync timestamp
        if not self.dry_run and result.success_count > 0:
            self.sync_state.set_last_sync(datetime.now(UTC))
            self.sync_state.save()
            self.logger.info("Sync state saved")

        self.logger.info(f"Push complete: {result.summary()}")
        return result

    def _find_epic_parent(
        self, issue: BeadsIssue, beads_id_to_issue: dict[str, BeadsIssue]
    ) -> str | None:
        """Find the Linear ID of an epic parent for this issue."""
        dependencies = issue.get("dependencies", [])
        if not dependencies:
            return None

        for dep in dependencies:
            depends_on_id = dep.get("depends_on_id")
            if not depends_on_id:
                continue

            parent_issue = beads_id_to_issue.get(depends_on_id)
            if not parent_issue:
                continue

            if parent_issue.get("issue_type", "").lower() == "epic":
                parent_external_ref = parent_issue.get("external_ref")
                linear_id = self._extract_linear_id(parent_external_ref)
                if linear_id:
                    self.logger.debug(f"Found epic parent {depends_on_id} -> Linear {linear_id}")
                    return linear_id

        return None

    def _needs_sync(self, issue: BeadsIssue, last_sync: datetime | None) -> bool:
        """Check if issue needs to be synced based on updated_at.

        Args:
            issue: Beads issue to check
            last_sync: Timestamp of last sync, or None if never synced

        Returns:
            True if issue should be synced
        """
        # No external_ref means it's new
        if not issue.get("external_ref"):
            return True

        # Force mode syncs everything
        if self.force:
            return True

        # No previous sync means sync everything
        if last_sync is None:
            return True

        # Check if issue was updated after last sync
        updated_at_str = issue.get("updated_at")
        if not updated_at_str:
            # No updated_at, assume it needs sync
            return True

        try:
            updated_at = datetime.fromisoformat(updated_at_str)
            # Make timezone-aware if needed
            if updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=UTC)
            return updated_at > last_sync
        except (ValueError, TypeError):
            # Invalid timestamp, assume needs sync
            return True

    def pull(self) -> SyncResult:
        """Pull changes from Linear to Beads.

        For each Linear issue updated since last sync:
        1. Find matching Beads issue via external_ref
        2. Use conflict resolution to determine winner
        3. If Linear wins, update Beads

        Returns:
            SyncResult with operation counts
        """
        result = SyncResult()

        self.sync_state.load()
        last_sync = self.sync_state.get_last_sync()

        if last_sync is None:
            last_sync = datetime.fromtimestamp(0, tz=UTC)
            self.logger.info("No previous sync found, fetching all Linear issues")
        else:
            self.logger.info(f"Fetching Linear issues updated since {last_sync.isoformat()}")

        # Fetch Linear issues
        try:
            linear_issues = self.linear_client.fetch_issues_updated_since(last_sync)
            self.logger.info(f"Found {len(linear_issues)} Linear issues to process")
        except Exception as e:
            self.logger.error(f"Failed to fetch Linear issues: {e}")
            raise LinearSyncError(f"Failed to fetch Linear issues: {e}") from e

        # Build reverse mapping from Beads external_ref (source of truth)
        beads_issues = self.beads_store.read_issues()
        linear_to_beads: dict[str, BeadsIssue] = {}
        for beads_issue in beads_issues:
            external_ref = beads_issue.get("external_ref")
            linear_id = self._extract_linear_id(external_ref)
            if linear_id:
                linear_to_beads[linear_id] = beads_issue

        self.logger.debug(f"Built mapping for {len(linear_to_beads)} Beads issues with external_ref")

        # Process each Linear issue
        for linear_issue in linear_issues:
            linear_id = linear_issue["id"]
            linear_identifier = linear_issue["identifier"]

            beads_issue = linear_to_beads.get(linear_id)
            if not beads_issue:
                self.logger.debug(
                    f"Linear issue {linear_identifier} has no matching Beads issue, skipping"
                )
                continue

            beads_id = beads_issue.get("id", "unknown")
            try:
                self._pull_issue(beads_issue, linear_issue, result)
            except Exception as e:
                self.logger.error(f"Failed to pull issue {beads_id} from Linear: {e}")
                result.failed.append((beads_id, str(e)))

        # Update sync timestamp
        if not self.dry_run and len(result.pulled) > 0:
            self.sync_state.set_last_sync(datetime.now(UTC))
            self.sync_state.save()
            self.logger.info("Sync state saved after pull")

        self.logger.info(f"Pull complete: {result.summary()}")
        return result

    def _pull_issue(
        self, beads_issue: BeadsIssue, linear_issue: LinearIssue, result: SyncResult
    ) -> None:
        """Pull a single Linear issue to Beads if Linear wins conflict resolution."""
        beads_id = beads_issue.get("id", "unknown")
        linear_identifier = linear_issue["identifier"]

        beads_updated_at = beads_issue.get("updated_at")
        linear_updated_at = linear_issue["updatedAt"]

        winner = resolve_conflict(beads_updated_at, linear_updated_at)

        if winner == "beads":
            self.logger.debug(
                f"Beads issue {beads_id} is newer than Linear {linear_identifier}, skipping"
            )
            result.skipped.append(beads_id)
            return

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
                f"Unknown Linear state '{linear_state_name}' for {linear_identifier}"
            )

        # Write to Beads
        try:
            self.beads_store.write_issue(beads_issue)
            self.logger.info(f"Updated Beads issue {beads_id} from Linear {linear_identifier}")
            result.pulled.append(beads_id)
        except Exception as e:
            raise LinearSyncError(f"Failed to write Beads issue {beads_id}") from e

    def _sync_issue(
        self,
        issue: BeadsIssue,
        result: SyncResult,
        last_sync: datetime | None,
        parent_linear_id: str | None = None,
    ) -> None:
        """Sync a single Beads issue to Linear.

        Args:
            issue: Beads issue to sync
            result: SyncResult to update
            last_sync: Timestamp of last sync for change detection
            parent_linear_id: Linear ID of parent issue for sub-issues
        """
        beads_id = issue.get("id", "unknown")
        title = issue.get("title", "Untitled")
        external_ref = issue.get("external_ref")

        self.logger.debug(f"Processing issue {beads_id}: {title}")

        linear_id = self._extract_linear_id(external_ref)

        if linear_id:
            # Issue already mapped - check if needs update
            if not self._needs_sync(issue, last_sync):
                self.logger.debug(f"Issue {beads_id} not modified since last sync, skipping")
                result.skipped.append(beads_id)
                return
            self._update_linear_issue(issue, linear_id, result)
        else:
            # New issue - create in Linear
            self._create_linear_issue(issue, result, parent_linear_id)

    def _extract_linear_id(self, external_ref: str | None) -> str | None:
        """Extract Linear issue ID from external_ref."""
        if not external_ref:
            return None
        if external_ref.startswith("linear:"):
            return external_ref[7:]
        return None

    def _create_linear_issue(
        self, issue: BeadsIssue, result: SyncResult, parent_id: str | None = None
    ) -> None:
        """Create a new Linear issue for a Beads issue."""
        beads_id = issue.get("id", "unknown")
        title = issue.get("title", "Untitled")
        description = issue.get("description", "")
        status = issue.get("status", "open")
        priority = issue.get("priority", 2)
        issue_type = issue.get("issue_type", "")

        state_id = beads_status_to_linear_state_with_fallback(status, self.workflow_states)

        label_ids: list[str] = []
        label_id = self._get_label_id(issue_type)
        if label_id:
            label_ids.append(label_id)

        self.logger.info(f"Creating Linear issue for Beads {beads_id}: {title}")

        if self.dry_run:
            self.logger.info(f"[DRY-RUN] Would create Linear issue: {title}")
            result.created.append(beads_id)
            return

        try:
            linear_issue = self.linear_client.create_issue(
                title=title,
                description=self._format_description(description, beads_id),
                state_id=state_id,
                priority=self._map_priority(priority),
                label_ids=label_ids if label_ids else None,
                parent_id=parent_id,
            )

            linear_id = linear_issue["id"]
            linear_identifier = linear_issue["identifier"]

            self.logger.info(f"Created Linear issue {linear_identifier} (ID: {linear_id})")

            # Update Beads issue with external_ref (source of truth)
            self._update_beads_external_ref(issue, linear_id)

            result.created.append(beads_id)

        except Exception as e:
            raise LinearSyncError(f"Failed to create Linear issue for {beads_id}") from e

    def _update_linear_issue(
        self, issue: BeadsIssue, linear_id: str, result: SyncResult
    ) -> None:
        """Update an existing Linear issue."""
        beads_id = issue.get("id", "unknown")
        title = issue.get("title", "Untitled")
        description = issue.get("description", "")
        status = issue.get("status", "open")
        priority = issue.get("priority", 2)
        issue_type = issue.get("issue_type", "")

        state_id = beads_status_to_linear_state_with_fallback(status, self.workflow_states)

        label_ids: list[str] = []
        label_id = self._get_label_id(issue_type)
        if label_id:
            label_ids.append(label_id)

        self.logger.info(f"Updating Linear issue {linear_id} from Beads {beads_id}")

        if self.dry_run:
            self.logger.info(f"[DRY-RUN] Would update Linear issue {linear_id}: {title}")
            result.updated.append(beads_id)
            return

        try:
            self.linear_client.update_issue(
                issue_id=linear_id,
                title=title,
                description=self._format_description(description, beads_id),
                state_id=state_id,
                priority=self._map_priority(priority),
                label_ids=label_ids if label_ids else None,
            )

            self.logger.info(f"Updated Linear issue {linear_id}")
            result.updated.append(beads_id)

        except LinearAPIError as e:
            error_msg = str(e).lower()
            if "not found" in error_msg or "entity not found" in error_msg:
                self.logger.warning(
                    f"Linear issue {linear_id} not found, re-creating for {beads_id}..."
                )
                # Clear external_ref and create new issue
                issue.pop("external_ref", None)
                self._create_linear_issue(issue, result)
            else:
                raise LinearSyncError(f"Failed to update Linear issue {linear_id}") from e

        except Exception as e:
            raise LinearSyncError(f"Failed to update Linear issue {linear_id}") from e

    def _update_beads_external_ref(self, issue: BeadsIssue, linear_id: str) -> None:
        """Update Beads issue with Linear external_ref."""
        beads_id = issue.get("id", "unknown")
        external_ref = f"linear:{linear_id}"

        self.logger.debug(f"Setting external_ref for {beads_id}: {external_ref}")

        issue["external_ref"] = external_ref
        self.beads_store.write_issue(issue)

        self.logger.info(f"Updated Beads issue {beads_id} with external_ref: {external_ref}")

    def _format_description(self, description: str, beads_id: str) -> str:
        """Format description with Beads reference footer."""
        footer = f"\n\n---\n_Synced from Beads: `{beads_id}`_"
        if description:
            return description + footer
        return "_No description_" + footer

    def _map_priority(self, beads_priority: int) -> int:
        """Map Beads priority (0-4) to Linear priority (0-4).

        Beads: 0=critical, 1=high, 2=medium, 3=low, 4=backlog
        Linear: 0=no priority, 1=urgent, 2=high, 3=medium, 4=low
        """
        if beads_priority == 0:
            return 1  # Urgent
        elif beads_priority == 4:
            return 0  # No priority (backlog)
        else:
            return beads_priority + 1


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
        force: If True, sync all issues regardless of updated_at
        linear_client: Optional pre-configured LinearClient

    Returns:
        Configured SyncEngine instance
    """
    from .exceptions import ConfigurationError

    logger = get_logger(__name__)

    if beads_jsonl:
        beads_dir = beads_jsonl.parent
    else:
        detected = BeadsStore.detect_jsonl_path()
        if not detected:
            raise ConfigurationError("Could not auto-detect Beads JSONL path")
        beads_dir = detected.parent
        logger.debug(f"Auto-detected Beads directory: {beads_dir}")

    beads_store = BeadsStore(beads_dir)

    if linear_client is None:
        linear_client = LinearClient()

    state_path = state_file or Path(".beads/linear_sync_state.json")
    sync_state = SyncState(state_path)

    return SyncEngine(
        beads_store=beads_store,
        linear_client=linear_client,
        sync_state=sync_state,
        dry_run=dry_run,
        force=force,
    )
