"""Unit tests for hierarchy sync functionality.

Tests:
- Parent-child link extraction from external_ref
- Epic to work item sync (ADO uses work items, not milestones)
- Feature to parent issue linking
- Task to child work item creation
- Processing order (epics → features → tasks)
- AzureDevOpsClient parent-child link methods
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from beads_azdo_sync.beads_store import BeadsIssue, BeadsStore
from beads_azdo_sync.azure_devops_client import AzureDevOpsClient, AzureDevOpsWorkItem
from beads_azdo_sync.sync_engine import SyncEngine
from beads_azdo_sync.sync_state import SyncState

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
def mock_azdo_client() -> MagicMock:
    """Create a mock AzureDevOpsClient with hierarchy support."""
    client = MagicMock(spec=AzureDevOpsClient)

    # Default workflow states (Agile process)
    client.get_workflow_states.return_value = {
        "New": "Proposed",
        "Active": "InProgress",
        "Resolved": "Resolved",
        "Closed": "Completed",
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
    work_item_type: str = "Task",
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
            "System.ChangedDate": datetime.now(UTC).isoformat(),
            "Microsoft.VSTS.Common.Priority": 2,
        },
    }


# ============================================================================
# Tests for _extract_ado_id
# ============================================================================


class TestExtractAdoId:
    """Test Azure DevOps work item ID extraction from external_ref."""

    def test_extract_ado_id_valid(self, sync_engine: SyncEngine) -> None:
        """Test extracting valid ADO work item ID."""
        external_ref = "azdo:123"
        result = sync_engine._extract_ado_id(external_ref)
        assert result == 123

    def test_extract_ado_id_none(self, sync_engine: SyncEngine) -> None:
        """Test extracting from None returns None."""
        assert sync_engine._extract_ado_id(None) is None

    def test_extract_ado_id_empty(self, sync_engine: SyncEngine) -> None:
        """Test extracting from empty string returns None."""
        assert sync_engine._extract_ado_id("") is None

    def test_extract_ado_id_different_prefix(self, sync_engine: SyncEngine) -> None:
        """Test that different prefixes don't match."""
        assert sync_engine._extract_ado_id("linear:123") is None
        assert sync_engine._extract_ado_id("jira:123") is None

    def test_extract_ado_id_invalid_number(self, sync_engine: SyncEngine) -> None:
        """Test that non-numeric IDs return None."""
        assert sync_engine._extract_ado_id("azdo:abc") is None
        assert sync_engine._extract_ado_id("azdo:") is None


# ============================================================================
# Tests for Epic Sync
# ============================================================================


class TestEpicSync:
    """Test syncing Beads epics to Azure DevOps Epic work items."""

    def test_push_creates_epic_work_item(
        self, sync_engine: SyncEngine, beads_store: BeadsStore, mock_azdo_client: MagicMock
    ) -> None:
        """Test that push creates an Epic work item for a Beads epic."""
        beads_issue: BeadsIssue = {
            "id": "beads-epic-1",
            "title": "Epic: User Authentication",
            "description": "Implement user auth system",
            "status": "open",
            "priority": 1,
            "issue_type": "epic",
        }
        write_beads_issues(beads_store, [beads_issue])

        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=101,
            title="Epic: User Authentication",
            work_item_type="Epic",
        )

        result = sync_engine.push()

        assert len(result.created) == 1
        assert result.created[0] == "beads-epic-1"

        # Verify Epic work item was created
        mock_azdo_client.create_work_item.assert_called_once()
        call_kwargs = mock_azdo_client.create_work_item.call_args.kwargs
        assert call_kwargs["title"] == "Epic: User Authentication"
        assert call_kwargs["work_item_type"] == "Epic"
        assert "beads-epic-1" in call_kwargs["description"]

    def test_push_updates_epic_work_item(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
        sync_state: SyncState,
    ) -> None:
        """Test that push updates an Epic work item when content changed."""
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
            "external_ref": "azdo:101",
            "updated_at": datetime.now(UTC).isoformat(),
        }
        write_beads_issues(beads_store, [beads_issue])

        mock_azdo_client.update_work_item.return_value = make_ado_response(
            work_item_id=101,
            title="Updated Epic Title",
            work_item_type="Epic",
        )

        result = sync_engine.push()

        assert len(result.updated) == 1
        assert result.updated[0] == "beads-epic-1"

        mock_azdo_client.update_work_item.assert_called_once()
        call_kwargs = mock_azdo_client.update_work_item.call_args.kwargs
        assert call_kwargs["work_item_id"] == 101
        assert call_kwargs["title"] == "Updated Epic Title"

    def test_epic_updates_beads_with_ado_ref(
        self, sync_engine: SyncEngine, beads_store: BeadsStore, mock_azdo_client: MagicMock
    ) -> None:
        """Test that Beads epic is updated with ADO external_ref after creation."""
        beads_issue: BeadsIssue = {
            "id": "beads-epic-1",
            "title": "New Epic",
            "status": "open",
            "priority": 2,
            "issue_type": "epic",
        }
        write_beads_issues(beads_store, [beads_issue])

        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=201,
            title="New Epic",
            work_item_type="Epic",
        )

        sync_engine.push()

        # Verify Beads issue was updated with ADO ref
        updated_issue = beads_store.get_issue_by_id("beads-epic-1")
        assert updated_issue is not None
        assert updated_issue.get("external_ref") == "azdo:201"


# ============================================================================
# Tests for Feature with Parent Association
# ============================================================================


class TestFeatureParentAssociation:
    """Test that features are associated with parents from epic dependencies."""

    def test_feature_inherits_parent_from_epic(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test that features are linked to the Epic as their parent."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-epic-1",
                "title": "Auth Epic",
                "status": "open",
                "issue_type": "epic",
                "external_ref": "azdo:100",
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

        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=101,
            title="Login Feature",
            work_item_type="User Story",
        )

        sync_engine.push()

        # Verify feature was created with parent association
        mock_azdo_client.create_work_item.assert_called_once()
        call_kwargs = mock_azdo_client.create_work_item.call_args.kwargs
        assert call_kwargs["parent_id"] == 100  # Epic's ADO ID

    def test_feature_without_epic_has_no_parent(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test that features without epic dependencies have no parent."""
        beads_issue: BeadsIssue = {
            "id": "beads-feature-1",
            "title": "Standalone Feature",
            "status": "open",
            "issue_type": "feature",
        }
        write_beads_issues(beads_store, [beads_issue])

        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=101,
            title="Standalone Feature",
            work_item_type="User Story",
        )

        sync_engine.push()

        call_kwargs = mock_azdo_client.create_work_item.call_args.kwargs
        assert call_kwargs.get("parent_id") is None


# ============================================================================
# Tests for Task to Child Work Item Sync
# ============================================================================


class TestTaskToChildSync:
    """Test syncing Beads tasks as child work items under features."""

    def test_task_becomes_child_of_feature(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test that tasks are created as children under their feature parent."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-feature-1",
                "title": "Login Feature",
                "status": "open",
                "issue_type": "feature",
                "external_ref": "azdo:100",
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

        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=101,
            title="Implement login form",
            work_item_type="Task",
        )

        sync_engine.push()

        # Verify task was created with parent_id
        mock_azdo_client.create_work_item.assert_called_once()
        call_kwargs = mock_azdo_client.create_work_item.call_args.kwargs
        assert call_kwargs["parent_id"] == 100

    def test_task_inherits_parent_from_feature(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test that tasks get feature as parent through dependencies."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-epic-1",
                "title": "Auth Epic",
                "status": "open",
                "issue_type": "epic",
                "external_ref": "azdo:10",
            },
            {
                "id": "beads-feature-1",
                "title": "Login Feature",
                "status": "open",
                "issue_type": "feature",
                "external_ref": "azdo:100",
                "dependencies": [{"depends_on_id": "beads-epic-1"}],
            },
            {
                "id": "beads-task-1",
                "title": "Implement login",
                "status": "open",
                "issue_type": "task",
                # Task depends on feature (for parent)
                "dependencies": [
                    {"depends_on_id": "beads-feature-1"},
                ],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=101,
            title="Implement login",
        )

        sync_engine.push()

        call_kwargs = mock_azdo_client.create_work_item.call_args.kwargs
        # Task should have feature as parent
        assert call_kwargs["parent_id"] == 100

    def test_task_without_feature_has_no_parent(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test that tasks without feature dependencies have no parent."""
        beads_issue: BeadsIssue = {
            "id": "beads-task-1",
            "title": "Standalone Task",
            "status": "open",
            "issue_type": "task",
        }
        write_beads_issues(beads_store, [beads_issue])

        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=101,
            title="Standalone Task",
        )

        sync_engine.push()

        call_kwargs = mock_azdo_client.create_work_item.call_args.kwargs
        assert call_kwargs.get("parent_id") is None

    def test_bug_becomes_child_like_task(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test that bugs are also created as children under features."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-feature-1",
                "title": "Login Feature",
                "status": "open",
                "issue_type": "feature",
                "external_ref": "azdo:100",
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

        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=101,
            title="Fix login validation",
            work_item_type="Bug",
        )

        sync_engine.push()

        call_kwargs = mock_azdo_client.create_work_item.call_args.kwargs
        assert call_kwargs["parent_id"] == 100


# ============================================================================
# Tests for Processing Order
# ============================================================================


class TestProcessingOrder:
    """Test that issues are processed in correct order: epics → features → tasks."""

    def test_epics_processed_before_features(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test that epics are processed before features."""
        call_order: list[str] = []
        work_item_counter = {"count": 0}

        def track_create(**kwargs: Any) -> AzureDevOpsWorkItem:
            work_item_counter["count"] += 1
            call_order.append(f"{kwargs['work_item_type']}:{kwargs['title']}")
            return make_ado_response(
                work_item_id=work_item_counter["count"],
                title=kwargs["title"],
                work_item_type=kwargs["work_item_type"],
            )

        mock_azdo_client.create_work_item.side_effect = track_create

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

        # Epic should be created before feature
        assert call_order[0] == "Epic:Epic A"
        assert call_order[1] == "User Story:Feature A"

    def test_features_processed_before_tasks(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test that features are processed before tasks."""
        call_order: list[str] = []
        work_item_counter = {"count": 0}

        def track_create(**kwargs: Any) -> AzureDevOpsWorkItem:
            work_item_counter["count"] += 1
            call_order.append(kwargs["title"])
            return make_ado_response(
                work_item_id=work_item_counter["count"],
                title=kwargs["title"],
            )

        mock_azdo_client.create_work_item.side_effect = track_create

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
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test complete hierarchy processing: epics → features → tasks."""
        call_order: list[tuple[str, str]] = []
        work_item_counter = {"count": 0}

        def track_create(**kwargs: Any) -> AzureDevOpsWorkItem:
            work_item_counter["count"] += 1
            call_order.append((kwargs["work_item_type"], kwargs["title"]))
            return make_ado_response(
                work_item_id=work_item_counter["count"],
                title=kwargs["title"],
                work_item_type=kwargs["work_item_type"],
            )

        mock_azdo_client.create_work_item.side_effect = track_create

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

        # Verify order: epic first, then features, then tasks
        assert call_order[0] == ("Epic", "Epic 1")

        # Features should come before tasks
        feature_indices = [i for i, (t, n) in enumerate(call_order) if t == "User Story"]
        task_indices = [i for i, (t, n) in enumerate(call_order) if t == "Task"]

        assert all(f < t for f in feature_indices for t in task_indices), \
            "All features should be processed before all tasks"


# ============================================================================
# Tests for _find_parent_work_item_id
# ============================================================================


class TestFindParentWorkItemId:
    """Test finding parent work item ID from dependency chain."""

    def test_finds_parent_from_direct_dependency(
        self, sync_engine: SyncEngine, beads_store: BeadsStore
    ) -> None:
        """Test finding parent from direct dependency."""
        beads_issues: list[BeadsIssue] = [
            {
                "id": "feature-1",
                "title": "Feature",
                "issue_type": "feature",
                "external_ref": "azdo:123",
            },
            {
                "id": "task-1",
                "title": "Task",
                "issue_type": "task",
                "dependencies": [{"depends_on_id": "feature-1"}],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        beads_id_to_issue = {i["id"]: i for i in beads_issues}
        task = beads_id_to_issue["task-1"]

        parent_id = sync_engine._find_parent_work_item_id(task, beads_id_to_issue)
        assert parent_id == 123

    def test_returns_none_when_no_dependency(
        self, sync_engine: SyncEngine
    ) -> None:
        """Test returns None when issue has no dependencies."""
        beads_issue: BeadsIssue = {
            "id": "task-1",
            "title": "Standalone Task",
            "issue_type": "task",
        }

        parent_id = sync_engine._find_parent_work_item_id(beads_issue, {})
        assert parent_id is None

    def test_uses_cached_parent_id(
        self, sync_engine: SyncEngine
    ) -> None:
        """Test that cached parent IDs are used."""
        # Pre-populate cache
        sync_engine._parent_cache["feature-1"] = 999

        beads_issues: list[BeadsIssue] = [
            {
                "id": "feature-1",
                "title": "Feature",
                "issue_type": "feature",
                "external_ref": "azdo:100",  # Not used due to cache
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

        parent_id = sync_engine._find_parent_work_item_id(task, beads_id_to_issue)
        assert parent_id == 999


# ============================================================================
# Tests for Dry Run Mode with Hierarchy
# ============================================================================


class TestDryRunHierarchy:
    """Test dry-run mode with hierarchy sync."""

    def test_dry_run_does_not_create_work_items(
        self, beads_store: BeadsStore, mock_azdo_client: MagicMock, sync_state: SyncState
    ) -> None:
        """Test that dry-run doesn't create work items."""
        sync_engine = SyncEngine(
            beads_store=beads_store,
            azdo_client=mock_azdo_client,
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
        mock_azdo_client.create_work_item.assert_not_called()

        # Beads issue should NOT have external_ref
        unchanged = beads_store.get_issue_by_id("epic-1")
        assert unchanged is not None
        assert unchanged.get("external_ref") is None


# ============================================================================
# Tests for AzureDevOpsClient Parent-Child Methods
# ============================================================================


class TestAzureDevOpsClientParentChild:
    """Test AzureDevOpsClient parent-child link methods."""

    def test_create_work_item_with_parent_id(self) -> None:
        """Test create_work_item includes parent_id in operations."""
        with patch.object(AzureDevOpsClient, "_request") as mock_request:
            mock_request.return_value = {
                "id": 123,
                "rev": 1,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/123",
                "fields": {
                    "System.Id": 123,
                    "System.Title": "Child Work Item",
                },
            }

            client = AzureDevOpsClient(
                organization="test-org",
                project="test-project",
                pat="test-pat",
                use_config=False,
            )

            client.create_work_item(
                work_item_type="Task",
                title="Child Work Item",
                parent_id=100,
            )

            # Verify the request was made
            mock_request.assert_called_once()
            call_args = mock_request.call_args

            # Check that operations include parent link
            operations = call_args.kwargs["json"]
            parent_op = next(
                (op for op in operations if op.get("path") == "/relations/-"),
                None
            )
            assert parent_op is not None
            assert parent_op["value"]["rel"] == "System.LinkTypes.Hierarchy-Reverse"
            assert "/wit/workitems/100" in parent_op["value"]["url"]

    def test_update_work_item_with_parent_id(self) -> None:
        """Test update_work_item includes parent_id in operations."""
        with patch.object(AzureDevOpsClient, "_request") as mock_request:
            mock_request.return_value = {
                "id": 123,
                "rev": 2,
                "url": "https://dev.azure.com/org/project/_apis/wit/workitems/123",
                "fields": {
                    "System.Id": 123,
                    "System.Title": "Updated Work Item",
                },
            }

            client = AzureDevOpsClient(
                organization="test-org",
                project="test-project",
                pat="test-pat",
                use_config=False,
            )

            client.update_work_item(
                work_item_id=123,
                title="Updated Work Item",
                parent_id=100,
            )

            mock_request.assert_called_once()
            call_args = mock_request.call_args

            # Check that operations include parent link
            operations = call_args.kwargs["json"]
            parent_op = next(
                (op for op in operations if op.get("path") == "/relations/-"),
                None
            )
            assert parent_op is not None
            assert parent_op["value"]["rel"] == "System.LinkTypes.Hierarchy-Reverse"

    def test_set_parent_method(self) -> None:
        """Test set_parent method creates correct link."""
        with patch.object(AzureDevOpsClient, "add_work_item_link") as mock_add_link:
            mock_add_link.return_value = make_ado_response(123, "Test")

            client = AzureDevOpsClient(
                organization="test-org",
                project="test-project",
                pat="test-pat",
                use_config=False,
            )

            client.set_parent(work_item_id=123, parent_id=100)

            mock_add_link.assert_called_once_with(
                123, 100,
                link_type="System.LinkTypes.Hierarchy-Reverse",
                comment="Parent work item",
            )

    def test_add_child_method(self) -> None:
        """Test add_child method creates correct link."""
        with patch.object(AzureDevOpsClient, "add_work_item_link") as mock_add_link:
            mock_add_link.return_value = make_ado_response(100, "Parent")

            client = AzureDevOpsClient(
                organization="test-org",
                project="test-project",
                pat="test-pat",
                use_config=False,
            )

            client.add_child(work_item_id=100, child_id=123)

            mock_add_link.assert_called_once_with(
                100, 123,
                link_type="System.LinkTypes.Hierarchy-Forward",
                comment="Child work item",
            )

    def test_get_children_method(self) -> None:
        """Test get_children returns child work item IDs."""
        with patch.object(AzureDevOpsClient, "get_work_item_relations") as mock_relations:
            mock_relations.return_value = [
                {
                    "rel": "System.LinkTypes.Hierarchy-Forward",
                    "url": "https://dev.azure.com/org/_apis/wit/workitems/101",
                },
                {
                    "rel": "System.LinkTypes.Hierarchy-Forward",
                    "url": "https://dev.azure.com/org/_apis/wit/workitems/102",
                },
                {
                    "rel": "System.LinkTypes.Related",
                    "url": "https://dev.azure.com/org/_apis/wit/workitems/103",
                },
            ]

            client = AzureDevOpsClient(
                organization="test-org",
                project="test-project",
                pat="test-pat",
                use_config=False,
            )

            children = client.get_children(100)

            assert children == [101, 102]

    def test_get_parent_method(self) -> None:
        """Test get_parent returns parent work item ID."""
        with patch.object(AzureDevOpsClient, "get_work_item_relations") as mock_relations:
            mock_relations.return_value = [
                {
                    "rel": "System.LinkTypes.Hierarchy-Reverse",
                    "url": "https://dev.azure.com/org/_apis/wit/workitems/100",
                },
                {
                    "rel": "System.LinkTypes.Related",
                    "url": "https://dev.azure.com/org/_apis/wit/workitems/101",
                },
            ]

            client = AzureDevOpsClient(
                organization="test-org",
                project="test-project",
                pat="test-pat",
                use_config=False,
            )

            parent = client.get_parent(123)

            assert parent == 100

    def test_get_parent_returns_none_when_no_parent(self) -> None:
        """Test get_parent returns None when no parent exists."""
        with patch.object(AzureDevOpsClient, "get_work_item_relations") as mock_relations:
            mock_relations.return_value = [
                {
                    "rel": "System.LinkTypes.Related",
                    "url": "https://dev.azure.com/org/_apis/wit/workitems/101",
                },
            ]

            client = AzureDevOpsClient(
                organization="test-org",
                project="test-project",
                pat="test-pat",
                use_config=False,
            )

            parent = client.get_parent(123)

            assert parent is None


# ============================================================================
# Tests for Re-creation of Deleted Work Items
# ============================================================================


class TestRecreateDeletedWorkItems:
    """Test re-creation of Azure DevOps work items that have been deleted."""

    def test_recreate_preserves_parent_id(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test that re-created work items preserve parent_id hierarchy."""
        from beads_azdo_sync.azure_devops_client import AzureDevOpsAPIError

        # Task depends on feature (feature is parent)
        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-feature-1",
                "title": "Feature A",
                "status": "open",
                "issue_type": "feature",
                "external_ref": "azdo:100",
            },
            {
                "id": "beads-task-1",
                "title": "Task A",
                "status": "open",
                "issue_type": "task",
                "external_ref": "azdo:200",  # This work item was deleted
                "dependencies": [{"depends_on_id": "beads-feature-1"}],
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        # Only fail for the deleted task, not the feature
        def update_side_effect(**kwargs: Any) -> None:
            if kwargs.get("work_item_id") == 200:
                raise AzureDevOpsAPIError("Entity not found", status_code=404)

        mock_azdo_client.update_work_item.side_effect = update_side_effect

        # Should re-create with parent_id
        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=201,
            title="Task A",
        )

        sync_engine.push()

        # Verify create_work_item was called with parent_id
        call_kwargs = mock_azdo_client.create_work_item.call_args.kwargs
        assert call_kwargs["parent_id"] == 100

    def test_recreate_updates_external_ref(
        self,
        sync_engine: SyncEngine,
        beads_store: BeadsStore,
        mock_azdo_client: MagicMock,
    ) -> None:
        """Test that re-created work items update the external_ref in Beads."""
        from beads_azdo_sync.azure_devops_client import AzureDevOpsAPIError

        beads_issues: list[BeadsIssue] = [
            {
                "id": "beads-task-1",
                "title": "Task A",
                "status": "open",
                "issue_type": "task",
                "external_ref": "azdo:200",  # This was deleted
            },
        ]
        write_beads_issues(beads_store, beads_issues)

        # Simulate "not found" when updating deleted work item
        mock_azdo_client.update_work_item.side_effect = AzureDevOpsAPIError(
            "Entity not found", status_code=404
        )

        mock_azdo_client.create_work_item.return_value = make_ado_response(
            work_item_id=999,
            title="Task A",
        )

        sync_engine.push()

        # Verify Beads issue was updated with new ADO ref
        updated_issue = beads_store.get_issue_by_id("beads-task-1")
        assert updated_issue is not None
        assert updated_issue.get("external_ref") == "azdo:999"
