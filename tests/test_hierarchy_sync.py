"""Unit tests for hierarchy sync functionality.

Tests:
- Milestone extraction from external_ref
- Epic to milestone sync
- Feature to parent issue linking
- Task to sub-issue creation
- Processing order (epics → features → tasks)
- LinearClient milestone methods
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from beads_linear_sync.beads_store import BeadsIssue, BeadsStore
from beads_linear_sync.linear_client import LinearClient, LinearIssue, LinearMilestone
from beads_linear_sync.sync_engine import SyncEngine
from beads_linear_sync.sync_state import SyncState

# pyright: reportPrivateUsage=false
# pyright: reportTypedDictNotRequiredAccess=false


# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def temp_beads_dir(tmp_path: Path) -> Path:
    """Create a temporary .beads directory with valid metadata."""
    beads_dir = tmp_path / ".beads"
    beads_dir.mkdir()

    metadata_path = beads_dir / "metadata.json"
    metadata_path.write_text('{"database": "beads.db", "jsonl_export": "issues.jsonl"}')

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
    """Create a mock LinearClient with milestone support."""
    client = MagicMock(spec=LinearClient)

    # Default workflow states
    client.get_workflow_states.return_value = {
        "Backlog": "state_backlog_id",
        "Todo": "state_todo_id",
        "In Progress": "state_progress_id",
        "Done": "state_done_id",
    }

    # Default labels
    client.get_labels.return_value = []
    client.get_or_create_label.return_value = "label_id"

    # Default milestones
    client.get_milestones.return_value = []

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
) -> LinearIssue:
    """Helper to create a mock Linear issue response."""
    return {
        "id": linear_id,
        "identifier": identifier,
        "url": f"https://linear.app/team/issue/{identifier}",
        "title": title,
        "description": None,
        "updatedAt": datetime.now(UTC).isoformat(),
        "state": {"id": f"state_{state_name.lower()}_id", "name": state_name},
    }


def make_milestone_response(
    milestone_id: str,
    name: str,
    description: str | None = None,
) -> LinearMilestone:
    """Helper to create a mock Linear milestone response."""
    return {
        "id": milestone_id,
        "name": name,
        "description": description,
        "targetDate": None,
        "sortOrder": 0.0,
    }


# ============================================================================
# Tests for _extract_milestone_id
# ============================================================================


class TestExtractMilestoneId:
    """Test milestone ID extraction from external_ref."""

    def test_extract_milestone_id_valid(self, sync_engine: SyncEngine) -> None:
        """Test extracting valid milestone ID."""
        external_ref = "linear:milestone:milestone-123"
        result = sync_engine._extract_milestone_id(external_ref)
        assert result == "milestone-123"

    def test_extract_milestone_id_none(self, sync_engine: SyncEngine) -> None:
        """Test extracting from None returns None."""
        assert sync_engine._extract_milestone_id(None) is None

    def test_extract_milestone_id_empty(self, sync_engine: SyncEngine) -> None:
        """Test extracting from empty string returns None."""
        assert sync_engine._extract_milestone_id("") is None

    def test_extract_milestone_id_regular_issue(self, sync_engine: SyncEngine) -> None:
        """Test that regular issue refs don't match milestone pattern."""
        external_ref = "linear:issue-456"
        assert sync_engine._extract_milestone_id(external_ref) is None

    def test_extract_milestone_id_different_prefix(self, sync_engine: SyncEngine) -> None:
        """Test that different prefixes don't match."""
        assert sync_engine._extract_milestone_id("jira:milestone:123") is None
        assert sync_engine._extract_milestone_id("github:milestone:123") is None


# ============================================================================
# Tests for _extract_linear_id
# ============================================================================


class TestExtractLinearId:
    """Test Linear issue ID extraction from external_ref."""

    def test_extract_linear_id_valid(self, sync_engine: SyncEngine) -> None:
        """Test extracting valid Linear issue ID."""
        external_ref = "linear:issue-123"
        result = sync_engine._extract_linear_id(external_ref)
        assert result == "issue-123"

    def test_extract_linear_id_none(self, sync_engine: SyncEngine) -> None:
        """Test extracting from None returns None."""
        assert sync_engine._extract_linear_id(None) is None

    def test_extract_linear_id_empty(self, sync_engine: SyncEngine) -> None:
        """Test extracting from empty string returns None."""
        assert sync_engine._extract_linear_id("") is None

    def test_extract_linear_id_milestone_ref_returns_none(self, sync_engine: SyncEngine) -> None:
        """Test that milestone refs return None (not a regular issue)."""
        external_ref = "linear:milestone:milestone-456"
        assert sync_engine._extract_linear_id(external_ref) is None

    def test_extract_linear_id_different_prefix(self, sync_engine: SyncEngine) -> None:
        """Test that different prefixes don't match."""
        assert sync_engine._extract_linear_id("jira:issue-123") is None


# ============================================================================
# Tests for Epic to Milestone Sync
# ============================================================================


class TestEpicToMilestoneSync:
    """Test syncing Beads epics to Linear milestones."""

    def test_push_creates_milestone_for_new_epic(
        self, sync_engine: SyncEngine, beads_store: BeadsStore, mock_linear_client: MagicMock
    ) -> None:
        """Test that push creates a milestone for an epic without external_ref."""
        beads_issue: BeadsIssue = {
            "id": "beads-epic-1",
            "title": "Epic: User Authentication",
            "description": "Implement user auth system",
            "status": "open",
            "priority": 1,
            "issue_type": "epic",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Mock milestone creation (uses get_or_create for idempotency)
        mock_linear_client.get_or_create_milestone.return_value = "milestone-abc"

        result = sync_engine.push()

        assert len(result.created) == 1
        assert result.created[0] == "beads-epic-1"

        # Verify milestone was created via get_or_create
        mock_linear_client.get_or_create_milestone.assert_called_once()
        call_kwargs = mock_linear_client.get_or_create_milestone.call_args.kwargs
        assert call_kwargs["name"] == "Epic: User Authentication"
        assert "beads-epic-1" in call_kwargs["description"]

    def test_push_updates_milestone_for_existing_epic(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that push updates milestone when epic content changed."""
        # Set last sync to the past
        sync_state.set_last_sync(datetime.now(UTC) - timedelta(hours=2))
        sync_state.save()

        beads_issue: BeadsIssue = {
            "id": "beads-epic-1",
            "title": "Updated Epic Title",
            "description": "Updated description",
            "status": "in_progress",
            "priority": 1,
            "issue_type": "epic",
            "external_ref": "linear:milestone:milestone-abc",
            "updated_at": datetime.now(UTC).isoformat(),
        }
        write_beads_issues(beads_store, [beads_issue])

        # Mock milestone update
        mock_linear_client.update_milestone.return_value = make_milestone_response(
            milestone_id="milestone-abc",
            name="Updated Epic Title",
        )

        result = sync_engine.push()

        assert len(result.updated) == 1
        assert result.updated[0] == "beads-epic-1"

        mock_linear_client.update_milestone.assert_called_once()
        call_kwargs = mock_linear_client.update_milestone.call_args.kwargs
        assert call_kwargs["milestone_id"] == "milestone-abc"
        assert call_kwargs["name"] == "Updated Epic Title"

    def test_push_always_updates_epic(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that push always updates epics (no skipping)."""
        # Set last sync to NOW
        sync_state.set_last_sync(datetime.now(UTC))
        sync_state.save()

        old_time = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        beads_issue: BeadsIssue = {
            "id": "beads-epic-1",
            "title": "Epic Title",
            "status": "open",
            "priority": 1,
            "issue_type": "epic",
            "external_ref": "linear:milestone:milestone-abc",
            "updated_at": old_time,
        }
        write_beads_issues(beads_store, [beads_issue])

        result = sync_engine.push()

        # Should always update, never skip
        assert len(result.updated) == 1
        assert result.updated[0] == "beads-epic-1"
        mock_linear_client.update_milestone.assert_called_once()

    def test_epic_updates_beads_with_milestone_ref(
        self, sync_engine: SyncEngine, beads_store: BeadsStore, mock_linear_client: MagicMock
    ) -> None:
        """Test that Beads epic is updated with milestone external_ref after creation."""
        beads_issue: BeadsIssue = {
            "id": "beads-epic-1",
            "title": "New Epic",
            "status": "open",
            "priority": 2,
            "issue_type": "epic",
        }
        write_beads_issues(beads_store, [beads_issue])

        # Mock milestone creation (uses get_or_create for idempotency)
        mock_linear_client.get_or_create_milestone.return_value = "milestone-xyz"

        sync_engine.push()

        # Verify Beads issue was updated with milestone ref
        updated_issue = beads_store.get_issue_by_id("beads-epic-1")
        assert updated_issue is not None
        assert updated_issue.get("external_ref") == "linear:milestone:milestone-xyz"


# ============================================================================
# Tests for Feature Sync with Milestone Association
# ============================================================================


class TestFeatureToMilestoneAssociation:
    """Test that features are associated with milestones from epic dependencies."""

    def test_feature_inherits_milestone_from_epic_parent(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test that features are linked to the milestone of their epic parent."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-epic-1",
                "title": "Auth Epic",
                "status": "open",
                "issue_type": "epic",
                "external_ref": "linear:milestone:milestone-auth",
            },
            {
                "id": "beads-feature-1",
                "title": "Login Feature",
                "status": "open",
                "issue_type": "feature",
                "dependencies": [{"depends_on_id": "beads-epic-1"}],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        # Mock feature creation
        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-feature-1",
            identifier="TEAM-1",
            title="Login Feature",
        )

        sync_engine.push()

        # Verify feature was created with milestone association
        mock_linear_client.create_issue.assert_called_once()
        call_kwargs = mock_linear_client.create_issue.call_args.kwargs
        assert call_kwargs["milestone_id"] == "milestone-auth"
        # Features should NOT have parent_id (only tasks have parent issues)
        assert call_kwargs.get("parent_id") is None

    def test_feature_without_epic_has_no_milestone(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test that features without epic dependencies have no milestone."""
        beads_issue: BeadsIssue = {
            "id": "beads-feature-1",
            "title": "Standalone Feature",
            "status": "open",
            "issue_type": "feature",
        }
        write_beads_issues(beads_store, [beads_issue])

        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-feature-1",
            identifier="TEAM-1",
            title="Standalone Feature",
        )

        sync_engine.push()

        call_kwargs = mock_linear_client.create_issue.call_args.kwargs
        assert call_kwargs.get("milestone_id") is None


# ============================================================================
# Tests for Task to Sub-Issue Sync
# ============================================================================


class TestTaskToSubIssueSync:
    """Test syncing Beads tasks as Linear sub-issues under features."""

    def test_task_becomes_sub_issue_of_feature(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test that tasks are created as sub-issues under their feature parent."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-feature-1",
                "title": "Login Feature",
                "status": "open",
                "issue_type": "feature",
                "external_ref": "linear:linear-feature-abc",
            },
            {
                "id": "beads-task-1",
                "title": "Implement login form",
                "status": "open",
                "issue_type": "task",
                "dependencies": [{"depends_on_id": "beads-feature-1"}],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-task-1",
            identifier="TEAM-2",
            title="Implement login form",
        )

        sync_engine.push()

        # Verify task was created with parent_id
        mock_linear_client.create_issue.assert_called_once()
        call_kwargs = mock_linear_client.create_issue.call_args.kwargs
        assert call_kwargs["parent_id"] == "linear-feature-abc"

    def test_task_inherits_milestone_and_parent(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test that tasks inherit both milestone (from epic) and parent (from feature).

        Note: Milestone inheritance requires direct dependency on epic.
        The task must depend on both the feature (for parent) and epic (for milestone).
        """
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-epic-1",
                "title": "Auth Epic",
                "status": "open",
                "issue_type": "epic",
                "external_ref": "linear:milestone:milestone-auth",
            },
            {
                "id": "beads-feature-1",
                "title": "Login Feature",
                "status": "open",
                "issue_type": "feature",
                "external_ref": "linear:linear-feature-abc",
                "dependencies": [{"depends_on_id": "beads-epic-1"}],
            },
            {
                "id": "beads-task-1",
                "title": "Implement login",
                "status": "open",
                "issue_type": "task",
                # Task depends on both feature (for parent) and epic (for milestone)
                "dependencies": [
                    {"depends_on_id": "beads-feature-1"},
                    {"depends_on_id": "beads-epic-1"},
                ],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-task-1",
            identifier="TEAM-3",
            title="Implement login",
        )

        sync_engine.push()

        call_kwargs = mock_linear_client.create_issue.call_args.kwargs
        # Task should have feature as parent and milestone from epic
        assert call_kwargs["parent_id"] == "linear-feature-abc"
        assert call_kwargs["milestone_id"] == "milestone-auth"

    def test_task_without_feature_has_no_parent(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test that tasks without feature dependencies have no parent."""
        beads_issue: BeadsIssue = {
            "id": "beads-task-1",
            "title": "Standalone Task",
            "status": "open",
            "issue_type": "task",
        }
        write_beads_issues(beads_store, [beads_issue])

        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-task-1",
            identifier="TEAM-1",
            title="Standalone Task",
        )

        sync_engine.push()

        call_kwargs = mock_linear_client.create_issue.call_args.kwargs
        assert call_kwargs.get("parent_id") is None

    def test_bug_becomes_sub_issue_like_task(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test that bugs are also created as sub-issues under features."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-feature-1",
                "title": "Login Feature",
                "status": "open",
                "issue_type": "feature",
                "external_ref": "linear:linear-feature-abc",
            },
            {
                "id": "beads-bug-1",
                "title": "Fix login validation",
                "status": "open",
                "issue_type": "bug",
                "dependencies": [{"depends_on_id": "beads-feature-1"}],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-bug-1",
            identifier="TEAM-2",
            title="Fix login validation",
        )

        sync_engine.push()

        call_kwargs = mock_linear_client.create_issue.call_args.kwargs
        assert call_kwargs["parent_id"] == "linear-feature-abc"


# ============================================================================
# Tests for Processing Order
# ============================================================================


class TestProcessingOrder:
    """Test that issues are processed in correct order: epics → features → tasks."""

    def test_epics_processed_before_features(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test that epics are processed before features."""
        call_order: list[str] = []

        def track_milestone_get_or_create(**kwargs: Any) -> str:
            call_order.append(f"milestone:{kwargs['name']}")
            return f"milestone-{len(call_order)}"

        def track_issue_create(**kwargs: Any) -> LinearIssue:
            call_order.append(f"issue:{kwargs['title']}")
            return make_linear_response(
                linear_id=f"linear-{len(call_order)}",
                identifier=f"TEAM-{len(call_order)}",
                title=kwargs["title"],
            )

        mock_linear_client.get_or_create_milestone.side_effect = track_milestone_get_or_create
        mock_linear_client.create_issue.side_effect = track_issue_create

        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-feature-1",
                "title": "Feature A",
                "status": "open",
                "issue_type": "feature",
            },
            {
                "id": "beads-epic-1",
                "title": "Epic A",
                "status": "open",
                "issue_type": "epic",
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        sync_engine.push()

        # Epic (milestone) should be created before feature
        assert call_order[0] == "milestone:Epic A"
        assert call_order[1] == "issue:Feature A"

    def test_features_processed_before_tasks(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test that features are processed before tasks."""
        call_order: list[str] = []

        def track_issue_create(**kwargs: Any) -> LinearIssue:
            call_order.append(kwargs["title"])
            return make_linear_response(
                linear_id=f"linear-{len(call_order)}",
                identifier=f"TEAM-{len(call_order)}",
                title=kwargs["title"],
            )

        mock_linear_client.create_issue.side_effect = track_issue_create

        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-task-1",
                "title": "Task A",
                "status": "open",
                "issue_type": "task",
            },
            {
                "id": "beads-feature-1",
                "title": "Feature A",
                "status": "open",
                "issue_type": "feature",
            },
            {
                "id": "beads-task-2",
                "title": "Task B",
                "status": "open",
                "issue_type": "task",
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        sync_engine.push()

        # Feature should be first in the list
        assert call_order[0] == "Feature A"
        # Tasks can be in any order after
        assert set(call_order[1:]) == {"Task A", "Task B"}

    def test_full_hierarchy_processing_order(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test complete hierarchy processing: epics → features → tasks."""
        call_order: list[tuple[str, str]] = []

        def track_milestone_get_or_create(**kwargs: Any) -> str:
            call_order.append(("milestone", kwargs["name"]))
            return "milestone-1"

        def track_issue_create(**kwargs: Any) -> LinearIssue:
            call_order.append(("issue", kwargs["title"]))
            return make_linear_response(
                linear_id=f"linear-{len(call_order)}",
                identifier=f"TEAM-{len(call_order)}",
                title=kwargs["title"],
            )

        mock_linear_client.get_or_create_milestone.side_effect = track_milestone_get_or_create
        mock_linear_client.create_issue.side_effect = track_issue_create

        # Write in random order
        beads_issues: list[BeadsIssue] = [
            {"id": "task-1", "title": "Task 1", "status": "open", "issue_type": "task"},
            {"id": "feature-1", "title": "Feature 1", "status": "open", "issue_type": "feature"},
            {"id": "epic-1", "title": "Epic 1", "status": "open", "issue_type": "epic"},
            {"id": "task-2", "title": "Task 2", "status": "open", "issue_type": "task"},
            {"id": "feature-2", "title": "Feature 2", "status": "open", "issue_type": "feature"},
        ]
        write_beads_issues(beads_store, beads_issues)

        sync_engine.push()

        # Verify order: milestone (epic) first, then features, then tasks
        assert call_order[0] == ("milestone", "Epic 1")

        # Features should come before tasks
        feature_indices = [i for i, (t, _) in enumerate(call_order) if t == "issue" and "Feature" in call_order[i][1]]
        task_indices = [i for i, (t, _) in enumerate(call_order) if t == "issue" and "Task" in call_order[i][1]]

        assert all(f < t for f in feature_indices for t in task_indices), \
            "All features should be processed before all tasks"


# ============================================================================
# Tests for _find_parent_milestone_id
# ============================================================================


class TestFindParentMilestoneId:
    """Test finding milestone ID from epic dependency chain."""

    def test_finds_milestone_from_direct_epic_dependency(
        self, sync_engine: SyncEngine, beads_store: BeadsStore
    ) -> None:
        """Test finding milestone from direct epic dependency."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "epic-1",
                "title": "Epic",
                "issue_type": "epic",
                "external_ref": "linear:milestone:milestone-123",
            },
            {
                "id": "feature-1",
                "title": "Feature",
                "issue_type": "feature",
                "dependencies": [{"depends_on_id": "epic-1"}],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        beads_id_to_issue = {i["id"]: i for i in beads_issues}
        feature = beads_id_to_issue["feature-1"]

        milestone_id = sync_engine._find_parent_milestone_id(feature, beads_id_to_issue)
        assert milestone_id == "milestone-123"

    def test_returns_none_when_no_epic_dependency(
        self, sync_engine: SyncEngine
    ) -> None:
        """Test returns None when issue has no epic in dependencies."""
        beads_issue: BeadsIssue = {
            "id": "feature-1",
            "title": "Standalone Feature",
            "issue_type": "feature",
        }

        milestone_id = sync_engine._find_parent_milestone_id(beads_issue, {})
        assert milestone_id is None

    def test_uses_cached_milestone_id(
        self, sync_engine: SyncEngine
    ) -> None:
        """Test that cached milestone IDs are used."""
        # Pre-populate cache
        sync_engine._milestone_cache["epic-1"] = "cached-milestone"

        beads_issues: list[BeadsIssue] = [
            {
                "id": "epic-1",
                "title": "Epic",
                "issue_type": "epic",
                "external_ref": "linear:milestone:different-milestone",  # Not used
            },
            {
                "id": "feature-1",
                "title": "Feature",
                "issue_type": "feature",
                "dependencies": [{"depends_on_id": "epic-1"}],
            },
        ]
        beads_id_to_issue = {i["id"]: i for i in beads_issues}
        feature = beads_id_to_issue["feature-1"]

        milestone_id = sync_engine._find_parent_milestone_id(feature, beads_id_to_issue)
        assert milestone_id == "cached-milestone"


# ============================================================================
# Tests for _find_parent_issue
# ============================================================================


class TestFindParentIssue:
    """Test finding parent Linear ID for sub-issues."""

    def test_finds_feature_parent_for_task(
        self, sync_engine: SyncEngine
    ) -> None:
        """Test finding feature parent for task."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "feature-1",
                "title": "Feature",
                "issue_type": "feature",
                "external_ref": "linear:linear-feature-abc",
            },
            {
                "id": "task-1",
                "title": "Task",
                "issue_type": "task",
                "dependencies": [{"depends_on_id": "feature-1"}],
            },
        ]
        beads_id_to_issue = {i["id"]: i for i in beads_issues}
        task = beads_id_to_issue["task-1"]

        parent_id = sync_engine._find_parent_issue(task, beads_id_to_issue)
        assert parent_id == "linear-feature-abc"

    def test_finds_task_parent_for_task(
        self, sync_engine: SyncEngine
    ) -> None:
        """Test finding task parent for another task (task-to-task hierarchy)."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "task-parent",
                "title": "Parent Task",
                "issue_type": "task",
                "external_ref": "linear:linear-task-parent",
            },
            {
                "id": "task-child",
                "title": "Child Task",
                "issue_type": "task",
                "dependencies": [{"depends_on_id": "task-parent"}],
            },
        ]
        beads_id_to_issue = {i["id"]: i for i in beads_issues}
        child = beads_id_to_issue["task-child"]

        parent_id = sync_engine._find_parent_issue(child, beads_id_to_issue)
        assert parent_id == "linear-task-parent"

    def test_finds_feature_parent_for_feature(
        self, sync_engine: SyncEngine
    ) -> None:
        """Test that features can have feature parents (feature-to-feature hierarchy)."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "feature-parent",
                "title": "Parent Feature",
                "issue_type": "feature",
                "external_ref": "linear:linear-feature-parent",
            },
            {
                "id": "feature-child",
                "title": "Child Feature",
                "issue_type": "feature",
                "dependencies": [{"depends_on_id": "feature-parent"}],
            },
        ]
        beads_id_to_issue = {i["id"]: i for i in beads_issues}
        child = beads_id_to_issue["feature-child"]

        parent_id = sync_engine._find_parent_issue(child, beads_id_to_issue)
        assert parent_id == "linear-feature-parent"

    def test_returns_none_for_epic(
        self, sync_engine: SyncEngine
    ) -> None:
        """Test that epics don't have parents (they become milestones)."""
        beads_issue: BeadsIssue = {
            "id": "epic-1",
            "title": "Epic",
            "issue_type": "epic",
        }

        parent_id = sync_engine._find_parent_issue(beads_issue, {})
        assert parent_id is None

    def test_returns_none_when_parent_has_no_external_ref(
        self, sync_engine: SyncEngine
    ) -> None:
        """Test returns None when parent has no Linear mapping yet."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "task-parent",
                "title": "Parent Task",
                "issue_type": "task",
                # No external_ref
            },
            {
                "id": "task-child",
                "title": "Child Task",
                "issue_type": "task",
                "dependencies": [{"depends_on_id": "task-parent"}],
            },
        ]
        beads_id_to_issue = {i["id"]: i for i in beads_issues}
        child = beads_id_to_issue["task-child"]

        parent_id = sync_engine._find_parent_issue(child, beads_id_to_issue)
        assert parent_id is None

    def test_skips_epic_as_parent(
        self, sync_engine: SyncEngine
    ) -> None:
        """Test that epic dependencies don't create parent relationships."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "epic-1",
                "title": "Epic",
                "issue_type": "epic",
                "external_ref": "linear:milestone:milestone-123",
            },
            {
                "id": "task-1",
                "title": "Task",
                "issue_type": "task",
                "dependencies": [{"depends_on_id": "epic-1"}],
            },
        ]
        beads_id_to_issue = {i["id"]: i for i in beads_issues}
        task = beads_id_to_issue["task-1"]

        # Epic should not be returned as parent (epics are milestones)
        parent_id = sync_engine._find_parent_issue(task, beads_id_to_issue)
        assert parent_id is None


# ============================================================================
# Tests for Dry Run Mode with Hierarchy
# ============================================================================


class TestDryRunHierarchy:
    """Test dry-run mode with hierarchy sync."""

    def test_dry_run_does_not_create_milestone(
        self, beads_store: BeadsStore, mock_linear_client: MagicMock, sync_state: SyncState
    ) -> None:
        """Test that dry-run doesn't create milestones."""
        sync_engine = SyncEngine(
            beads_store=beads_store,
            linear_client=mock_linear_client,
            sync_state=sync_state,
            dry_run=True,
        )

        beads_issue: BeadsIssue = {
            "id": "epic-1",
            "title": "Test Epic",
            "status": "open",
            "issue_type": "epic",
        }
        write_beads_issues(beads_store, [beads_issue])

        result = sync_engine.push()

        assert len(result.created) == 1
        mock_linear_client.create_milestone.assert_not_called()

        # Beads issue should NOT have external_ref
        unchanged = beads_store.get_issue_by_id("epic-1")
        assert unchanged is not None
        assert unchanged.get("external_ref") is None


# ============================================================================
# Tests for LinearClient Milestone Methods
# ============================================================================


class TestLinearClientMilestones:
    """Test LinearClient milestone methods."""

    def test_create_milestone_builds_correct_input(self) -> None:
        """Test create_milestone builds correct GraphQL input."""
        with patch.object(LinearClient, "_graphql") as mock_graphql:
            mock_graphql.return_value = {
                "projectMilestoneCreate": {
                    "projectMilestone": {
                        "id": "milestone-123",
                        "name": "Test Milestone",
                        "description": "Test description",
                        "targetDate": None,
                        "sortOrder": 0.0,
                    }
                }
            }

            client = LinearClient(
                api_key="test-key",
                team_id="team-123",
                project_id="project-456",
                use_config=False,
            )

            result = client.create_milestone(
                name="Test Milestone",
                description="Test description",
            )

            assert result["id"] == "milestone-123"
            assert result["name"] == "Test Milestone"

            # Verify GraphQL call - projectId is inside the input object
            call_args = mock_graphql.call_args
            variables = call_args[0][1]
            assert variables["input"]["projectId"] == "project-456"
            assert variables["input"]["name"] == "Test Milestone"
            assert variables["input"]["description"] == "Test description"
            # Note: teamIds is not a valid field for milestone creation

    def test_update_milestone_builds_correct_input(self) -> None:
        """Test update_milestone builds correct GraphQL input."""
        with patch.object(LinearClient, "_graphql") as mock_graphql:
            mock_graphql.return_value = {
                "projectMilestoneUpdate": {
                    "projectMilestone": {
                        "id": "milestone-123",
                        "name": "Updated Name",
                        "description": "Updated description",
                        "targetDate": None,
                        "sortOrder": 0.0,
                    }
                }
            }

            client = LinearClient(
                api_key="test-key",
                team_id="team-123",
                use_config=False,
            )

            result = client.update_milestone(
                milestone_id="milestone-123",
                name="Updated Name",
                description="Updated description",
            )

            assert result["name"] == "Updated Name"

            call_args = mock_graphql.call_args
            variables = call_args[0][1]
            assert variables["id"] == "milestone-123"
            assert variables["input"]["name"] == "Updated Name"
            assert variables["input"]["description"] == "Updated description"

    def test_create_issue_with_milestone_id(self) -> None:
        """Test create_issue includes milestone_id in input."""
        with patch.object(LinearClient, "_graphql") as mock_graphql:
            mock_graphql.return_value = {
                "issueCreate": {
                    "issue": {
                        "id": "issue-123",
                        "identifier": "TEAM-1",
                        "url": "https://linear.app/team/issue/TEAM-1",
                        "title": "Test Issue",
                        "description": None,
                        "updatedAt": datetime.now(UTC).isoformat(),
                        "state": {"id": "state-1", "name": "Backlog"},
                    }
                }
            }

            client = LinearClient(
                api_key="test-key",
                team_id="team-123",
                use_config=False,
            )

            client.create_issue(
                title="Test Issue",
                description="Description",
                milestone_id="milestone-456",
            )

            call_args = mock_graphql.call_args
            variables = call_args[0][1]
            assert variables["input"]["projectMilestoneId"] == "milestone-456"

    def test_create_issue_with_parent_id(self) -> None:
        """Test create_issue includes parent_id for sub-issues."""
        with patch.object(LinearClient, "_graphql") as mock_graphql:
            mock_graphql.return_value = {
                "issueCreate": {
                    "issue": {
                        "id": "issue-123",
                        "identifier": "TEAM-1",
                        "url": "https://linear.app/team/issue/TEAM-1",
                        "title": "Sub Issue",
                        "description": None,
                        "updatedAt": datetime.now(UTC).isoformat(),
                        "state": {"id": "state-1", "name": "Backlog"},
                    }
                }
            }

            client = LinearClient(
                api_key="test-key",
                team_id="team-123",
                use_config=False,
            )

            client.create_issue(
                title="Sub Issue",
                parent_id="parent-789",
            )

            call_args = mock_graphql.call_args
            variables = call_args[0][1]
            assert variables["input"]["parentId"] == "parent-789"

    def test_update_issue_with_milestone_id(self) -> None:
        """Test update_issue includes milestone_id in input."""
        with patch.object(LinearClient, "_graphql") as mock_graphql:
            mock_graphql.return_value = {
                "issueUpdate": {
                    "issue": {
                        "id": "issue-123",
                        "identifier": "TEAM-1",
                        "url": "https://linear.app/team/issue/TEAM-1",
                        "title": "Updated Issue",
                        "description": None,
                        "updatedAt": datetime.now(UTC).isoformat(),
                        "state": {"id": "state-1", "name": "Backlog"},
                    }
                }
            }

            client = LinearClient(
                api_key="test-key",
                team_id="team-123",
                use_config=False,
            )

            client.update_issue(
                issue_id="issue-123",
                title="Updated Issue",
                milestone_id="milestone-456",
            )

            call_args = mock_graphql.call_args
            variables = call_args[0][1]
            assert variables["input"]["projectMilestoneId"] == "milestone-456"

    def test_get_milestones_returns_empty_without_project(self) -> None:
        """Test get_milestones returns empty list without project_id."""
        client = LinearClient(
            api_key="test-key",
            team_id="team-123",
            project_id=None,  # No project
            use_config=False,
        )

        result = client.get_milestones()
        assert result == []

    def test_get_or_create_milestone_finds_existing(self) -> None:
        """Test get_or_create_milestone returns existing milestone ID."""
        with patch.object(LinearClient, "get_milestones") as mock_get:
            mock_get.return_value = [
                {"id": "milestone-existing", "name": "Test Milestone", "description": None,
                 "targetDate": None, "sortOrder": 0.0}
            ]

            client = LinearClient(
                api_key="test-key",
                team_id="team-123",
                project_id="project-456",
                use_config=False,
            )

            result = client.get_or_create_milestone("Test Milestone")
            assert result == "milestone-existing"

    def test_get_or_create_milestone_creates_new(self) -> None:
        """Test get_or_create_milestone creates new when not found."""
        with patch.object(LinearClient, "get_milestones") as mock_get, \
             patch.object(LinearClient, "create_milestone") as mock_create:
            mock_get.return_value = []
            mock_create.return_value = {
                "id": "milestone-new",
                "name": "New Milestone",
                "description": None,
                "targetDate": None,
                "sortOrder": 0.0,
            }

            client = LinearClient(
                api_key="test-key",
                team_id="team-123",
                project_id="project-456",
                use_config=False,
            )

            result = client.get_or_create_milestone("New Milestone", "Description")
            assert result == "milestone-new"
            mock_create.assert_called_once_with("New Milestone", "Description")


# ============================================================================
# Tests for Re-creation of Deleted Issues
# ============================================================================


class TestRecreateDeletedIssues:
    """Test re-creation of Linear issues that have been deleted."""

    def test_recreate_preserves_parent_id(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test that re-created issues preserve parent_id hierarchy."""
        from beads_linear_sync.linear_client import LinearAPIError

        # Task depends on feature (feature is parent)
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-feature-1",
                "title": "Feature A",
                "status": "open",
                "issue_type": "feature",
                "external_ref": "linear:linear-feature-abc",
            },
            {
                "id": "beads-task-1",
                "title": "Task A",
                "status": "open",
                "issue_type": "task",
                "external_ref": "linear:linear-task-deleted",  # This issue was deleted
                "dependencies": [{"depends_on_id": "beads-feature-1"}],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        # Only fail for the deleted task, not the feature
        def update_side_effect(**kwargs: Any) -> None:
            if kwargs.get("issue_id") == "linear-task-deleted":
                raise LinearAPIError("Entity not found")

        mock_linear_client.update_issue.side_effect = update_side_effect

        # Should re-create with parent_id
        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-task-recreated",
            identifier="TEAM-99",
            title="Task A",
        )

        sync_engine.push()

        # Verify create_issue was called with parent_id
        call_kwargs = mock_linear_client.create_issue.call_args.kwargs
        assert call_kwargs["parent_id"] == "linear-feature-abc"

    def test_recreate_preserves_milestone_id(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test that re-created issues preserve milestone_id hierarchy."""
        from beads_linear_sync.linear_client import LinearAPIError

        # Feature depends on epic (epic provides milestone)
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-epic-1",
                "title": "Epic A",
                "status": "open",
                "issue_type": "epic",
                "external_ref": "linear:milestone:milestone-xyz",
            },
            {
                "id": "beads-feature-1",
                "title": "Feature A",
                "status": "open",
                "issue_type": "feature",
                "external_ref": "linear:linear-feature-deleted",  # This was deleted
                "dependencies": [{"depends_on_id": "beads-epic-1"}],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        # Simulate "not found" when updating deleted feature
        mock_linear_client.update_issue.side_effect = LinearAPIError("Entity not found")

        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-feature-recreated",
            identifier="TEAM-88",
            title="Feature A",
        )

        sync_engine.push()

        # Verify create_issue was called with milestone_id
        call_kwargs = mock_linear_client.create_issue.call_args.kwargs
        assert call_kwargs["milestone_id"] == "milestone-xyz"

    def test_recreate_preserves_both_parent_and_milestone(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_linear_client: MagicMock,
    ) -> None:
        """Test re-creation preserves both parent_id and milestone_id for tasks."""
        from beads_linear_sync.linear_client import LinearAPIError

        # Full hierarchy: epic -> feature -> task
        # Note: task depends on both feature (for parent) and epic (for milestone)
        # because _find_parent_milestone_id only looks at direct dependencies
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-epic-1",
                "title": "Epic A",
                "status": "open",
                "issue_type": "epic",
                "external_ref": "linear:milestone:milestone-xyz",
            },
            {
                "id": "beads-feature-1",
                "title": "Feature A",
                "status": "open",
                "issue_type": "feature",
                "external_ref": "linear:linear-feature-abc",
                "dependencies": [{"depends_on_id": "beads-epic-1"}],
            },
            {
                "id": "beads-task-1",
                "title": "Task A",
                "status": "open",
                "issue_type": "task",
                "external_ref": "linear:linear-task-deleted",  # Deleted
                # Task depends on both feature (parent) and epic (milestone)
                "dependencies": [
                    {"depends_on_id": "beads-feature-1"},
                    {"depends_on_id": "beads-epic-1"},
                ],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        # Only task update fails
        def update_side_effect(**kwargs: Any) -> None:
            if kwargs.get("issue_id") == "linear-task-deleted":
                raise LinearAPIError("Entity not found")

        mock_linear_client.update_issue.side_effect = update_side_effect

        mock_linear_client.create_issue.return_value = make_linear_response(
            linear_id="linear-task-recreated",
            identifier="TEAM-77",
            title="Task A",
        )

        sync_engine.push()

        # Verify create_issue was called with both parent_id and milestone_id
        call_kwargs = mock_linear_client.create_issue.call_args.kwargs
        assert call_kwargs["parent_id"] == "linear-feature-abc"
        assert call_kwargs["milestone_id"] == "milestone-xyz"
