"""Integration tests for sync workflow.

Tests end-to-end sync scenarios:
- Push mode: Beads -> Azure DevOps (create & update)
- Pull-push mode: Azure DevOps -> Beads -> Azure DevOps
- No-change optimization (skip sync when nothing changed)
- Conflict resolution scenarios
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from beads_azdo_sync.beads_store import BeadsIssue, BeadsStore
from beads_azdo_sync.azure_devops_client import AzureDevOpsClient, AzureDevOpsWorkItem
from beads_azdo_sync.sync_engine import SyncEngine, SyncResult
from beads_azdo_sync.sync_state import SyncState

# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def temp_beads_dir(tmp_path: Path) -> Path:
    """Create a temporary .beads directory with valid metadata."""
    beads_dir = tmp_path / ".beads"
    beads_dir.mkdir()

    # Create metadata.json
    metadata_path = beads_dir / "metadata.json"
    metadata_path.write_text('{"database": "beads.db", "jsonl_export": "issues.jsonl"}')

    # Create empty issues.jsonl
    issues_path = beads_dir / "issues.jsonl"
    issues_path.write_text("")

    return beads_dir


@pytest.fixture
def beads_store(temp_beads_dir: Path) -> BeadsStore:
    """Create a BeadsStore instance with temporary directory."""
    return BeadsStore(temp_beads_dir)


@pytest.fixture
def sync_state(tmp_path: Path) -> SyncState:
    """Create a SyncState instance with temporary file."""
    state_file = tmp_path / "sync_state.json"
    return SyncState(state_file)


@pytest.fixture
def mock_azdo_client() -> MagicMock:
    """Create a mock AzureDevOpsClient."""
    client = MagicMock(spec=AzureDevOpsClient)

    # Default workflow states (Agile process)
    client.get_workflow_states.return_value = {
        "New": "Proposed",
        "Active": "InProgress",
        "Resolved": "Resolved",
        "Closed": "Completed",
        "Removed": "Removed",
    }

    # Default available work item types
    client.get_work_item_types.return_value = [
        {"name": "Task"},
        {"name": "Bug"},
        {"name": "User Story"},
        {"name": "Epic"},
        {"name": "Feature"},
    ]

    # Default process template
    client.get_process_template.return_value = {"name": "Agile"}

    return client


@pytest.fixture
def sync_engine(
    beads_store: BeadsStore, mock_azdo_client: MagicMock, sync_state: SyncState
) -> SyncEngine:
    """Create a SyncEngine instance with mocked Azure DevOps client."""
    return SyncEngine(
        beads_store=beads_store,
        azdo_client=mock_azdo_client,
        sync_state=sync_state,
        dry_run=False,
    )


def write_beads_issues(beads_store: BeadsStore, issues: list[BeadsIssue]) -> None:
    """Helper to write multiple issues to the JSONL file."""
    for issue in issues:
        beads_store.write_issue(issue)


def make_ado_response(
    work_item_id: int,
    title: str,
    state: str = "New",
    updated_at: str | None = None,
    work_item_type: str = "Task",
    priority: int = 2,
) -> AzureDevOpsWorkItem:
    """Helper to create a mock Azure DevOps work item response."""
    return {
        "id": work_item_id,
        "rev": 1,
        "url": f"https://dev.azure.com/org/project/_apis/wit/workitems/{work_item_id}",
        "fields": {
            "System.Id": work_item_id,
            "System.Title": title,
            "System.Description": None,
            "System.State": state,
            "System.WorkItemType": work_item_type,
            "System.ChangedDate": updated_at or datetime.now(UTC).isoformat(),
            "Microsoft.VSTS.Common.Priority": priority,
            "System.Tags": "",
        },
    }


# ============================================================================
# Push Mode Tests
# ============================================================================


class TestPushMode:
    """Test push sync (Beads -> Azure DevOps)."""

    def test_push_creates_new_ado_work_item(
        self, sync_engine: SyncEngine, beads_store: BeadsStore, mock_azdo_client: MagicMock
    ) -> None:
        """Test that push creates a new Azure DevOps work item for unmapped Beads issue."""
        # Setup: Create a Beads issue without external_ref
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Test Issue",
            "description": "Test description",
            "status": "open",
            "priority": 2,
        }
        write_beads_issues(beads_store, [beads_issue])

        # Mock ADO create response
        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=101,
            title="Test Issue",
        )

        # Execute
        result = sync_engine.push()

        # Verify
        assert len(result.created) == 1
        assert result.created[0] == "beads-123"
        assert len(result.updated) == 0
        assert len(result.failed) == 0

        # Verify ADO API was called
        mock_azdo_client.create_work_item.assert_called_once()
        call_kwargs = mock_azdo_client.create_work_item.call_args.kwargs
        assert call_kwargs["title"] == "Test Issue"
        assert "beads-123" in call_kwargs["description"]

    def test_push_updates_existing_ado_work_item(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that push updates an existing Azure DevOps work item when Beads content changed."""
        # Setup: Set last sync to the past
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=2))
        sync_state.save()

        # Create a Beads issue with external_ref (already mapped) and recent update
        recent_time = datetime.now(UTC).isoformat()
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Updated Title",
            "description": "Updated description",
            "status": "in_progress",
            "priority": 1,
            "external_ref": "azdo:101",
            "updated_at": recent_time,  # Updated after last sync
        }
        write_beads_issues(beads_store, [beads_issue])

        # Mock ADO update response
        mock_azdo_client.update_work_item.return_value = make_ado_response(
            work_item_id=101,
            title="Updated Title",
            state="Active",
        )

        # Execute
        result = sync_engine.push()

        # Verify
        assert len(result.updated) == 1
        assert result.updated[0] == "beads-123"
        assert len(result.created) == 0
        assert len(result.failed) == 0

        # Verify ADO API was called with correct parameters
        mock_azdo_client.update_work_item.assert_called_once()
        call_kwargs = mock_azdo_client.update_work_item.call_args.kwargs
        assert call_kwargs["work_item_id"] == 101
        assert call_kwargs["title"] == "Updated Title"

    def test_push_skips_unchanged_issues(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that push skips issues not updated since last sync."""
        # Setup: Set last sync to NOW (recent sync)
        sync_state.set_last_sync(datetime.now(UTC))
        sync_state.save()

        # Create a Beads issue with external_ref but old update time
        old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Issue Title",
            "description": "Description",
            "status": "open",
            "priority": 2,
            "external_ref": "azdo:101",
            "updated_at": old_time,
        }
        write_beads_issues(beads_store, [beads_issue])

        # Execute
        result = sync_engine.push()

        # Verify - issue should be skipped (not updated since last sync)
        assert len(result.skipped) == 1
        assert result.skipped[0] == "beads-123"

        # Verify ADO API was NOT called
        mock_azdo_client.update_work_item.assert_not_called()

    def test_push_handles_api_error(
        self, sync_engine: SyncEngine, beads_store: BeadsStore, mock_azdo_client: MagicMock
    ) -> None:
        """Test that push handles Azure DevOps API errors gracefully."""
        # Setup: Create a Beads issue
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Test Issue",
            "status": "open",
            "priority": 2,
        }
        write_beads_issues(beads_store, [beads_issue])

        # Mock ADO API error
        mock_azdo_client.create_work_item.side_effect = Exception("API rate limit exceeded")

        # Execute
        result = sync_engine.push()

        # Verify error was captured
        assert len(result.failed) == 1
        assert result.failed[0][0] == "beads-123"
        assert "beads-123" in result.failed[0][1]


# ============================================================================
# Pull-Push Mode Tests
# ============================================================================


class TestPullPushMode:
    """Test pull-push sync (Azure DevOps -> Beads -> Azure DevOps)."""

    def test_pull_updates_beads_from_ado(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that pull updates Beads issues from Azure DevOps when ADO is newer."""
        # Setup: Create a Beads issue that's older than ADO
        old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Old Beads Title",
            "description": "Old description",
            "status": "open",
            "priority": 2,
            "updated_at": old_time,
            "external_ref": "azdo:101",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Set last sync to before ADO update
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=3))
        sync_state.save()

        # Mock ADO work item that's newer
        new_time = datetime.now(UTC).isoformat()
        mock_azdo_client.fetch_work_items_updated_since.return_value = [
            {
                "id": 101,
                "rev": 2,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/101",
                "fields": {
                    "System.Id": 101,
                    "System.Title": "New ADO Title",
                    "System.Description": "New description from ADO",
                    "System.State": "Active",
                    "System.WorkItemType": "Task",
                    "System.ChangedDate": new_time,
                    "Microsoft.VSTS.Common.Priority": 1,
                },
            }
        ]

        # Execute pull
        result = sync_engine.pull()

        # Verify
        assert len(result.pulled) == 1
        assert result.pulled[0] == "beads-123"

        # Verify Beads issue was updated
        updated_issue = beads_store.get_issue_by_id("beads-123")
        assert updated_issue is not None
        assert updated_issue.get("title") == "New ADO Title"
        assert updated_issue.get("description") == "New description from ADO"
        assert updated_issue.get("status") == "in_progress"

    def test_pull_skips_when_beads_is_newer(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that pull skips update when Beads issue is newer than Azure DevOps."""
        # Setup: Create a Beads issue that's newer than ADO
        new_time = datetime.now(UTC).isoformat()
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "New Beads Title",
            "description": "New description",
            "status": "in_progress",
            "priority": 1,
            "updated_at": new_time,
            "external_ref": "azdo:101",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=3))
        sync_state.save()

        # Mock ADO work item that's older
        old_time = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        mock_azdo_client.fetch_work_items_updated_since.return_value = [
            {
                "id": 101,
                "rev": 1,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/101",
                "fields": {
                    "System.Id": 101,
                    "System.Title": "Old ADO Title",
                    "System.Description": "Old description",
                    "System.State": "New",
                    "System.WorkItemType": "Task",
                    "System.ChangedDate": old_time,
                    "Microsoft.VSTS.Common.Priority": 2,
                },
            }
        ]

        # Execute pull
        result = sync_engine.pull()

        # Verify skipped (Beads wins)
        assert len(result.skipped) == 1
        assert result.skipped[0] == "beads-123"
        assert len(result.pulled) == 0

        # Verify Beads issue was NOT updated
        unchanged_issue = beads_store.get_issue_by_id("beads-123")
        assert unchanged_issue is not None
        assert unchanged_issue.get("title") == "New Beads Title"

    def test_pull_push_full_cycle(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test full pull-push cycle."""
        # Setup: Create two Beads issues
        old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-123",
                "title": "Issue to pull",
                "status": "open",
                "priority": 2,
                "updated_at": old_time,
                "external_ref": "azdo:101",
            },
            {
                "id": "beads-456",
                "title": "Issue to push",
                "status": "in_progress",
                "priority": 1,
            },
        ]
        for issue in beads_issues:
            beads_store.write_issue(issue)

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=3))
        sync_state.save()

        # Mock ADO - one work item to pull
        new_time = datetime.now(UTC).isoformat()
        mock_azdo_client.fetch_work_items_updated_since.return_value = [
            {
                "id": 101,
                "rev": 2,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/101",
                "fields": {
                    "System.Id": 101,
                    "System.Title": "Updated from ADO",
                    "System.Description": "ADO update",
                    "System.State": "Closed",
                    "System.WorkItemType": "Task",
                    "System.ChangedDate": new_time,
                    "Microsoft.VSTS.Common.Priority": 2,
                },
            }
        ]

        # Mock ADO create for push
        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=102,
            title="Issue to push",
        )

        # Execute pull
        pull_result = sync_engine.pull()
        assert len(pull_result.pulled) == 1
        assert pull_result.pulled[0] == "beads-123"

        # Execute push
        push_result = sync_engine.push()
        assert len(push_result.created) == 1
        assert push_result.created[0] == "beads-456"


# ============================================================================
# Force Mode Tests
# ============================================================================


class TestForceMode:
    """Test force mode (sync all issues regardless of updated_at)."""

    def test_push_with_force_syncs_all_issues(
        self,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that force mode syncs all issues regardless of timestamps."""
        # Create sync engine with force=True
        sync_engine = SyncEngine(
            beads_store=beads_store,
            azdo_client=mock_azdo_client,
            sync_state=sync_state,
            dry_run=False,
            force=True,
        )

        # Setup: Set last sync to NOW (recent sync)
        sync_state.set_last_sync(datetime.now(UTC))
        sync_state.save()

        # Create Beads issues with external_refs and old update times
        old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-123",
                "title": "Issue 1",
                "status": "open",
                "priority": 2,
                "external_ref": "azdo:101",
                "updated_at": old_time,
            },
            {
                "id": "beads-456",
                "title": "Issue 2",
                "status": "closed",
                "priority": 3,
                "external_ref": "azdo:102",
                "updated_at": old_time,
            },
        ]
        for issue in beads_issues:
            beads_store.write_issue(issue)

        # Execute
        result = sync_engine.push()

        # Verify all updated (force mode syncs everything)
        assert len(result.updated) == 2
        assert len(result.skipped) == 0

        # Verify ADO API was called for both
        assert mock_azdo_client.update_work_item.call_count == 2


# ============================================================================
# Conflict Resolution Tests
# ============================================================================


class TestConflictResolution:
    """Test conflict resolution scenarios."""

    def test_beads_wins_on_tie(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that Beads wins when timestamps are equal (tie-breaker)."""
        # Setup: Same timestamp for both
        same_time = datetime.now(UTC).isoformat()
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Beads Title",
            "status": "open",
            "priority": 2,
            "updated_at": same_time,
            "external_ref": "azdo:101",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=1))
        sync_state.save()

        # Mock ADO with same timestamp
        mock_azdo_client.fetch_work_items_updated_since.return_value = [
            {
                "id": 101,
                "rev": 1,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/101",
                "fields": {
                    "System.Id": 101,
                    "System.Title": "ADO Title",
                    "System.Description": "ADO description",
                    "System.State": "New",
                    "System.WorkItemType": "Task",
                    "System.ChangedDate": same_time,
                    "Microsoft.VSTS.Common.Priority": 2,
                },
            }
        ]

        # Execute pull
        result = sync_engine.pull()

        # Verify Beads wins (skipped, not pulled)
        assert len(result.skipped) == 1
        assert len(result.pulled) == 0

        # Verify Beads issue was NOT updated
        unchanged_issue = beads_store.get_issue_by_id("beads-123")
        assert unchanged_issue is not None
        assert unchanged_issue.get("title") == "Beads Title"

    def test_ado_wins_when_significantly_newer(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that Azure DevOps wins when it's significantly newer."""
        # Setup: Beads is old
        old_time = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Old Beads Title",
            "status": "open",
            "priority": 2,
            "updated_at": old_time,
            "external_ref": "azdo:101",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(days=2))
        sync_state.save()

        # Mock ADO that's much newer
        new_time = datetime.now(UTC).isoformat()
        mock_azdo_client.fetch_work_items_updated_since.return_value = [
            {
                "id": 101,
                "rev": 2,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/101",
                "fields": {
                    "System.Id": 101,
                    "System.Title": "New ADO Title",
                    "System.Description": "Updated in ADO",
                    "System.State": "Closed",
                    "System.WorkItemType": "Task",
                    "System.ChangedDate": new_time,
                    "Microsoft.VSTS.Common.Priority": 1,
                },
            }
        ]

        # Execute pull
        result = sync_engine.pull()

        # Verify ADO wins
        assert len(result.pulled) == 1
        assert len(result.skipped) == 0

        # Verify Beads issue was updated
        updated_issue = beads_store.get_issue_by_id("beads-123")
        assert updated_issue is not None
        assert updated_issue.get("title") == "New ADO Title"
        assert updated_issue.get("status") == "closed"

    def test_conflict_with_missing_beads_timestamp(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test conflict resolution when Beads issue has no timestamp."""
        # Setup: Beads issue without updated_at
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Beads Title",
            "status": "open",
            "priority": 2,
            "external_ref": "azdo:101",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=1))
        sync_state.save()

        # Mock ADO with timestamp
        mock_azdo_client.fetch_work_items_updated_since.return_value = [
            {
                "id": 101,
                "rev": 1,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/101",
                "fields": {
                    "System.Id": 101,
                    "System.Title": "ADO Title",
                    "System.Description": "ADO description",
                    "System.State": "New",
                    "System.WorkItemType": "Task",
                    "System.ChangedDate": datetime.now(UTC).isoformat(),
                    "Microsoft.VSTS.Common.Priority": 2,
                },
            }
        ]

        # Execute pull - ADO should win since Beads has no timestamp (epoch)
        result = sync_engine.pull()

        # Verify ADO wins
        assert len(result.pulled) == 1


# ============================================================================
# Dry Run Tests
# ============================================================================


class TestDryRun:
    """Test dry-run mode."""

    def test_dry_run_does_not_create_ado_work_item(
        self, beads_store: BeadsStore, mock_azdo_client: MagicMock, sync_state: SyncState
    ) -> None:
        """Test that dry-run mode doesn't actually create Azure DevOps work items."""
        # Create sync engine in dry-run mode
        sync_engine = SyncEngine(
            beads_store=beads_store,
            azdo_client=mock_azdo_client,
            sync_state=sync_state,
            dry_run=True,
        )

        # Setup: Create a Beads issue
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Test Issue",
            "status": "open",
            "priority": 2,
        }
        write_beads_issues(beads_store, [beads_issue])

        # Execute
        result = sync_engine.push()

        # Verify issue is "created" in result but API not called
        assert len(result.created) == 1
        mock_azdo_client.create_work_item.assert_not_called()

        # Verify Beads issue was NOT updated with external_ref
        unchanged_issue = beads_store.get_issue_by_id("beads-123")
        assert unchanged_issue is not None
        assert unchanged_issue.get("external_ref") is None

    def test_dry_run_does_not_update_beads(
        self, beads_store: BeadsStore, mock_azdo_client: MagicMock, sync_state: SyncState
    ) -> None:
        """Test that dry-run mode doesn't update Beads issues during pull."""
        # Create sync engine in dry-run mode
        sync_engine = SyncEngine(
            beads_store=beads_store,
            azdo_client=mock_azdo_client,
            sync_state=sync_state,
            dry_run=True,
        )

        # Setup: Create old Beads issue
        old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Old Title",
            "status": "open",
            "priority": 2,
            "updated_at": old_time,
            "external_ref": "azdo:101",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=3))
        sync_state.save()

        # Mock newer ADO work item
        mock_azdo_client.fetch_work_items_updated_since.return_value = [
            {
                "id": 101,
                "rev": 2,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/101",
                "fields": {
                    "System.Id": 101,
                    "System.Title": "New Title",
                    "System.Description": "New description",
                    "System.State": "Closed",
                    "System.WorkItemType": "Task",
                    "System.ChangedDate": datetime.now(UTC).isoformat(),
                    "Microsoft.VSTS.Common.Priority": 1,
                },
            }
        ]

        # Execute
        result = sync_engine.pull()

        # Verify issue is "pulled" in result
        assert len(result.pulled) == 1

        # Verify Beads issue was NOT actually updated
        unchanged_issue = beads_store.get_issue_by_id("beads-123")
        assert unchanged_issue is not None
        assert unchanged_issue.get("title") == "Old Title"
        assert unchanged_issue.get("status") == "open"


# ============================================================================
# Status Mapping Tests
# ============================================================================


class TestStatusMapping:
    """Test status mapping during sync."""

    def test_push_maps_beads_status_to_ado_state(
        self, sync_engine: SyncEngine, beads_store: BeadsStore, mock_azdo_client: MagicMock
    ) -> None:
        """Test that Beads statuses are correctly mapped to Azure DevOps states."""
        # Setup: Create issues with different statuses
        beads_issues: list[BeadsIssue] = [
            {"id": "beads-1", "title": "Open Issue", "status": "open", "priority": 2},
            {"id": "beads-2", "title": "In Progress Issue", "status": "in_progress", "priority": 2},
            {"id": "beads-3", "title": "Closed Issue", "status": "closed", "priority": 2},
        ]
        for issue in beads_issues:
            beads_store.write_issue(issue)

        # Track create calls
        create_calls: list[dict[str, Any]] = []

        def track_create(**kwargs: Any) -> AzureDevOpsWorkItem:
            create_calls.append(kwargs)
            return make_ado_response(
                work_item_id=100 + len(create_calls),
                title=kwargs["title"],
            )

        mock_azdo_client.create_work_item.side_effect = track_create

        # Execute
        sync_engine.push()

        # Verify state mappings
        assert len(create_calls) == 3

        # open -> New
        open_call = next(c for c in create_calls if c["title"] == "Open Issue")
        assert open_call["state"] == "New"

        # in_progress -> Active
        progress_call = next(c for c in create_calls if c["title"] == "In Progress Issue")
        assert progress_call["state"] == "Active"

        # closed -> Closed
        closed_call = next(c for c in create_calls if c["title"] == "Closed Issue")
        assert closed_call["state"] == "Closed"

    def test_pull_maps_ado_state_to_beads_status(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that Azure DevOps states are correctly mapped to Beads statuses."""
        # Setup: Create Beads issues
        old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-1",
                "title": "Issue 1",
                "status": "open",
                "updated_at": old_time,
                "external_ref": "azdo:101",
            },
            {
                "id": "beads-2",
                "title": "Issue 2",
                "status": "open",
                "updated_at": old_time,
                "external_ref": "azdo:102",
            },
            {
                "id": "beads-3",
                "title": "Issue 3",
                "status": "open",
                "updated_at": old_time,
                "external_ref": "azdo:103",
            },
        ]
        for issue in beads_issues:
            beads_store.write_issue(issue)

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=3))
        sync_state.save()

        # Mock ADO work items with different states
        new_time = datetime.now(UTC).isoformat()
        mock_azdo_client.fetch_work_items_updated_since.return_value = [
            {
                "id": 101,
                "rev": 2,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/101",
                "fields": {
                    "System.Id": 101,
                    "System.Title": "Issue 1",
                    "System.Description": None,
                    "System.State": "Active",
                    "System.WorkItemType": "Task",
                    "System.ChangedDate": new_time,
                    "Microsoft.VSTS.Common.Priority": 2,
                },
            },
            {
                "id": 102,
                "rev": 2,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/102",
                "fields": {
                    "System.Id": 102,
                    "System.Title": "Issue 2",
                    "System.Description": None,
                    "System.State": "Closed",
                    "System.WorkItemType": "Task",
                    "System.ChangedDate": new_time,
                    "Microsoft.VSTS.Common.Priority": 2,
                },
            },
            {
                "id": 103,
                "rev": 2,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/103",
                "fields": {
                    "System.Id": 103,
                    "System.Title": "Issue 3",
                    "System.Description": None,
                    "System.State": "Removed",
                    "System.WorkItemType": "Task",
                    "System.ChangedDate": new_time,
                    "Microsoft.VSTS.Common.Priority": 2,
                },
            },
        ]

        # Execute
        sync_engine.pull()

        # Verify status mappings
        issue1 = beads_store.get_issue_by_id("beads-1")
        assert issue1 is not None
        assert issue1.get("status") == "in_progress"

        issue2 = beads_store.get_issue_by_id("beads-2")
        assert issue2 is not None
        assert issue2.get("status") == "closed"

        issue3 = beads_store.get_issue_by_id("beads-3")
        assert issue3 is not None
        assert issue3.get("status") == "closed"  # Removed -> closed


# ============================================================================
# Edge Case Tests
# ============================================================================


class TestEdgeCases:
    """Test edge cases and error handling."""

    def test_empty_beads_store(
        self, sync_engine: SyncEngine, mock_azdo_client: MagicMock
    ) -> None:
        """Test push with no Beads issues."""
        result = sync_engine.push()

        assert result.total_processed == 0
        mock_azdo_client.create_work_item.assert_not_called()

    def test_issue_without_id_skipped(
        self, sync_engine: SyncEngine, beads_store: BeadsStore, mock_azdo_client: MagicMock
    ) -> None:
        """Test that issues without ID are skipped gracefully."""
        # Write issue directly to file (bypassing validation)
        import json

        issues_path = beads_store.issues_path
        with issues_path.open("w") as f:
            json.dump({"title": "No ID Issue", "status": "open"}, f)
            f.write("\n")
            json.dump({"id": "valid-id", "title": "Valid Issue", "status": "open"}, f)
            f.write("\n")

        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=101, title="Valid Issue"
        )

        result = sync_engine.push()

        # Only valid issue should be processed
        assert len(result.created) == 1
        assert result.created[0] == "valid-id"

    def test_unlinked_ado_work_item_ignored_on_pull(
        self,
        sync_engine: SyncEngine,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that Azure DevOps work items without matching Beads issue are ignored."""
        # Setup: Empty Beads store (sync_engine has empty store from fixture)
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=1))
        sync_state.save()

        # Mock ADO work item that has no Beads mapping
        mock_azdo_client.fetch_work_items_updated_since.return_value = [
            {
                "id": 999,
                "rev": 1,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/999",
                "fields": {
                    "System.Id": 999,
                    "System.Title": "Orphan Work Item",
                    "System.Description": None,
                    "System.State": "New",
                    "System.WorkItemType": "Task",
                    "System.ChangedDate": datetime.now(UTC).isoformat(),
                    "Microsoft.VSTS.Common.Priority": 2,
                },
            }
        ]

        result = sync_engine.pull()

        # Should not fail, just skip
        assert len(result.pulled) == 0
        assert len(result.failed) == 0

    def test_summary_output(self) -> None:
        """Test SyncResult summary formatting."""
        result = SyncResult()
        result.created = ["a", "b"]
        result.updated = ["c"]
        result.skipped = ["d", "e", "f"]
        result.failed = [("g", "error")]

        summary = result.summary()
        assert "Created: 2" in summary
        assert "Updated: 1" in summary
        assert "Skipped: 3" in summary
        assert "Failed: 1" in summary

    def test_summary_with_pulled(self) -> None:
        """Test SyncResult summary includes pulled count."""
        result = SyncResult()
        result.pulled = ["a", "b"]
        result.skipped = ["c"]

        summary = result.summary()
        assert "Pulled: 2" in summary


# ============================================================================
# Hierarchy Sync Integration Tests
# ============================================================================


class TestHierarchySyncIntegration:
    """Integration tests for the full hierarchy sync workflow.

    Tests the complete epic → feature → task hierarchy sync with
    parent-child relationships in Azure DevOps.
    """

    def test_full_hierarchy_sync_epic_feature_task(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test complete hierarchy sync: epic → feature → task."""
        # Create full hierarchy in Beads
        beads_issues: list[BeadsIssue] = [
            {
                "id": "epic-auth",
                "title": "Authentication System",
                "description": "Implement auth",
                "status": "open",
                "priority": 1,
                "issue_type": "epic",
            },
            {
                "id": "feature-login",
                "title": "Login Feature",
                "description": "User login flow",
                "status": "open",
                "priority": 2,
                "issue_type": "feature",
                "dependencies": [{"depends_on_id": "epic-auth"}],
            },
            {
                "id": "task-form",
                "title": "Login Form UI",
                "status": "open",
                "priority": 2,
                "issue_type": "task",
                "dependencies": [{"depends_on_id": "feature-login"}],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        # Track API calls and return incrementing IDs
        work_item_counter = {"count": 0}

        def create_work_item(**kwargs: Any) -> AzureDevOpsWorkItem:
            work_item_counter["count"] += 1
            return make_ado_response(
                work_item_id=work_item_counter["count"],
                title=kwargs["title"],
                work_item_type=kwargs.get("work_item_type", "Task"),
            )

        mock_azdo_client.create_work_item.side_effect = create_work_item

        # Execute sync
        result = sync_engine.push()

        # Verify all items created
        assert len(result.created) == 3
        assert len(result.failed) == 0

        # Verify ordering: epics processed first, then features, then tasks
        calls = mock_azdo_client.create_work_item.call_args_list
        assert len(calls) == 3

        # First call should be epic
        assert calls[0].kwargs["title"] == "Authentication System"
        assert calls[0].kwargs["work_item_type"] == "Epic"

        # Second call should be feature with epic as parent
        assert calls[1].kwargs["title"] == "Login Feature"
        assert calls[1].kwargs["parent_id"] == 1  # Epic's ADO ID

        # Third call should be task with feature as parent
        assert calls[2].kwargs["title"] == "Login Form UI"
        assert calls[2].kwargs["parent_id"] == 2  # Feature's ADO ID

    def test_hierarchy_sync_updates_beads_external_refs(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test that sync updates Beads issues with correct external_refs."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "epic-1",
                "title": "Test Epic",
                "status": "open",
                "issue_type": "epic",
            },
            {
                "id": "feature-1",
                "title": "Test Feature",
                "status": "open",
                "issue_type": "feature",
                "dependencies": [{"depends_on_id": "epic-1"}],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        work_item_counter = {"count": 0}

        def create_work_item(**kwargs: Any) -> AzureDevOpsWorkItem:
            work_item_counter["count"] += 1
            return make_ado_response(
                work_item_id=work_item_counter["count"],
                title=kwargs["title"],
            )

        mock_azdo_client.create_work_item.side_effect = create_work_item

        sync_engine.push()

        # Verify epic has ADO ref
        epic = beads_store.get_issue_by_id("epic-1")
        assert epic is not None
        assert epic.get("external_ref") == "azdo:1"

        # Verify feature has ADO ref
        feature = beads_store.get_issue_by_id("feature-1")
        assert feature is not None
        assert feature.get("external_ref") == "azdo:2"

    def test_hierarchy_sync_with_orphan_tasks(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test tasks without feature parents are created as standalone work items."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "task-orphan",
                "title": "Standalone Task",
                "status": "open",
                "issue_type": "task",
                # No dependencies
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=101,
            title="Standalone Task",
        )

        result = sync_engine.push()

        assert "task-orphan" in result.created

        # Verify no parent_id set
        call_kwargs = mock_azdo_client.create_work_item.call_args.kwargs
        assert call_kwargs.get("parent_id") is None

    def test_hierarchy_sync_dry_run_preserves_state(
        self,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that dry-run doesn't modify Beads or call Azure DevOps API."""
        dry_run_engine = SyncEngine(
            beads_store=beads_store,
            azdo_client=mock_azdo_client,
            sync_state=sync_state,
            dry_run=True,
        )

        beads_issues: list[BeadsIssue] = [
            {
                "id": "epic-1",
                "title": "Test Epic",
                "status": "open",
                "issue_type": "epic",
            },
            {
                "id": "feature-1",
                "title": "Test Feature",
                "status": "open",
                "issue_type": "feature",
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        result = dry_run_engine.push()

        assert len(result.created) == 2
        mock_azdo_client.create_work_item.assert_not_called()

        # Verify Beads issues unchanged
        epic = beads_store.get_issue_by_id("epic-1")
        assert epic is not None
        assert epic.get("external_ref") is None

        feature = beads_store.get_issue_by_id("feature-1")
        assert feature is not None
        assert feature.get("external_ref") is None

    def test_hierarchy_sync_error_handling(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test that errors in one issue don't stop sync of others."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "epic-fail",
                "title": "Failing Epic",
                "status": "open",
                "issue_type": "epic",
            },
            {
                "id": "feature-1",
                "title": "Feature 1",
                "status": "open",
                "issue_type": "feature",
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        # Epic creation fails, feature succeeds
        call_count = {"count": 0}

        def create_with_failure(**kwargs: Any) -> AzureDevOpsWorkItem:
            call_count["count"] += 1
            if kwargs["work_item_type"] == "Epic":
                raise Exception("Epic creation failed")
            return make_ado_response(
                work_item_id=call_count["count"],
                title=kwargs["title"],
            )

        mock_azdo_client.create_work_item.side_effect = create_with_failure

        result = sync_engine.push()

        # Epic failed, feature succeeded
        assert len(result.failed) == 1
        assert result.failed[0][0] == "epic-fail"
        assert len(result.created) == 1
        assert result.created[0] == "feature-1"
