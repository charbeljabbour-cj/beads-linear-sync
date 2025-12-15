"""Sync engine for Beads to Azure DevOps synchronization.

Beads is the single source of truth:
- Issue content lives in Beads
- Azure DevOps mappings stored in Beads external_ref field
- Sync state only tracks last_sync_timestamp for optimization

Push: Beads → Azure DevOps
- Issues without external_ref: create in Azure DevOps
- Issues with external_ref updated after last_sync: update in Azure DevOps

Pull: Azure DevOps → Beads
- Fetch Azure DevOps work items updated since last_sync
- Use conflict resolution (last writer wins) to update Beads
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .azure_devops_client import AzureDevOpsAPIError, AzureDevOpsClient, AzureDevOpsWorkItem
from .beads_store import BeadsIssue, BeadsStore
from .conflict_resolver import resolve_conflict
from .exceptions import AzureDevOpsSyncError
from .logger import get_logger
from .status_mapping import (
    ado_priority_to_beads,
    ado_state_to_beads_status,
    ado_type_to_beads_type,
    beads_priority_to_ado,
    beads_status_to_ado_state,
    beads_type_to_ado_type,
    detect_process_template,
    get_available_work_item_types,
)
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
    """Engine for syncing Beads issues to Azure DevOps.

    Beads is the single source of truth. This engine:
    - Reads issue data from Beads
    - Uses external_ref for Azure DevOps mappings
    - Uses updated_at for change detection
    """

    def __init__(
        self,
        beads_store: BeadsStore,
        azdo_client: AzureDevOpsClient,
        sync_state: SyncState,
        dry_run: bool = False,
        force: bool = False,
    ) -> None:
        """Initialize the sync engine.

        Args:
            beads_store: BeadsStore instance for reading/writing Beads issues
            azdo_client: AzureDevOpsClient instance for Azure DevOps API calls
            sync_state: SyncState instance for tracking sync timestamp
            dry_run: If True, don't make any actual changes
            force: If True, sync all issues regardless of updated_at
        """
        self.beads_store = beads_store
        self.azdo_client = azdo_client
        self.sync_state = sync_state
        self.dry_run = dry_run
        self.force = force
        self.logger = get_logger(f"{__name__}.SyncEngine")

        # Cache workflow states per work item type: {type: {state_name: category}}
        self._workflow_states_cache: dict[str, dict[str, str]] = {}

        # Cache available work item types
        self._available_types: list[str] | None = None

        # Cache process template name
        self._process_name: str | None = None

        # Cache parent work item IDs (beads_id -> azdo_work_item_id) for hierarchy
        self._parent_cache: dict[str, int] = {}

    @property
    def process_name(self) -> str:
        """Get cached process template name."""
        if self._process_name is None:
            self.logger.debug("Detecting Azure DevOps process template")
            self._process_name = detect_process_template(self.azdo_client)
            self.logger.info(f"Detected process template: {self._process_name}")
        return self._process_name

    @property
    def available_types(self) -> list[str]:
        """Get cached available work item types."""
        if self._available_types is None:
            self.logger.debug("Fetching available work item types")
            self._available_types = get_available_work_item_types(self.azdo_client)
            self.logger.info(f"Available work item types: {', '.join(self._available_types)}")
        return self._available_types

    def _get_workflow_states(self, work_item_type: str) -> dict[str, str]:
        """Get cached workflow states for a work item type."""
        if work_item_type not in self._workflow_states_cache:
            self.logger.debug(f"Fetching workflow states for {work_item_type}")
            states = self.azdo_client.get_workflow_states(work_item_type)
            self._workflow_states_cache[work_item_type] = states
            self.logger.debug(f"Loaded {len(states)} states for {work_item_type}")
        return self._workflow_states_cache[work_item_type]

    def push(self) -> SyncResult:
        """Push Beads issues to Azure DevOps.

        For each Beads issue:
        - No external_ref: create in Azure DevOps
        - Has external_ref and updated after last_sync (or --force): update in Azure DevOps
        - Has external_ref and not updated: skip

        Epics are processed first so their Azure DevOps IDs are available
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

        # Build lookup map for parent resolution
        beads_id_to_issue: dict[str, BeadsIssue] = {
            issue.get("id", ""): issue for issue in beads_issues if issue.get("id")
        }

        # Separate issues by type for ordered processing
        # Order: epics -> features -> tasks/bugs/chores
        epics = [i for i in beads_issues if i.get("issue_type", "").lower() == "epic"]
        features = [i for i in beads_issues if i.get("issue_type", "").lower() == "feature"]
        tasks = [
            i for i in beads_issues
            if i.get("issue_type", "").lower() in ("task", "bug", "chore", "")
        ]

        self.logger.debug(
            f"Processing in order: {len(epics)} epics, "
            f"{len(features)} features, {len(tasks)} tasks/bugs/chores"
        )

        # Phase 1: Process epics
        for issue in epics:
            beads_id = issue.get("id")
            if not beads_id:
                self.logger.warning("Skipping issue without ID")
                continue

            try:
                self._sync_issue(issue, result, last_sync, beads_id_to_issue)
            except Exception as e:
                self.logger.error(f"Failed to sync epic {beads_id}: {e}")
                result.failed.append((beads_id, str(e)))

        # Phase 2: Process features (may have epic parent)
        for issue in features:
            beads_id = issue.get("id")
            if not beads_id:
                self.logger.warning("Skipping issue without ID")
                continue

            try:
                self._sync_issue(issue, result, last_sync, beads_id_to_issue)
            except Exception as e:
                self.logger.error(f"Failed to sync feature {beads_id}: {e}")
                result.failed.append((beads_id, str(e)))

        # Phase 3: Process tasks/bugs/chores (as children)
        for issue in tasks:
            beads_id = issue.get("id")
            if not beads_id:
                self.logger.warning("Skipping issue without ID")
                continue

            try:
                self._sync_issue(issue, result, last_sync, beads_id_to_issue)
            except Exception as e:
                self.logger.error(f"Failed to sync task {beads_id}: {e}")
                result.failed.append((beads_id, str(e)))

        # Update sync timestamp
        if not self.dry_run and result.success_count > 0:
            self.sync_state.set_last_sync(datetime.now(UTC))
            self.sync_state.save()
            self.logger.info("Sync state saved")

        self.logger.info(f"Push complete: {result.summary()}")
        return result

    def _find_parent_work_item_id(
        self, issue: BeadsIssue, beads_id_to_issue: dict[str, BeadsIssue]
    ) -> int | None:
        """Find the Azure DevOps work item ID of a parent issue.

        Uses Beads dependencies to find parent work items.
        """
        dependencies = issue.get("dependencies", [])
        if not dependencies:
            return None

        for dep in dependencies:
            depends_on_id = dep.get("depends_on_id")
            if not depends_on_id:
                continue

            # Check cache first
            if depends_on_id in self._parent_cache:
                return self._parent_cache[depends_on_id]

            parent_issue = beads_id_to_issue.get(depends_on_id)
            if not parent_issue:
                continue

            # Extract ADO work item ID from parent's external_ref
            parent_external_ref = parent_issue.get("external_ref")
            ado_id = self._extract_ado_id(parent_external_ref)
            if ado_id:
                self._parent_cache[depends_on_id] = ado_id
                self.logger.debug(
                    f"Found parent {depends_on_id} -> ADO work item #{ado_id}"
                )
                return ado_id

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
        """Pull changes from Azure DevOps to Beads.

        For each Azure DevOps work item updated since last sync:
        1. Find matching Beads issue via external_ref
        2. Use conflict resolution to determine winner
        3. If Azure DevOps wins, update Beads

        Returns:
            SyncResult with operation counts
        """
        result = SyncResult()

        self.sync_state.load()
        last_sync = self.sync_state.get_last_sync()

        if last_sync is None:
            last_sync = datetime.fromtimestamp(0, tz=UTC)
            self.logger.info("No previous sync found, fetching all Azure DevOps work items")
        else:
            self.logger.info(f"Fetching Azure DevOps work items updated since {last_sync.isoformat()}")

        # Fetch Azure DevOps work items
        try:
            # Convert to ISO format string for WIQL
            updated_after = last_sync.strftime("%Y-%m-%dT%H:%M:%SZ")
            ado_work_items = self.azdo_client.fetch_work_items_updated_since(updated_after)
            self.logger.info(f"Found {len(ado_work_items)} Azure DevOps work items to process")
        except Exception as e:
            self.logger.error(f"Failed to fetch Azure DevOps work items: {e}")
            raise AzureDevOpsSyncError(f"Failed to fetch Azure DevOps work items: {e}") from e

        # Build reverse mapping from Beads external_ref (source of truth)
        beads_issues = self.beads_store.read_issues()
        ado_to_beads: dict[int, BeadsIssue] = {}
        for beads_issue in beads_issues:
            external_ref = beads_issue.get("external_ref")
            ado_id = self._extract_ado_id(external_ref)
            if ado_id:
                ado_to_beads[ado_id] = beads_issue

        self.logger.debug(f"Built mapping for {len(ado_to_beads)} Beads issues with external_ref")

        # Process each Azure DevOps work item
        for ado_work_item in ado_work_items:
            ado_id = ado_work_item["id"]

            beads_issue = ado_to_beads.get(ado_id)
            if not beads_issue:
                self.logger.debug(
                    f"Azure DevOps work item #{ado_id} has no matching Beads issue, skipping"
                )
                continue

            beads_id = beads_issue.get("id", "unknown")
            try:
                self._pull_issue(beads_issue, ado_work_item, result)
            except Exception as e:
                self.logger.error(f"Failed to pull issue {beads_id} from Azure DevOps: {e}")
                result.failed.append((beads_id, str(e)))

        # Update sync timestamp
        if not self.dry_run and len(result.pulled) > 0:
            self.sync_state.set_last_sync(datetime.now(UTC))
            self.sync_state.save()
            self.logger.info("Sync state saved after pull")

        self.logger.info(f"Pull complete: {result.summary()}")
        return result

    def _pull_issue(
        self, beads_issue: BeadsIssue, ado_work_item: AzureDevOpsWorkItem, result: SyncResult
    ) -> None:
        """Pull a single Azure DevOps work item to Beads if ADO wins conflict resolution."""
        beads_id = beads_issue.get("id", "unknown")
        ado_id = ado_work_item["id"]
        fields = ado_work_item.get("fields", {})

        beads_updated_at = beads_issue.get("updated_at")
        ado_updated_at = fields.get("System.ChangedDate")

        winner = resolve_conflict(beads_updated_at, ado_updated_at)

        if winner == "beads":
            self.logger.debug(
                f"Beads issue {beads_id} is newer than ADO #{ado_id}, skipping"
            )
            result.skipped.append(beads_id)
            return

        self.logger.info(
            f"Azure DevOps #{ado_id} is newer, updating Beads issue {beads_id}"
        )

        if self.dry_run:
            self.logger.info(
                f"[DRY-RUN] Would update Beads issue {beads_id} from ADO #{ado_id}"
            )
            result.pulled.append(beads_id)
            return

        # Update Beads issue with Azure DevOps data
        beads_issue["title"] = fields.get("System.Title", "")
        beads_issue["description"] = fields.get("System.Description") or ""
        if ado_updated_at:
            beads_issue["updated_at"] = ado_updated_at

        # Map Azure DevOps state to Beads status
        ado_state = fields.get("System.State", "")
        work_item_type = fields.get("System.WorkItemType", "Task")
        workflow_states = self._get_workflow_states(work_item_type)
        beads_status = ado_state_to_beads_status(ado_state, workflow_states)

        if beads_status:
            beads_issue["status"] = beads_status
        else:
            self.logger.warning(
                f"Unknown ADO state '{ado_state}' for work item #{ado_id}"
            )

        # Map Azure DevOps priority to Beads priority
        ado_priority = fields.get("Microsoft.VSTS.Common.Priority")
        if ado_priority is not None:
            beads_issue["priority"] = ado_priority_to_beads(ado_priority)

        # Map Azure DevOps work item type to Beads issue_type
        beads_issue["issue_type"] = ado_type_to_beads_type(work_item_type)

        # Write to Beads
        try:
            self.beads_store.write_issue(beads_issue)
            self.logger.info(f"Updated Beads issue {beads_id} from ADO #{ado_id}")
            result.pulled.append(beads_id)
        except Exception as e:
            raise AzureDevOpsSyncError(f"Failed to write Beads issue {beads_id}") from e

    def _sync_issue(
        self,
        issue: BeadsIssue,
        result: SyncResult,
        last_sync: datetime | None,
        beads_id_to_issue: dict[str, BeadsIssue],
    ) -> None:
        """Sync a single Beads issue to Azure DevOps.

        Args:
            issue: Beads issue to sync
            result: SyncResult to update
            last_sync: Timestamp of last sync for change detection
            beads_id_to_issue: Lookup map for parent resolution
        """
        beads_id = issue.get("id", "unknown")
        title = issue.get("title", "Untitled")
        external_ref = issue.get("external_ref")

        self.logger.debug(f"Processing issue {beads_id}: {title}")

        ado_id = self._extract_ado_id(external_ref)

        # Find parent work item for hierarchy
        parent_id = self._find_parent_work_item_id(issue, beads_id_to_issue)

        if ado_id:
            # Issue already mapped - check if needs update
            if self._needs_sync(issue, last_sync):
                self._update_ado_work_item(issue, ado_id, result, parent_id)
            else:
                self.logger.debug(f"Skipping unchanged issue {beads_id}")
                result.skipped.append(beads_id)
        else:
            # New issue - create in Azure DevOps
            self._create_ado_work_item(issue, result, parent_id)

    def _extract_ado_id(self, external_ref: str | None) -> int | None:
        """Extract Azure DevOps work item ID from external_ref.

        Format: 'azdo:<id>'
        """
        if not external_ref:
            return None
        if external_ref.startswith("azdo:"):
            try:
                return int(external_ref[5:])
            except ValueError:
                return None
        return None

    def _create_ado_work_item(
        self,
        issue: BeadsIssue,
        result: SyncResult,
        parent_id: int | None = None,
    ) -> None:
        """Create a new Azure DevOps work item for a Beads issue."""
        beads_id = issue.get("id", "unknown")
        title = issue.get("title", "Untitled")
        description = issue.get("description", "")
        status = issue.get("status", "open")
        priority = issue.get("priority", 2)
        issue_type = issue.get("issue_type", "task")

        # Map Beads issue_type to ADO work item type
        work_item_type = beads_type_to_ado_type(issue_type, self.available_types)

        # Get workflow states for this type
        workflow_states = self._get_workflow_states(work_item_type)

        # Map Beads status to ADO state
        ado_state = beads_status_to_ado_state(
            status, work_item_type, workflow_states, self.process_name
        )

        # Map Beads priority to ADO priority
        ado_priority = beads_priority_to_ado(priority)

        # Add beads ID as tag for reverse lookup
        tags = f"beads:{beads_id}"

        self.logger.info(f"Creating Azure DevOps {work_item_type} for Beads {beads_id}: {title}")
        if parent_id:
            self.logger.debug(f"  -> Child of parent work item #{parent_id}")

        if self.dry_run:
            self.logger.info(f"[DRY-RUN] Would create ADO {work_item_type}: {title}")
            result.created.append(beads_id)
            return

        try:
            work_item = self.azdo_client.create_work_item(
                work_item_type=work_item_type,
                title=title,
                description=self._format_description(description, beads_id),
                state=ado_state,
                priority=ado_priority,
                tags=tags,
                parent_id=parent_id,
            )

            ado_id = work_item["id"]
            self.logger.info(f"Created Azure DevOps {work_item_type} #{ado_id}")

            # Cache for child resolution
            self._parent_cache[beads_id] = ado_id

            # Update Beads issue with external_ref (source of truth)
            self._update_beads_external_ref(issue, ado_id)

            result.created.append(beads_id)

        except Exception as e:
            raise AzureDevOpsSyncError(f"Failed to create ADO work item for {beads_id}") from e

    def _update_ado_work_item(
        self,
        issue: BeadsIssue,
        ado_id: int,
        result: SyncResult,
        parent_id: int | None = None,
    ) -> None:
        """Update an existing Azure DevOps work item."""
        beads_id = issue.get("id", "unknown")
        title = issue.get("title", "Untitled")
        description = issue.get("description", "")
        status = issue.get("status", "open")
        priority = issue.get("priority", 2)
        issue_type = issue.get("issue_type", "task")

        # Map Beads issue_type to ADO work item type (for state lookup)
        work_item_type = beads_type_to_ado_type(issue_type, self.available_types)

        # Get workflow states for this type
        workflow_states = self._get_workflow_states(work_item_type)

        # Map Beads status to ADO state
        ado_state = beads_status_to_ado_state(
            status, work_item_type, workflow_states, self.process_name
        )

        # Map Beads priority to ADO priority
        ado_priority = beads_priority_to_ado(priority)

        self.logger.info(f"Updating Azure DevOps work item #{ado_id} from Beads {beads_id}")

        # Cache for child resolution
        self._parent_cache[beads_id] = ado_id

        if self.dry_run:
            self.logger.info(f"[DRY-RUN] Would update ADO #{ado_id}: {title}")
            result.updated.append(beads_id)
            return

        try:
            self.azdo_client.update_work_item(
                work_item_id=ado_id,
                title=title,
                description=self._format_description(description, beads_id),
                state=ado_state,
                priority=ado_priority,
                parent_id=parent_id,
            )

            self.logger.info(f"Updated Azure DevOps work item #{ado_id}")
            result.updated.append(beads_id)

        except AzureDevOpsAPIError as e:
            error_msg = str(e).lower()
            if "not found" in error_msg or "does not exist" in error_msg:
                self.logger.warning(
                    f"Azure DevOps work item #{ado_id} not found, re-creating for {beads_id}..."
                )
                # Clear external_ref and create new work item
                issue.pop("external_ref", None)
                self._create_ado_work_item(issue, result, parent_id)
            else:
                raise AzureDevOpsSyncError(f"Failed to update ADO work item #{ado_id}") from e

        except Exception as e:
            raise AzureDevOpsSyncError(f"Failed to update ADO work item #{ado_id}") from e

    def _update_beads_external_ref(self, issue: BeadsIssue, ado_id: int) -> None:
        """Update Beads issue with Azure DevOps external_ref."""
        beads_id = issue.get("id", "unknown")
        external_ref = f"azdo:{ado_id}"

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


def create_sync_engine(
    beads_jsonl: Path | None = None,
    state_file: Path | None = None,
    dry_run: bool = False,
    force: bool = False,
    azdo_client: AzureDevOpsClient | None = None,
) -> SyncEngine:
    """Factory function to create a configured SyncEngine.

    Args:
        beads_jsonl: Path to Beads JSONL file (auto-detects if None)
        state_file: Path to sync state file (defaults to .beads/azdo_sync_state.json)
        dry_run: If True, don't make actual changes
        force: If True, sync all issues regardless of updated_at
        azdo_client: Optional pre-configured AzureDevOpsClient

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

    if azdo_client is None:
        azdo_client = AzureDevOpsClient()

    state_path = state_file or Path(".beads/azdo_sync_state.json")
    sync_state = SyncState(state_path)

    return SyncEngine(
        beads_store=beads_store,
        azdo_client=azdo_client,
        sync_state=sync_state,
        dry_run=dry_run,
        force=force,
    )
