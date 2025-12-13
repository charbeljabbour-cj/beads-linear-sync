"""Integration tests for sync workflow.

Tests end-to-end sync scenarios:
- Push mode: Beads -> Linear (create & update)
- Pull-push mode: Linear -> Beads -> Linear
- No-change optimization (skip sync when nothing changed)
- Conflict resolution scenarios
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from beads_linear_sync.beads_store import BeadsIssue, BeadsStore
from beads_linear_sync.linear_client import LinearClient, LinearIssue
from beads_linear_sync.sync_engine import SyncEngine, SyncResult
from beads_linear_sync.sync_state import SyncState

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
def mock_linear_client() -> MagicMock:
    """Create a mock LinearClient."""
    client = MagicMock(spec=LinearClient)

    # Default workflow states
    client.get_workflow_states.return_value = {
        "Backlog": "state_backlog_id",
        "Todo": "state_todo_id",
        "In Progress": "state_progress_id",
        "Done": "state_done_id",
        "Canceled": "state_canceled_id",
    }

    return client


@pytest.fixture
def sync_engine(
    beads_store: BeadsStore, mock_linear_client: MagicMock, sync_state: SyncState
) -> SyncEngine:
    """Create a SyncEngine instance with mocked Linear client."""
    return SyncEngine(
        beads_store=beads_store,
        linear_client=mock_linear_client,
        sync_state=sync_state,
        dry_run=False,
    )


def write_beads_issues(beads_store: BeadsStore, issues: list[BeadsIssue]) -> None:
    """Helper to write multiple issues to the JSONL file."""
    for issue in issues:
        beads_store.write_issue(issue)


def make_linear_response(
    linear_id: str,
    identifier: str,
    title: str,
    state_name: str = "Backlog",
    updated_at: str | None = None,
) -> LinearIssue:
    """Helper to create a mock Linear issue response."""
    return {
        "id": linear_id,
        "identifier": identifier,
        "url": f"https://linear.app/team/issue/{identifier}",
        "title": title,
        "description": None,
        "updatedAt": updated_at or datetime.now(UTC).isoformat(),
        "state": {"id": f"state_{state_name.lower()}_id", "name": state_name},
    }


# ============================================================================
# Push Mode Tests
# ============================================================================


class TestPushMode:
    """Test push sync (Beads -> Linear)."""

    def test_push_creates_new_linear_issue(
        self, sync_engine: SyncEngine, beads_store: BeadsStore, mock_linear_client: MagicMock
    ) -> None:
        """Test that push creates a new Linear issue for unmapped Beads issue."""
        # Setup: Create a Beads issue without external_ref
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Test Issue",
            "description": "Test description",
            "status": "open",
            "priority": 2,
        }
        write_beads_issues(beads_store, [beads_issue])

        # Mock Linear create response
        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-abc",
            identifier="TEAM-1",
            title="Test Issue",
        )

        # Execute
        result = sync_engine.push()

        # Verify
        assert len(result.created) == 1
        assert result.created[0] == "beads-123"
        assert len(result.updated) == 0
        assert len(result.failed) == 0

        # Verify Linear API was called
        mock_linear_client.create_issue.assert_called_once()
        call_kwargs = mock_linear_client.create_issue.call_args.kwargs
        assert call_kwargs["title"] == "Test Issue"
        assert "beads-123" in call_kwargs["description"]

    def test_push_updates_existing_linear_issue(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that push updates an existing Linear issue when Beads content changed."""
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
            "external_ref": "linear:linear-abc",
            "updated_at": recent_time,  # Updated after last sync
        }
        write_beads_issues(beads_store, [beads_issue])

        # Mock Linear update response
        mock_linear_client.update_issue.return_value = make_linear_response(
            linear_id="linear-abc",
            identifier="TEAM-1",
            title="Updated Title",
            state_name="In Progress",
        )

        # Execute
        result = sync_engine.push()

        # Verify
        assert len(result.updated) == 1
        assert result.updated[0] == "beads-123"
        assert len(result.created) == 0
        assert len(result.failed) == 0

        # Verify Linear API was called with correct parameters
        mock_linear_client.update_issue.assert_called_once()
        call_kwargs = mock_linear_client.update_issue.call_args.kwargs
        assert call_kwargs["issue_id"] == "linear-abc"
        assert call_kwargs["title"] == "Updated Title"

    def test_push_skips_unchanged_issues(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that push skips issues that haven't changed."""
        # Setup: Set last sync to NOW (recent sync)
        sync_state.set_last_sync(datetime.now(UTC))
        sync_state.save()

        # Create a Beads issue with external_ref and OLD updated_at (before last sync)
        old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Unchanged Issue",
            "description": "Same description",
            "status": "open",
            "priority": 2,
            "external_ref": "linear:linear-abc",
            "updated_at": old_time,  # Updated BEFORE last sync
        }
        write_beads_issues(beads_store, [beads_issue])

        # Execute
        result = sync_engine.push()

        # Verify - issue is skipped because updated_at < last_sync
        assert len(result.skipped) == 1
        assert result.skipped[0] == "beads-123"
        assert len(result.created) == 0
        assert len(result.updated) == 0

        # Verify Linear API was NOT called
        mock_linear_client.create_issue.assert_not_called()
        mock_linear_client.update_issue.assert_not_called()

    def test_push_handles_api_error(
        self, sync_engine: SyncEngine, beads_store: BeadsStore, mock_linear_client: MagicMock
    ) -> None:
        """Test that push handles Linear API errors gracefully."""
        # Setup: Create a Beads issue
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Test Issue",
            "status": "open",
            "priority": 2,
        }
        write_beads_issues(beads_store, [beads_issue])

        # Mock Linear API error
        mock_linear_client.create_issue.side_effect = Exception("API rate limit exceeded")

        # Execute
        result = sync_engine.push()

        # Verify error was captured
        assert len(result.failed) == 1
        assert result.failed[0][0] == "beads-123"
        # Error is wrapped in LinearSyncError, so just check it contains the issue ID
        assert "beads-123" in result.failed[0][1]


# ============================================================================
# Pull-Push Mode Tests
# ============================================================================


class TestPullPushMode:
    """Test pull-push sync (Linear -> Beads -> Linear)."""

    def test_pull_updates_beads_from_linear(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that pull updates Beads issues from Linear when Linear is newer."""
        # Setup: Create a Beads issue that's older than Linear
        old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Old Beads Title",
            "description": "Old description",
            "status": "open",
            "priority": 2,
            "updated_at": old_time,
            "external_ref": "linear:linear-abc",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Set last sync to before Linear update
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=3))
        sync_state.save()

        # Mock Linear issue that's newer
        new_time = datetime.now(UTC).isoformat()
        mock_linear_client.fetch_issues_updated_since.return_value = [
            {
                "id": "linear-abc",
                "identifier": "TEAM-1",
                "url": "https://linear.app/team/issue/TEAM-1",
                "title": "New Linear Title",
                "description": "New description from Linear",
                "updatedAt": new_time,
                "state": {"id": "state_progress_id", "name": "In Progress"},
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
        assert updated_issue.get("title") == "New Linear Title"
        assert updated_issue.get("description") == "New description from Linear"
        assert updated_issue.get("status") == "in_progress"

    def test_pull_skips_when_beads_is_newer(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that pull skips update when Beads issue is newer than Linear."""
        # Setup: Create a Beads issue that's newer than Linear
        new_time = datetime.now(UTC).isoformat()
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "New Beads Title",
            "description": "New description",
            "status": "in_progress",
            "priority": 1,
            "updated_at": new_time,
            "external_ref": "linear:linear-abc",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=3))
        sync_state.save()

        # Mock Linear issue that's older
        old_time = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        mock_linear_client.fetch_issues_updated_since.return_value = [
            {
                "id": "linear-abc",
                "identifier": "TEAM-1",
                "url": "https://linear.app/team/issue/TEAM-1",
                "title": "Old Linear Title",
                "description": "Old description",
                "updatedAt": old_time,
                "state": {"id": "state_backlog_id", "name": "Backlog"},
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
        mock_linear_client: MagicMock,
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
                "external_ref": "linear:linear-abc",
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

        # Mock Linear - one issue to pull
        new_time = datetime.now(UTC).isoformat()
        mock_linear_client.fetch_issues_updated_since.return_value = [
            {
                "id": "linear-abc",
                "identifier": "TEAM-1",
                "url": "https://linear.app/team/issue/TEAM-1",
                "title": "Updated from Linear",
                "description": "Linear update",
                "updatedAt": new_time,
                "state": {"id": "state_done_id", "name": "Done"},
            }
        ]

        # Mock Linear create for push
        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-def",
            identifier="TEAM-2",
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
# No-Change Optimization Tests
# ============================================================================


class TestNoChangeOptimization:
    """Test no-change optimization (skip sync when nothing changed)."""

    def test_skip_push_when_no_changes(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that push is skipped entirely when no issues have changed."""
        # Setup: Set last sync to NOW (recent sync)
        sync_state.set_last_sync(datetime.now(UTC))
        sync_state.save()

        # Create Beads issues with OLD updated_at (before last sync)
        old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-123",
                "title": "Issue 1",
                "status": "open",
                "priority": 2,
                "external_ref": "linear:linear-abc",
                "updated_at": old_time,
            },
            {
                "id": "beads-456",
                "title": "Issue 2",
                "status": "closed",
                "priority": 3,
                "external_ref": "linear:linear-def",
                "updated_at": old_time,
            },
        ]
        for issue in beads_issues:
            beads_store.write_issue(issue)

        # Execute
        result = sync_engine.push()

        # Verify all skipped (both updated before last_sync)
        assert len(result.skipped) == 2
        assert len(result.created) == 0
        assert len(result.updated) == 0

        # Verify Linear API was NOT called
        mock_linear_client.create_issue.assert_not_called()
        mock_linear_client.update_issue.assert_not_called()

    def test_push_after_issue_change(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that push runs when an issue changes after previous push."""
        # Setup: Set last sync to 1 hour ago
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=1))
        sync_state.save()

        # Create a modified issue with a RECENT updated_at (after last_sync)
        recent_time = datetime.now(UTC).isoformat()
        modified_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Modified Title",
            "status": "in_progress",
            "priority": 1,
            "external_ref": "linear:linear-abc",
            "updated_at": recent_time,  # Updated AFTER last sync
        }
        beads_store.write_issue(modified_issue)

        # Mock Linear update
        mock_linear_client.update_issue.return_value = make_linear_response(
            linear_id="linear-abc",
            identifier="TEAM-1",
            title="Modified Title",
            state_name="In Progress",
        )

        # Execute
        result = sync_engine.push()

        # Verify update occurred
        assert len(result.updated) == 1
        assert result.updated[0] == "beads-123"
        mock_linear_client.update_issue.assert_called_once()


# ============================================================================
# Conflict Resolution Tests
# ============================================================================


class TestConflictResolution:
    """Test conflict resolution scenarios."""

    def test_beads_wins_on_tie(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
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
            "external_ref": "linear:linear-abc",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=1))
        sync_state.save()

        # Mock Linear with same timestamp
        mock_linear_client.fetch_issues_updated_since.return_value = [
            {
                "id": "linear-abc",
                "identifier": "TEAM-1",
                "url": "https://linear.app/team/issue/TEAM-1",
                "title": "Linear Title",
                "description": "Linear description",
                "updatedAt": same_time,
                "state": {"id": "state_backlog_id", "name": "Backlog"},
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

    def test_linear_wins_when_significantly_newer(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that Linear wins when it's significantly newer."""
        # Setup: Beads is old
        old_time = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Old Beads Title",
            "status": "open",
            "priority": 2,
            "updated_at": old_time,
            "external_ref": "linear:linear-abc",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(days=2))
        sync_state.save()

        # Mock Linear that's much newer
        new_time = datetime.now(UTC).isoformat()
        mock_linear_client.fetch_issues_updated_since.return_value = [
            {
                "id": "linear-abc",
                "identifier": "TEAM-1",
                "url": "https://linear.app/team/issue/TEAM-1",
                "title": "New Linear Title",
                "description": "Updated in Linear",
                "updatedAt": new_time,
                "state": {"id": "state_done_id", "name": "Done"},
            }
        ]

        # Execute pull
        result = sync_engine.pull()

        # Verify Linear wins
        assert len(result.pulled) == 1
        assert len(result.skipped) == 0

        # Verify Beads issue was updated
        updated_issue = beads_store.get_issue_by_id("beads-123")
        assert updated_issue is not None
        assert updated_issue.get("title") == "New Linear Title"
        assert updated_issue.get("status") == "closed"

    def test_conflict_with_missing_beads_timestamp(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test conflict resolution when Beads issue has no timestamp."""
        # Setup: Beads issue without updated_at
        beads_issue: BeadsIssue = {
            "id": "beads-123",
            "title": "Beads Title",
            "status": "open",
            "priority": 2,
            "external_ref": "linear:linear-abc",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=1))
        sync_state.save()

        # Mock Linear with timestamp
        mock_linear_client.fetch_issues_updated_since.return_value = [
            {
                "id": "linear-abc",
                "identifier": "TEAM-1",
                "url": "https://linear.app/team/issue/TEAM-1",
                "title": "Linear Title",
                "description": "Linear description",
                "updatedAt": datetime.now(UTC).isoformat(),
                "state": {"id": "state_backlog_id", "name": "Backlog"},
            }
        ]

        # Execute pull - Linear should win since Beads has no timestamp (epoch)
        result = sync_engine.pull()

        # Verify Linear wins
        assert len(result.pulled) == 1


# ============================================================================
# Dry Run Tests
# ============================================================================


class TestDryRun:
    """Test dry-run mode."""

    def test_dry_run_does_not_create_linear_issue(
        self, beads_store: BeadsStore, mock_linear_client: MagicMock, sync_state: SyncState
    ) -> None:
        """Test that dry-run mode doesn't actually create Linear issues."""
        # Create sync engine in dry-run mode
        sync_engine = SyncEngine(
            beads_store=beads_store,
            linear_client=mock_linear_client,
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
        mock_linear_client.create_issue.assert_not_called()

        # Verify Beads issue was NOT updated with external_ref
        unchanged_issue = beads_store.get_issue_by_id("beads-123")
        assert unchanged_issue is not None
        assert unchanged_issue.get("external_ref") is None

    def test_dry_run_does_not_update_beads(
        self, beads_store: BeadsStore, mock_linear_client: MagicMock, sync_state: SyncState
    ) -> None:
        """Test that dry-run mode doesn't update Beads issues during pull."""
        # Create sync engine in dry-run mode
        sync_engine = SyncEngine(
            beads_store=beads_store,
            linear_client=mock_linear_client,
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
            "external_ref": "linear:linear-abc",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=3))
        sync_state.save()

        # Mock newer Linear issue
        mock_linear_client.fetch_issues_updated_since.return_value = [
            {
                "id": "linear-abc",
                "identifier": "TEAM-1",
                "url": "https://linear.app/team/issue/TEAM-1",
                "title": "New Title",
                "description": "New description",
                "updatedAt": datetime.now(UTC).isoformat(),
                "state": {"id": "state_done_id", "name": "Done"},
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

    def test_push_maps_beads_status_to_linear_state(
        self, sync_engine: SyncEngine, beads_store: BeadsStore, mock_linear_client: MagicMock
    ) -> None:
        """Test that Beads statuses are correctly mapped to Linear states."""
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

        def track_create(**kwargs: Any) -> LinearIssue:
            create_calls.append(kwargs)
            return make_linear_response(
                linear_id=f"linear-{len(create_calls)}",
                identifier=f"TEAM-{len(create_calls)}",
                title=kwargs["title"],
            )

        mock_linear_client.create_issue.side_effect = track_create

        # Execute
        sync_engine.push()

        # Verify state mappings
        assert len(create_calls) == 3

        # open -> Backlog
        open_call = next(c for c in create_calls if c["title"] == "Open Issue")
        assert open_call["state_id"] == "state_backlog_id"

        # in_progress -> In Progress
        progress_call = next(c for c in create_calls if c["title"] == "In Progress Issue")
        assert progress_call["state_id"] == "state_progress_id"

        # closed -> Done
        closed_call = next(c for c in create_calls if c["title"] == "Closed Issue")
        assert closed_call["state_id"] == "state_done_id"

    def test_pull_maps_linear_state_to_beads_status(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that Linear states are correctly mapped to Beads statuses."""
        # Setup: Create Beads issues
        old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-1",
                "title": "Issue 1",
                "status": "open",
                "updated_at": old_time,
                "external_ref": "linear:linear-1",
            },
            {
                "id": "beads-2",
                "title": "Issue 2",
                "status": "open",
                "updated_at": old_time,
                "external_ref": "linear:linear-2",
            },
            {
                "id": "beads-3",
                "title": "Issue 3",
                "status": "open",
                "updated_at": old_time,
                "external_ref": "linear:linear-3",
            },
        ]
        for issue in beads_issues:
            beads_store.write_issue(issue)

        # Set last sync
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=3))
        sync_state.save()

        # Mock Linear issues with different states
        new_time = datetime.now(UTC).isoformat()
        mock_linear_client.fetch_issues_updated_since.return_value = [
            {
                "id": "linear-1",
                "identifier": "TEAM-1",
                "url": "https://linear.app/team/issue/TEAM-1",
                "title": "Issue 1",
                "description": None,
                "updatedAt": new_time,
                "state": {"id": "state_progress_id", "name": "In Progress"},
            },
            {
                "id": "linear-2",
                "identifier": "TEAM-2",
                "url": "https://linear.app/team/issue/TEAM-2",
                "title": "Issue 2",
                "description": None,
                "updatedAt": new_time,
                "state": {"id": "state_done_id", "name": "Done"},
            },
            {
                "id": "linear-3",
                "identifier": "TEAM-3",
                "url": "https://linear.app/team/issue/TEAM-3",
                "title": "Issue 3",
                "description": None,
                "updatedAt": new_time,
                "state": {"id": "state_canceled_id", "name": "Canceled"},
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
        assert issue3.get("status") == "closed"  # Canceled -> closed


# ============================================================================
# Edge Case Tests
# ============================================================================


class TestEdgeCases:
    """Test edge cases and error handling."""

    def test_empty_beads_store(
        self, sync_engine: SyncEngine, mock_linear_client: MagicMock
    ) -> None:
        """Test push with no Beads issues."""
        result = sync_engine.push()

        assert result.total_processed == 0
        mock_linear_client.create_issue.assert_not_called()

    def test_issue_without_id_skipped(
        self, sync_engine: SyncEngine, beads_store: BeadsStore, mock_linear_client: MagicMock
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

        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-abc", identifier="TEAM-1", title="Valid Issue"
        )

        result = sync_engine.push()

        # Only valid issue should be processed
        assert len(result.created) == 1
        assert result.created[0] == "valid-id"

    def test_unlinked_linear_issue_ignored_on_pull(
        self,
        sync_engine: SyncEngine,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that Linear issues without matching Beads issue are ignored."""
        # Setup: Empty Beads store (sync_engine has empty store from fixture)
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=1))
        sync_state.save()

        # Mock Linear issue that has no Beads mapping
        mock_linear_client.fetch_issues_updated_since.return_value = [
            {
                "id": "linear-orphan",
                "identifier": "TEAM-999",
                "url": "https://linear.app/team/issue/TEAM-999",
                "title": "Orphan Issue",
                "description": None,
                "updatedAt": datetime.now(UTC).isoformat(),
                "state": {"id": "state_backlog_id", "name": "Backlog"},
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
    milestones, parent issues, and sub-issues.
    """

    def test_full_hierarchy_sync_epic_feature_task(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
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

        # Track API calls
        create_calls: list[tuple[str, dict[str, Any]]] = []

        def track_milestone(**kwargs: Any) -> dict[str, Any]:
            create_calls.append(("milestone", kwargs))
            return {
                "id": "milestone-auth-123",
                "name": kwargs["name"],
                "description": kwargs.get("description"),
                "targetDate": None,
                "sortOrder": 0.0,
            }

        def track_issue(**kwargs: Any) -> LinearIssue:
            create_calls.append(("issue", kwargs))
            return make_linear_response(
                linear_id=f"linear-{len(create_calls)}",
                identifier=f"TEAM-{len(create_calls)}",
                title=kwargs["title"],
            )

        mock_linear_client.create_milestone.side_effect = track_milestone
        mock_linear_client.create_issue.side_effect = track_issue

        # Execute sync
        result = sync_engine.push()

        # Verify all items created
        assert len(result.created) == 3
        assert len(result.failed) == 0

        # Verify ordering: milestone first, then feature, then task
        assert create_calls[0][0] == "milestone"
        assert create_calls[0][1]["name"] == "Authentication System"

        assert create_calls[1][0] == "issue"
        assert create_calls[1][1]["title"] == "Login Feature"
        assert create_calls[1][1]["milestone_id"] == "milestone-auth-123"

        assert create_calls[2][0] == "issue"
        assert create_calls[2][1]["title"] == "Login Form UI"
        # Task has feature as parent
        assert create_calls[2][1]["parent_id"] == "linear-2"

    def test_hierarchy_sync_updates_beads_external_refs(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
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

        mock_linear_client.create_milestone.return_value = {
            "id": "milestone-xyz",
            "name": "Test Epic",
            "description": None,
            "targetDate": None,
            "sortOrder": 0.0,
        }
        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-feature-abc",
            identifier="TEAM-1",
            title="Test Feature",
        )

        sync_engine.push()

        # Verify epic has milestone ref
        epic = beads_store.get_issue_by_id("epic-1")
        assert epic is not None
        assert epic.get("external_ref") == "linear:milestone:milestone-xyz"

        # Verify feature has issue ref
        feature = beads_store.get_issue_by_id("feature-1")
        assert feature is not None
        assert feature.get("external_ref") == "linear:linear-feature-abc"

    def test_hierarchy_sync_incremental_updates(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test incremental sync after initial hierarchy creation."""
        # Initial sync with epic already mapped
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=1))
        sync_state.save()

        beads_issues: list[BeadsIssue] = [
            {
                "id": "epic-1",
                "title": "Existing Epic",
                "status": "open",
                "issue_type": "epic",
                "external_ref": "linear:milestone:milestone-existing",
                "updated_at": (datetime.now(UTC) - timedelta(hours=2)).isoformat(),
            },
            {
                "id": "feature-new",
                "title": "New Feature",
                "status": "open",
                "issue_type": "feature",
                "dependencies": [{"depends_on_id": "epic-1"}],
                # No external_ref - new feature
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-new-feature",
            identifier="TEAM-1",
            title="New Feature",
        )

        result = sync_engine.push()

        # Epic should be skipped (unchanged)
        assert "epic-1" in result.skipped

        # Feature should be created
        assert "feature-new" in result.created

        # Verify feature linked to existing milestone
        mock_linear_client.create_issue.assert_called_once()
        call_kwargs = mock_linear_client.create_issue.call_args.kwargs
        assert call_kwargs["milestone_id"] == "milestone-existing"

    def test_hierarchy_sync_multiple_features_under_epic(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test multiple features under single epic with multiple tasks."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "epic-main",
                "title": "Main Epic",
                "status": "open",
                "issue_type": "epic",
            },
            {
                "id": "feature-a",
                "title": "Feature A",
                "status": "open",
                "issue_type": "feature",
                "dependencies": [{"depends_on_id": "epic-main"}],
            },
            {
                "id": "feature-b",
                "title": "Feature B",
                "status": "open",
                "issue_type": "feature",
                "dependencies": [{"depends_on_id": "epic-main"}],
            },
            {
                "id": "task-a1",
                "title": "Task A1",
                "status": "open",
                "issue_type": "task",
                "dependencies": [{"depends_on_id": "feature-a"}],
            },
            {
                "id": "task-b1",
                "title": "Task B1",
                "status": "open",
                "issue_type": "task",
                "dependencies": [{"depends_on_id": "feature-b"}],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        issue_id_counter = {"count": 0}

        def create_milestone(**kwargs: Any) -> dict[str, Any]:
            return {
                "id": "milestone-main",
                "name": kwargs["name"],
                "description": None,
                "targetDate": None,
                "sortOrder": 0.0,
            }

        def create_issue(**kwargs: Any) -> LinearIssue:
            issue_id_counter["count"] += 1
            return make_linear_response(
                linear_id=f"linear-issue-{issue_id_counter['count']}",
                identifier=f"TEAM-{issue_id_counter['count']}",
                title=kwargs["title"],
            )

        mock_linear_client.create_milestone.side_effect = create_milestone
        mock_linear_client.create_issue.side_effect = create_issue

        result = sync_engine.push()

        # All items should be created
        assert len(result.created) == 5

        # Verify features linked to milestone
        feature_calls = [
            c for c in mock_linear_client.create_issue.call_args_list
            if "Feature" in c.kwargs["title"]
        ]
        assert len(feature_calls) == 2
        for call in feature_calls:
            assert call.kwargs["milestone_id"] == "milestone-main"

    def test_hierarchy_sync_with_orphan_tasks(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test tasks without feature parents are created as standalone issues."""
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

        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-orphan",
            identifier="TEAM-1",
            title="Standalone Task",
        )

        result = sync_engine.push()

        assert "task-orphan" in result.created

        # Verify no parent_id set
        call_kwargs = mock_linear_client.create_issue.call_args.kwargs
        assert call_kwargs.get("parent_id") is None
        assert call_kwargs.get("milestone_id") is None

    def test_hierarchy_sync_dry_run_preserves_state(
        self,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that dry-run doesn't modify Beads or call Linear API."""
        dry_run_engine = SyncEngine(
            beads_store=beads_store,
            linear_client=mock_linear_client,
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
        mock_linear_client.create_milestone.assert_not_called()
        mock_linear_client.create_issue.assert_not_called()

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
        mock_linear_client: MagicMock,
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
        mock_linear_client.create_milestone.side_effect = Exception("Milestone creation failed")
        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-feature",
            identifier="TEAM-1",
            title="Feature 1",
        )

        result = sync_engine.push()

        # Epic failed, feature succeeded
        assert len(result.failed) == 1
        assert result.failed[0][0] == "epic-fail"
        assert len(result.created) == 1
        assert result.created[0] == "feature-1"
