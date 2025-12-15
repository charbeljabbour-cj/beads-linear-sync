"""Unit tests for core sync modules.

Tests:
- status_mapping: Bidirectional status mapping for Azure DevOps
- conflict_resolver: Timestamp comparison and edge cases
- sync_state: Hash computation, change detection, state persistence
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from beads_azdo_sync.conflict_resolver import (
    TimestampParseError,
    get_conflict_info,
    parse_iso8601_timestamp,
    resolve_conflict,
)
from beads_azdo_sync.status_mapping import (
    AGILE_STATE_TO_BEADS,
    BEADS_TO_AGILE_STATE,
    BEADS_TO_BASIC_STATE,
    BEADS_TO_CMMI_STATE,
    BEADS_TO_SCRUM_STATE,
    BEADS_PRIORITY_TO_ADO,
    ADO_PRIORITY_TO_BEADS,
    BEADS_TYPE_TO_ADO_TYPE,
    ADO_TYPE_TO_BEADS_TYPE,
    beads_status_to_ado_state,
    ado_state_to_beads_status,
    beads_type_to_ado_type,
    ado_type_to_beads_type,
    beads_priority_to_ado,
    ado_priority_to_beads,
)
from beads_azdo_sync.sync_state import SyncState

# ============================================================================
# Tests for status_mapping.py - Agile Process
# ============================================================================


class TestAgileStatusMapping:
    """Test bidirectional status mapping between Beads and Azure DevOps Agile process."""

    def test_beads_status_to_ado_state_agile_valid(self) -> None:
        """Test valid status mappings from Beads to ADO Agile states."""
        # Agile workflow states: New, Active, Resolved, Closed
        workflow_states = {
            "New": "Proposed",
            "Active": "InProgress",
            "Resolved": "Resolved",
            "Closed": "Completed",
            "Removed": "Removed",
        }

        assert beads_status_to_ado_state("open", "Task", workflow_states, "Agile") == "New"
        assert beads_status_to_ado_state("in_progress", "Task", workflow_states, "Agile") == "Active"
        assert beads_status_to_ado_state("closed", "Task", workflow_states, "Agile") == "Closed"
        assert beads_status_to_ado_state("blocked", "Task", workflow_states, "Agile") == "New"

    def test_beads_status_to_ado_state_agile_fallback_to_category(self) -> None:
        """Test fallback to category-based matching when preferred state missing."""
        # Workflow without "New" state but with another Proposed category state
        workflow_states = {
            "Backlog": "Proposed",  # Different name but same category
            "Active": "InProgress",
            "Closed": "Completed",
        }

        # Should fall back to category-based match
        result = beads_status_to_ado_state("open", "Task", workflow_states, "Agile")
        assert result == "Backlog"

    def test_beads_status_to_ado_state_invalid_status(self) -> None:
        """Test invalid Beads status returns None."""
        workflow_states = {"New": "Proposed"}

        assert beads_status_to_ado_state("invalid_status", "Task", workflow_states, "Agile") is None
        assert beads_status_to_ado_state("", "Task", workflow_states, "Agile") is None

    def test_ado_state_to_beads_status_agile(self) -> None:
        """Test ADO Agile state to Beads status mapping."""
        workflow_states = {
            "New": "Proposed",
            "Active": "InProgress",
            "Resolved": "Resolved",
            "Closed": "Completed",
            "Removed": "Removed",
        }

        assert ado_state_to_beads_status("New", workflow_states) == "open"
        assert ado_state_to_beads_status("Active", workflow_states) == "in_progress"
        assert ado_state_to_beads_status("Resolved", workflow_states) == "in_progress"
        assert ado_state_to_beads_status("Closed", workflow_states) == "closed"
        assert ado_state_to_beads_status("Removed", workflow_states) == "closed"

    def test_ado_state_to_beads_status_unknown_state(self) -> None:
        """Test unknown ADO state returns None."""
        workflow_states = {"New": "Proposed"}

        assert ado_state_to_beads_status("Unknown State", workflow_states) is None
        assert ado_state_to_beads_status("", workflow_states) is None


# ============================================================================
# Tests for status_mapping.py - Scrum Process
# ============================================================================


class TestScrumStatusMapping:
    """Test status mapping for Azure DevOps Scrum process."""

    def test_beads_status_to_ado_state_scrum_task(self) -> None:
        """Test Scrum Task state mapping."""
        workflow_states = {
            "To Do": "Proposed",
            "In Progress": "InProgress",
            "Done": "Completed",
            "Removed": "Removed",
        }

        assert beads_status_to_ado_state("open", "Task", workflow_states, "Scrum") == "To Do"
        assert beads_status_to_ado_state("in_progress", "Task", workflow_states, "Scrum") == "In Progress"
        assert beads_status_to_ado_state("closed", "Task", workflow_states, "Scrum") == "Done"

    def test_beads_status_to_ado_state_scrum_pbi(self) -> None:
        """Test Scrum Product Backlog Item state mapping."""
        workflow_states = {
            "New": "Proposed",
            "Approved": "Proposed",
            "Committed": "InProgress",
            "Done": "Completed",
            "Removed": "Removed",
        }

        # PBI uses "New" for open, "Committed" for in_progress
        assert beads_status_to_ado_state("open", "Product Backlog Item", workflow_states, "Scrum") == "New"
        assert beads_status_to_ado_state("in_progress", "Product Backlog Item", workflow_states, "Scrum") == "Committed"
        assert beads_status_to_ado_state("closed", "Product Backlog Item", workflow_states, "Scrum") == "Done"


# ============================================================================
# Tests for status_mapping.py - Basic Process
# ============================================================================


class TestBasicStatusMapping:
    """Test status mapping for Azure DevOps Basic process."""

    def test_beads_status_to_ado_state_basic(self) -> None:
        """Test Basic process state mapping."""
        workflow_states = {
            "To Do": "Proposed",
            "Doing": "InProgress",
            "Done": "Completed",
        }

        assert beads_status_to_ado_state("open", "Issue", workflow_states, "Basic") == "To Do"
        assert beads_status_to_ado_state("in_progress", "Issue", workflow_states, "Basic") == "Doing"
        assert beads_status_to_ado_state("closed", "Issue", workflow_states, "Basic") == "Done"
        assert beads_status_to_ado_state("blocked", "Issue", workflow_states, "Basic") == "To Do"


# ============================================================================
# Tests for status_mapping.py - CMMI Process
# ============================================================================


class TestCMMIStatusMapping:
    """Test status mapping for Azure DevOps CMMI process."""

    def test_beads_status_to_ado_state_cmmi(self) -> None:
        """Test CMMI process state mapping."""
        workflow_states = {
            "Proposed": "Proposed",
            "Active": "InProgress",
            "Resolved": "Resolved",
            "Closed": "Completed",
        }

        assert beads_status_to_ado_state("open", "Requirement", workflow_states, "CMMI") == "Proposed"
        assert beads_status_to_ado_state("in_progress", "Requirement", workflow_states, "CMMI") == "Active"
        assert beads_status_to_ado_state("closed", "Requirement", workflow_states, "CMMI") == "Closed"


# ============================================================================
# Tests for status_mapping.py - Issue Type Mapping
# ============================================================================


class TestIssueTypeMapping:
    """Test issue type mapping between Beads and Azure DevOps."""

    def test_beads_type_to_ado_type_default(self) -> None:
        """Test default Beads to ADO type mapping."""
        assert beads_type_to_ado_type("task") == "Task"
        assert beads_type_to_ado_type("bug") == "Bug"
        assert beads_type_to_ado_type("feature") == "User Story"
        assert beads_type_to_ado_type("epic") == "Epic"
        assert beads_type_to_ado_type("chore") == "Task"

    def test_beads_type_to_ado_type_with_available_types(self) -> None:
        """Test type mapping with available types constraint."""
        # Scrum process has Product Backlog Item instead of User Story
        scrum_types = ["Product Backlog Item", "Task", "Bug", "Epic", "Feature"]
        assert beads_type_to_ado_type("feature", scrum_types) == "Product Backlog Item"

        # CMMI process has Requirement instead of User Story
        cmmi_types = ["Requirement", "Task", "Bug", "Epic", "Feature"]
        assert beads_type_to_ado_type("feature", cmmi_types) == "Requirement"

        # Basic process has Issue instead of User Story
        basic_types = ["Issue", "Task", "Epic"]
        assert beads_type_to_ado_type("feature", basic_types) == "Issue"

    def test_beads_type_to_ado_type_fallback(self) -> None:
        """Test type mapping falls back to Task when no match."""
        limited_types = ["Task", "Bug"]
        assert beads_type_to_ado_type("feature", limited_types) == "Task"

    def test_ado_type_to_beads_type(self) -> None:
        """Test ADO to Beads type mapping."""
        assert ado_type_to_beads_type("Task") == "task"
        assert ado_type_to_beads_type("Bug") == "bug"
        assert ado_type_to_beads_type("User Story") == "feature"
        assert ado_type_to_beads_type("Product Backlog Item") == "feature"
        assert ado_type_to_beads_type("Requirement") == "feature"
        assert ado_type_to_beads_type("Issue") == "task"
        assert ado_type_to_beads_type("Epic") == "epic"
        assert ado_type_to_beads_type("Feature") == "feature"

    def test_ado_type_to_beads_type_unknown(self) -> None:
        """Test unknown ADO type defaults to task."""
        assert ado_type_to_beads_type("Unknown Type") == "task"


# ============================================================================
# Tests for status_mapping.py - Priority Mapping
# ============================================================================


class TestPriorityMapping:
    """Test priority mapping between Beads and Azure DevOps."""

    def test_beads_priority_to_ado(self) -> None:
        """Test Beads priority to ADO priority mapping."""
        # Beads: 0 (critical) -> 4 (backlog)
        # ADO:   1 (highest) -> 4 (lowest)
        assert beads_priority_to_ado(0) == 1  # critical -> highest
        assert beads_priority_to_ado(1) == 1  # high -> highest
        assert beads_priority_to_ado(2) == 2  # medium -> high
        assert beads_priority_to_ado(3) == 3  # low -> medium
        assert beads_priority_to_ado(4) == 4  # backlog -> low

    def test_beads_priority_to_ado_clamped(self) -> None:
        """Test Beads priority is clamped to valid range."""
        assert beads_priority_to_ado(-1) == 1  # Below min -> highest
        assert beads_priority_to_ado(5) == 4   # Above max -> low

    def test_ado_priority_to_beads(self) -> None:
        """Test ADO priority to Beads priority mapping."""
        assert ado_priority_to_beads(1) == 1  # highest -> high
        assert ado_priority_to_beads(2) == 2  # high -> medium
        assert ado_priority_to_beads(3) == 3  # medium -> low
        assert ado_priority_to_beads(4) == 4  # low -> backlog

    def test_ado_priority_to_beads_clamped(self) -> None:
        """Test ADO priority is clamped to valid range."""
        assert ado_priority_to_beads(0) == 1  # Below min -> high
        assert ado_priority_to_beads(5) == 4  # Above max -> backlog


# ============================================================================
# Tests for status_mapping.py - Mapping Constants
# ============================================================================


class TestMappingConstants:
    """Test that mapping constants are properly defined."""

    def test_beads_to_agile_state_completeness(self) -> None:
        """Test that Beads to Agile state mapping has all statuses."""
        assert "open" in BEADS_TO_AGILE_STATE
        assert "in_progress" in BEADS_TO_AGILE_STATE
        assert "closed" in BEADS_TO_AGILE_STATE
        assert "blocked" in BEADS_TO_AGILE_STATE

    def test_agile_state_to_beads_completeness(self) -> None:
        """Test that Agile state to Beads mapping has common states."""
        assert "New" in AGILE_STATE_TO_BEADS
        assert "Active" in AGILE_STATE_TO_BEADS
        assert "Resolved" in AGILE_STATE_TO_BEADS
        assert "Closed" in AGILE_STATE_TO_BEADS
        assert "Removed" in AGILE_STATE_TO_BEADS

    def test_beads_priority_mapping_completeness(self) -> None:
        """Test priority mappings cover expected ranges."""
        # Beads priorities 0-4 should all be mapped
        for p in range(5):
            assert p in BEADS_PRIORITY_TO_ADO

        # ADO priorities 1-4 should all be mapped
        for p in range(1, 5):
            assert p in ADO_PRIORITY_TO_BEADS

    def test_type_mapping_completeness(self) -> None:
        """Test type mappings cover expected types."""
        # Beads types
        for t in ["task", "bug", "feature", "epic", "chore"]:
            assert t in BEADS_TYPE_TO_ADO_TYPE

        # ADO types
        for t in ["Task", "Bug", "User Story", "Product Backlog Item", "Epic", "Feature"]:
            assert t in ADO_TYPE_TO_BEADS_TYPE


# ============================================================================
# Tests for conflict_resolver.py
# ============================================================================


class TestConflictResolver:
    """Test timestamp comparison and conflict resolution."""

    def test_parse_iso8601_timestamp_valid(self) -> None:
        """Test parsing valid ISO 8601 timestamps."""
        # With timezone
        dt = parse_iso8601_timestamp("2024-01-15T10:30:00Z")
        assert dt == datetime(2024, 1, 15, 10, 30, 0, tzinfo=UTC)

        # With offset
        dt = parse_iso8601_timestamp("2024-01-15T10:30:00+00:00")
        assert dt == datetime(2024, 1, 15, 10, 30, 0, tzinfo=UTC)

        # With microseconds
        dt = parse_iso8601_timestamp("2024-01-15T10:30:00.123456Z")
        assert dt == datetime(2024, 1, 15, 10, 30, 0, 123456, tzinfo=UTC)

    def test_parse_iso8601_timestamp_naive(self) -> None:
        """Test parsing naive (no timezone) timestamps."""
        # Should assume UTC for naive timestamps
        dt = parse_iso8601_timestamp("2024-01-15T10:30:00")
        assert dt.tzinfo is not None
        assert dt == datetime(2024, 1, 15, 10, 30, 0, tzinfo=UTC)

    def test_parse_iso8601_timestamp_none(self) -> None:
        """Test parsing None or empty timestamp."""
        # Should return epoch for None
        dt = parse_iso8601_timestamp(None)
        assert dt == datetime.fromtimestamp(0, tz=UTC)

        # Should return epoch for empty string
        dt = parse_iso8601_timestamp("")
        assert dt == datetime.fromtimestamp(0, tz=UTC)

    def test_parse_iso8601_timestamp_invalid(self) -> None:
        """Test parsing invalid timestamp raises error."""
        with pytest.raises(TimestampParseError):
            parse_iso8601_timestamp("not a timestamp")

        with pytest.raises(TimestampParseError):
            parse_iso8601_timestamp("2024-13-45")  # Invalid month/day

    def test_resolve_conflict_beads_wins(self) -> None:
        """Test conflict resolution when Beads was updated more recently."""
        beads_time = "2024-01-15T12:00:00Z"
        ado_time = "2024-01-15T11:00:00Z"

        assert resolve_conflict(beads_time, ado_time) == "beads"

    def test_resolve_conflict_ado_wins(self) -> None:
        """Test conflict resolution when Azure DevOps was updated more recently."""
        beads_time = "2024-01-15T10:00:00Z"
        ado_time = "2024-01-15T11:00:00Z"

        # resolve_conflict returns "linear" for external system (ADO in this case)
        assert resolve_conflict(beads_time, ado_time) == "linear"

    def test_resolve_conflict_tie_beads_wins(self) -> None:
        """Test conflict resolution when timestamps are equal - Beads wins."""
        same_time = "2024-01-15T12:00:00Z"

        assert resolve_conflict(same_time, same_time) == "beads"

    def test_resolve_conflict_none_timestamps(self) -> None:
        """Test conflict resolution with None timestamps."""
        # Both None - Beads wins
        assert resolve_conflict(None, None) == "beads"

        # Beads None, ADO has value - ADO wins
        assert resolve_conflict(None, "2024-01-15T12:00:00Z") == "linear"

        # ADO None, Beads has value - Beads wins
        assert resolve_conflict("2024-01-15T12:00:00Z", None) == "beads"

    def test_resolve_conflict_datetime_objects(self) -> None:
        """Test conflict resolution with datetime objects instead of strings."""
        beads_dt = datetime(2024, 1, 15, 12, 0, 0, tzinfo=UTC)
        ado_dt = datetime(2024, 1, 15, 11, 0, 0, tzinfo=UTC)

        assert resolve_conflict(beads_dt, ado_dt) == "beads"
        assert resolve_conflict(ado_dt, beads_dt) == "linear"

    def test_resolve_conflict_mixed_types(self) -> None:
        """Test conflict resolution with mixed string/datetime inputs."""
        beads_dt = datetime(2024, 1, 15, 12, 0, 0, tzinfo=UTC)
        ado_str = "2024-01-15T11:00:00Z"

        assert resolve_conflict(beads_dt, ado_str) == "beads"
        assert resolve_conflict(ado_str, beads_dt) == "linear"

    def test_resolve_conflict_naive_datetime(self) -> None:
        """Test conflict resolution with naive datetime objects."""
        # Naive datetimes should be treated as UTC
        beads_dt = datetime(2024, 1, 15, 12, 0, 0)  # No timezone
        ado_dt = datetime(2024, 1, 15, 11, 0, 0)  # No timezone

        assert resolve_conflict(beads_dt, ado_dt) == "beads"

    def test_get_conflict_info_structure(self) -> None:
        """Test conflict info returns correct structure."""
        beads_time = "2024-01-15T12:00:00Z"
        ado_time = "2024-01-15T11:00:00Z"

        info = get_conflict_info(beads_time, ado_time)

        # Check all expected keys are present
        assert "beads_dt" in info
        assert "linear_dt" in info
        assert "winner" in info
        assert "time_diff_seconds" in info
        assert "is_tie" in info

        # Check types
        assert isinstance(info["beads_dt"], datetime)
        assert isinstance(info["linear_dt"], datetime)
        assert isinstance(info["winner"], str)
        assert isinstance(info["time_diff_seconds"], float)
        assert isinstance(info["is_tie"], bool)

    def test_get_conflict_info_values(self) -> None:
        """Test conflict info returns correct values."""
        beads_time = "2024-01-15T12:00:00Z"
        ado_time = "2024-01-15T11:00:00Z"

        info = get_conflict_info(beads_time, ado_time)

        assert info["winner"] == "beads"
        assert info["time_diff_seconds"] == 3600.0  # 1 hour difference
        assert info["is_tie"] is False

    def test_get_conflict_info_tie(self) -> None:
        """Test conflict info with equal timestamps."""
        same_time = "2024-01-15T12:00:00Z"

        info = get_conflict_info(same_time, same_time)

        assert info["winner"] == "beads"
        assert info["time_diff_seconds"] == 0.0
        assert info["is_tie"] is True


# ============================================================================
# Tests for sync_state.py
# ============================================================================


class TestSyncState:
    """Test sync state persistence.

    SyncState is minimal - only tracks last_sync_timestamp.
    Beads is the source of truth for issue data and mappings.
    """

    def test_get_set_last_sync(self) -> None:
        """Test getting and setting last sync timestamp."""
        state = SyncState()

        # Initially None
        assert state.get_last_sync() is None

        # Set and retrieve
        now = datetime.now(tz=UTC)
        state.set_last_sync(now)

        retrieved = state.get_last_sync()
        assert retrieved is not None
        assert retrieved == now

    def test_load_nonexistent_file(self, tmp_path: Path) -> None:
        """Test loading state from non-existent file initializes empty state."""
        state_file = tmp_path / "nonexistent.json"
        state = SyncState(state_file)

        state.load()

        # Should initialize with empty state
        assert state.last_sync_timestamp is None

    def test_save_and_load_state(self, tmp_path: Path) -> None:
        """Test saving and loading state persistence."""
        state_file = tmp_path / "sync_state.json"
        state = SyncState(state_file)

        # Set timestamp
        now = datetime.now(tz=UTC)
        state.set_last_sync(now)

        # Save state
        state.save()

        # Load into new instance
        state2 = SyncState(state_file)
        state2.load()

        # Check timestamp (allow small difference due to serialization)
        loaded_sync = state2.get_last_sync()
        assert loaded_sync is not None
        assert abs((loaded_sync - now).total_seconds()) < 1

    def test_save_creates_directory(self, tmp_path: Path) -> None:
        """Test save creates parent directory if it doesn't exist."""
        nested_path = tmp_path / "nested" / "dir" / "state.json"
        state = SyncState(nested_path)

        state.set_last_sync(datetime.now(tz=UTC))
        state.save()

        # Verify file was created and directory exists
        assert nested_path.exists()
        assert nested_path.parent.exists()

    def test_load_corrupted_json(self, tmp_path: Path) -> None:
        """Test loading corrupted JSON file initializes fresh state."""
        state_file = tmp_path / "corrupted.json"

        # Write corrupted JSON
        state_file.write_text("{ this is not valid json }", encoding="utf-8")

        state = SyncState(state_file)
        state.load()

        # Should initialize with empty state instead of crashing
        assert state.last_sync_timestamp is None

    def test_save_atomic_write(self, tmp_path: Path) -> None:
        """Test save uses atomic write (temp file + rename)."""
        state_file = tmp_path / "state.json"
        state = SyncState(state_file)

        state.set_last_sync(datetime.now(tz=UTC))
        state.save()

        # Verify main file exists
        assert state_file.exists()

        # Verify temp file was cleaned up
        temp_file = state_file.with_suffix(".tmp")
        assert not temp_file.exists()

    def test_state_file_default_path(self) -> None:
        """Test default state file path is correct."""
        state = SyncState()
        # Note: The default path may reference the old linear sync name
        # but that's fine - it's just a filename
        assert "sync_state.json" in str(state.state_file)

    def test_state_file_custom_path(self) -> None:
        """Test custom state file path."""
        custom_path = Path("/custom/path/state.json")
        state = SyncState(custom_path)
        assert state.state_file == custom_path
