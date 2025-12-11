"""Unit tests for core sync modules.

Tests:
- status_mapping: Bidirectional status mapping
- conflict_resolver: Timestamp comparison and edge cases
- sync_state: Hash computation, change detection, state persistence
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from beads_linear_sync.conflict_resolver import (
    TimestampParseError,
    get_conflict_info,
    parse_iso8601_timestamp,
    resolve_conflict,
)
from beads_linear_sync.status_mapping import (
    BEADS_TO_LINEAR_STATE,
    LINEAR_TO_BEADS_STATUS,
    beads_status_to_linear_state,
    beads_status_to_linear_state_with_fallback,
    get_fallback_state_id,
    linear_state_to_beads_status,
)
from beads_linear_sync.sync_state import SyncState

# ============================================================================
# Tests for status_mapping.py
# ============================================================================


class TestStatusMapping:
    """Test bidirectional status mapping between Beads and Linear."""

    def test_beads_status_to_linear_state_valid_statuses(self) -> None:
        """Test valid status mappings from Beads to Linear."""
        workflow_states = {
            "Backlog": "state_backlog_123",
            "In Progress": "state_progress_456",
            "Done": "state_done_789",
        }

        # Test all standard Beads statuses
        assert beads_status_to_linear_state("open", workflow_states) == "state_backlog_123"
        assert beads_status_to_linear_state("in_progress", workflow_states) == "state_progress_456"
        assert beads_status_to_linear_state("closed", workflow_states) == "state_done_789"
        assert beads_status_to_linear_state("blocked", workflow_states) == "state_backlog_123"

    def test_beads_status_to_linear_state_invalid_status(self) -> None:
        """Test invalid Beads status returns None."""
        workflow_states = {"Backlog": "state_123"}

        assert beads_status_to_linear_state("invalid_status", workflow_states) is None
        assert beads_status_to_linear_state("", workflow_states) is None

    def test_beads_status_to_linear_state_missing_workflow_state(self) -> None:
        """Test behavior when workflow doesn't have the required state."""
        workflow_states = {
            "Todo": "state_todo_123",  # No "Backlog" state
        }

        # Should return None when preferred state is missing
        assert beads_status_to_linear_state("open", workflow_states) is None

    def test_linear_state_to_beads_status_valid_states(self) -> None:
        """Test valid state mappings from Linear to Beads."""
        assert linear_state_to_beads_status("Backlog") == "open"
        assert linear_state_to_beads_status("Todo") == "open"
        assert linear_state_to_beads_status("In Progress") == "in_progress"
        assert linear_state_to_beads_status("In Review") == "in_progress"
        assert linear_state_to_beads_status("Done") == "closed"
        assert linear_state_to_beads_status("Canceled") == "closed"
        assert linear_state_to_beads_status("Completed") == "closed"

    def test_linear_state_to_beads_status_invalid_state(self) -> None:
        """Test invalid Linear state returns None."""
        assert linear_state_to_beads_status("Unknown State") is None
        assert linear_state_to_beads_status("") is None

    def test_get_fallback_state_id_first_match(self) -> None:
        """Test fallback returns first matching state."""
        workflow_states = {
            "Todo": "state_todo_123",
            "Backlog": "state_backlog_456",
            "In Progress": "state_progress_789",
        }

        # Should return first match in preference order
        result = get_fallback_state_id(workflow_states, ["Backlog", "Todo"])
        assert result == "state_backlog_456"

        result = get_fallback_state_id(workflow_states, ["Triage", "Todo", "Backlog"])
        assert result == "state_todo_123"  # Skips missing "Triage", returns "Todo"

    def test_get_fallback_state_id_no_match(self) -> None:
        """Test fallback returns None when no states match."""
        workflow_states = {"Done": "state_done_123"}

        result = get_fallback_state_id(workflow_states, ["Backlog", "Todo", "Triage"])
        assert result is None

    def test_get_fallback_state_id_empty_preferences(self) -> None:
        """Test fallback with empty preference list."""
        workflow_states = {"Backlog": "state_123"}

        result = get_fallback_state_id(workflow_states, [])
        assert result is None

    def test_beads_status_to_linear_state_with_fallback_success(self) -> None:
        """Test fallback logic successfully finds alternate states."""
        workflow_states = {
            "Todo": "state_todo_123",  # No "Backlog", but has "Todo"
            "In Progress": "state_progress_456",
            "Completed": "state_completed_789",  # No "Done", but has "Completed"
        }

        # "open" should fallback to "Todo" when "Backlog" is missing
        assert (
            beads_status_to_linear_state_with_fallback("open", workflow_states) == "state_todo_123"
        )

        # "in_progress" should find "In Progress"
        assert (
            beads_status_to_linear_state_with_fallback("in_progress", workflow_states)
            == "state_progress_456"
        )

        # "closed" should fallback to "Completed" when "Done" is missing
        assert (
            beads_status_to_linear_state_with_fallback("closed", workflow_states)
            == "state_completed_789"
        )

    def test_beads_status_to_linear_state_with_fallback_no_match(self) -> None:
        """Test fallback returns None when no suitable state found."""
        workflow_states = {"Unknown": "state_unknown_123"}

        assert beads_status_to_linear_state_with_fallback("open", workflow_states) is None
        assert beads_status_to_linear_state_with_fallback("in_progress", workflow_states) is None
        assert beads_status_to_linear_state_with_fallback("closed", workflow_states) is None

    def test_mapping_constants_completeness(self) -> None:
        """Test that mapping constants are properly defined."""
        # Check Beads to Linear mapping has all expected statuses
        assert "open" in BEADS_TO_LINEAR_STATE
        assert "in_progress" in BEADS_TO_LINEAR_STATE
        assert "closed" in BEADS_TO_LINEAR_STATE
        assert "blocked" in BEADS_TO_LINEAR_STATE

        # Check Linear to Beads mapping has common states
        assert "Backlog" in LINEAR_TO_BEADS_STATUS
        assert "Todo" in LINEAR_TO_BEADS_STATUS
        assert "In Progress" in LINEAR_TO_BEADS_STATUS
        assert "Done" in LINEAR_TO_BEADS_STATUS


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
        linear_time = "2024-01-15T11:00:00Z"

        assert resolve_conflict(beads_time, linear_time) == "beads"

    def test_resolve_conflict_linear_wins(self) -> None:
        """Test conflict resolution when Linear was updated more recently."""
        beads_time = "2024-01-15T10:00:00Z"
        linear_time = "2024-01-15T11:00:00Z"

        assert resolve_conflict(beads_time, linear_time) == "linear"

    def test_resolve_conflict_tie_beads_wins(self) -> None:
        """Test conflict resolution when timestamps are equal - Beads wins."""
        same_time = "2024-01-15T12:00:00Z"

        assert resolve_conflict(same_time, same_time) == "beads"

    def test_resolve_conflict_none_timestamps(self) -> None:
        """Test conflict resolution with None timestamps."""
        # Both None - Beads wins
        assert resolve_conflict(None, None) == "beads"

        # Beads None, Linear has value - Linear wins
        assert resolve_conflict(None, "2024-01-15T12:00:00Z") == "linear"

        # Linear None, Beads has value - Beads wins
        assert resolve_conflict("2024-01-15T12:00:00Z", None) == "beads"

    def test_resolve_conflict_datetime_objects(self) -> None:
        """Test conflict resolution with datetime objects instead of strings."""
        beads_dt = datetime(2024, 1, 15, 12, 0, 0, tzinfo=UTC)
        linear_dt = datetime(2024, 1, 15, 11, 0, 0, tzinfo=UTC)

        assert resolve_conflict(beads_dt, linear_dt) == "beads"
        assert resolve_conflict(linear_dt, beads_dt) == "linear"

    def test_resolve_conflict_mixed_types(self) -> None:
        """Test conflict resolution with mixed string/datetime inputs."""
        beads_dt = datetime(2024, 1, 15, 12, 0, 0, tzinfo=UTC)
        linear_str = "2024-01-15T11:00:00Z"

        assert resolve_conflict(beads_dt, linear_str) == "beads"
        assert resolve_conflict(linear_str, beads_dt) == "linear"

    def test_resolve_conflict_naive_datetime(self) -> None:
        """Test conflict resolution with naive datetime objects."""
        # Naive datetimes should be treated as UTC
        beads_dt = datetime(2024, 1, 15, 12, 0, 0)  # No timezone
        linear_dt = datetime(2024, 1, 15, 11, 0, 0)  # No timezone

        assert resolve_conflict(beads_dt, linear_dt) == "beads"

    def test_get_conflict_info_structure(self) -> None:
        """Test conflict info returns correct structure."""
        beads_time = "2024-01-15T12:00:00Z"
        linear_time = "2024-01-15T11:00:00Z"

        info = get_conflict_info(beads_time, linear_time)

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
        linear_time = "2024-01-15T11:00:00Z"

        info = get_conflict_info(beads_time, linear_time)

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
    """Test hash computation, change detection, and state persistence."""

    def test_compute_issue_hash_consistent(self) -> None:
        """Test that hash computation is consistent for same input."""
        state = SyncState()

        issue1 = {
            "id": "issue-1",
            "title": "Test Issue",
            "status": "open",
            "description": "Test description",
            "priority": 2,
        }

        issue2 = {
            "id": "issue-1",
            "title": "Test Issue",
            "status": "open",
            "description": "Test description",
            "priority": 2,
        }

        hash1 = state.compute_issue_hash(issue1)
        hash2 = state.compute_issue_hash(issue2)

        assert hash1 == hash2
        assert len(hash1) == 64  # SHA256 produces 64 hex characters

    def test_compute_issue_hash_different_for_changes(self) -> None:
        """Test that hash changes when relevant fields change."""
        state = SyncState()

        base_issue = {
            "id": "issue-1",
            "title": "Test Issue",
            "status": "open",
            "description": "Test description",
            "priority": 2,
        }

        # Different title
        issue_different_title = {**base_issue, "title": "Different Title"}
        assert state.compute_issue_hash(base_issue) != state.compute_issue_hash(
            issue_different_title
        )

        # Different status
        issue_different_status = {**base_issue, "status": "in_progress"}
        assert state.compute_issue_hash(base_issue) != state.compute_issue_hash(
            issue_different_status
        )

        # Different description
        issue_different_desc = {**base_issue, "description": "Different description"}
        assert state.compute_issue_hash(base_issue) != state.compute_issue_hash(
            issue_different_desc
        )

        # Different priority
        issue_different_priority = {**base_issue, "priority": 4}
        assert state.compute_issue_hash(base_issue) != state.compute_issue_hash(
            issue_different_priority
        )

    def test_compute_issue_hash_ignores_metadata(self) -> None:
        """Test that hash ignores non-relevant fields like timestamps."""
        state = SyncState()

        issue1 = {
            "id": "issue-1",
            "title": "Test Issue",
            "status": "open",
            "description": "Test description",
            "priority": 2,
            "updated_at": "2024-01-15T12:00:00Z",
            "created_at": "2024-01-01T10:00:00Z",
        }

        issue2 = {
            "id": "issue-1",
            "title": "Test Issue",
            "status": "open",
            "description": "Test description",
            "priority": 2,
            "updated_at": "2024-01-16T14:00:00Z",  # Different timestamp
            "created_at": "2024-01-02T11:00:00Z",  # Different timestamp
        }

        # Hashes should be identical despite different timestamps
        assert state.compute_issue_hash(issue1) == state.compute_issue_hash(issue2)

    def test_compute_issue_hash_missing_fields(self) -> None:
        """Test hash computation with missing fields uses defaults."""
        state = SyncState()

        issue_minimal = {"id": "issue-1"}
        issue_complete = {
            "id": "issue-1",
            "title": "",
            "status": "",
            "description": "",
            "priority": 2,
        }

        # Should produce same hash since missing fields use empty string defaults
        assert state.compute_issue_hash(issue_minimal) == state.compute_issue_hash(issue_complete)

    def test_has_changed_no_previous_hash(self) -> None:
        """Test has_changed returns True when no previous hash exists."""
        state = SyncState()

        issue = {
            "id": "issue-1",
            "title": "Test Issue",
            "status": "open",
        }

        assert state.has_changed("issue-1", issue) is True

    def test_has_changed_detects_changes(self) -> None:
        """Test has_changed correctly detects when issue has changed."""
        state = SyncState()

        original_issue = {
            "id": "issue-1",
            "title": "Original Title",
            "status": "open",
            "description": "Original description",
            "priority": 2,
        }

        # Store original hash
        original_hash = state.compute_issue_hash(original_issue)
        state.set_issue_hash("issue-1", original_hash)

        # Same issue - should not be changed
        assert state.has_changed("issue-1", original_issue) is False

        # Modified issue - should be changed
        modified_issue = {**original_issue, "title": "Modified Title"}
        assert state.has_changed("issue-1", modified_issue) is True

    def test_get_set_issue_hash(self) -> None:
        """Test getting and setting issue hashes."""
        state = SyncState()

        # Initially None
        assert state.get_issue_hash("issue-1") is None

        # Set and retrieve
        state.set_issue_hash("issue-1", "abc123hash")
        assert state.get_issue_hash("issue-1") == "abc123hash"

        # Update existing
        state.set_issue_hash("issue-1", "xyz789hash")
        assert state.get_issue_hash("issue-1") == "xyz789hash"

    def test_get_set_linear_mapping(self) -> None:
        """Test getting and setting Linear issue mappings."""
        state = SyncState()

        # Initially None
        assert state.get_linear_mapping("issue-1") is None

        # Set and retrieve
        state.set_linear_mapping("issue-1", "LINEAR-123")
        assert state.get_linear_mapping("issue-1") == "LINEAR-123"

        # Update existing
        state.set_linear_mapping("issue-1", "LINEAR-456")
        assert state.get_linear_mapping("issue-1") == "LINEAR-456"

    def test_remove_linear_mapping(self) -> None:
        """Test removing Linear issue mappings."""
        state = SyncState()

        # Set mapping
        state.set_linear_mapping("issue-1", "LINEAR-123")
        assert state.get_linear_mapping("issue-1") == "LINEAR-123"

        # Remove mapping
        state.remove_linear_mapping("issue-1")
        assert state.get_linear_mapping("issue-1") is None

        # Remove non-existent mapping (should not raise error)
        state.remove_linear_mapping("issue-999")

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

    def test_compute_combined_hash_consistent(self) -> None:
        """Test combined hash is consistent for same issues."""
        state = SyncState()

        issues1 = [
            {"id": "issue-1", "title": "First", "status": "open"},
            {"id": "issue-2", "title": "Second", "status": "in_progress"},
        ]

        issues2 = [
            {"id": "issue-1", "title": "First", "status": "open"},
            {"id": "issue-2", "title": "Second", "status": "in_progress"},
        ]

        hash1 = state.compute_combined_hash(issues1)
        hash2 = state.compute_combined_hash(issues2)

        assert hash1 == hash2
        assert len(hash1) == 64  # SHA256 hex

    def test_compute_combined_hash_order_independent(self) -> None:
        """Test combined hash is same regardless of input order (issues sorted by ID)."""
        state = SyncState()

        issues_order1 = [
            {"id": "issue-1", "title": "First", "status": "open"},
            {"id": "issue-2", "title": "Second", "status": "in_progress"},
        ]

        issues_order2 = [
            {"id": "issue-2", "title": "Second", "status": "in_progress"},
            {"id": "issue-1", "title": "First", "status": "open"},
        ]

        hash1 = state.compute_combined_hash(issues_order1)
        hash2 = state.compute_combined_hash(issues_order2)

        assert hash1 == hash2

    def test_compute_combined_hash_detects_changes(self) -> None:
        """Test combined hash changes when any issue changes."""
        state = SyncState()

        original_issues = [
            {"id": "issue-1", "title": "First", "status": "open"},
            {"id": "issue-2", "title": "Second", "status": "in_progress"},
        ]

        # Change one issue
        modified_issues = [
            {"id": "issue-1", "title": "First Modified", "status": "open"},
            {"id": "issue-2", "title": "Second", "status": "in_progress"},
        ]

        original_hash = state.compute_combined_hash(original_issues)
        modified_hash = state.compute_combined_hash(modified_issues)

        assert original_hash != modified_hash

    def test_should_skip_push_no_previous_hash(self) -> None:
        """Test should_skip_push returns False when no previous push hash."""
        state = SyncState()

        issues = [{"id": "issue-1", "title": "Test", "status": "open"}]

        # No previous hash - should not skip
        assert state.should_skip_push(issues) is False

    def test_should_skip_push_no_changes(self) -> None:
        """Test should_skip_push returns True when nothing has changed."""
        state = SyncState()

        issues = [
            {"id": "issue-1", "title": "First", "status": "open"},
            {"id": "issue-2", "title": "Second", "status": "in_progress"},
        ]

        # Set initial push hash
        state.update_push_hash(issues)

        # Same issues - should skip
        assert state.should_skip_push(issues) is True

    def test_should_skip_push_detects_changes(self) -> None:
        """Test should_skip_push returns False when issues have changed."""
        state = SyncState()

        original_issues = [
            {"id": "issue-1", "title": "First", "status": "open"},
        ]

        # Set initial push hash
        state.update_push_hash(original_issues)

        # Modified issues - should not skip
        modified_issues = [
            {"id": "issue-1", "title": "First Modified", "status": "open"},
        ]

        assert state.should_skip_push(modified_issues) is False

    def test_update_push_hash(self) -> None:
        """Test updating push hash after successful push."""
        state = SyncState()

        issues = [{"id": "issue-1", "title": "Test", "status": "open"}]

        # Initially no hash
        assert state.last_beads_push_hash is None

        # Update hash
        state.update_push_hash(issues)

        assert state.last_beads_push_hash is not None
        assert len(state.last_beads_push_hash) == 64  # SHA256 hex

        # Should now skip push for same issues
        assert state.should_skip_push(issues) is True

    def test_load_nonexistent_file(self, tmp_path: Path) -> None:
        """Test loading state from non-existent file initializes empty state."""
        state_file = tmp_path / "nonexistent.json"
        state = SyncState(state_file)

        state.load()

        # Should initialize with empty state
        assert state.last_sync_timestamp is None
        assert state.issue_hashes == {}
        assert state.linear_mappings == {}
        assert state.last_beads_push_hash is None

    def test_save_and_load_state(self, tmp_path: Path) -> None:
        """Test saving and loading state persistence."""
        state_file = tmp_path / "sync_state.json"
        state = SyncState(state_file)

        # Set some state
        state.set_issue_hash("issue-1", "hash123")
        state.set_issue_hash("issue-2", "hash456")
        state.set_linear_mapping("issue-1", "LINEAR-123")
        state.set_linear_mapping("issue-2", "LINEAR-456")
        now = datetime.now(tz=UTC)
        state.set_last_sync(now)
        state.last_beads_push_hash = "combined_hash_abc"

        # Save state
        state.save()

        # Load into new instance
        state2 = SyncState(state_file)
        state2.load()

        # Verify all data persisted
        assert state2.get_issue_hash("issue-1") == "hash123"
        assert state2.get_issue_hash("issue-2") == "hash456"
        assert state2.get_linear_mapping("issue-1") == "LINEAR-123"
        assert state2.get_linear_mapping("issue-2") == "LINEAR-456"
        assert state2.last_beads_push_hash == "combined_hash_abc"

        # Check timestamp (allow small difference due to serialization)
        loaded_sync = state2.get_last_sync()
        assert loaded_sync is not None
        assert abs((loaded_sync - now).total_seconds()) < 1

    def test_save_creates_directory(self, tmp_path: Path) -> None:
        """Test save creates parent directory if it doesn't exist."""
        nested_path = tmp_path / "nested" / "dir" / "state.json"
        state = SyncState(nested_path)

        state.set_issue_hash("issue-1", "hash123")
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
        assert state.issue_hashes == {}
        assert state.linear_mappings == {}

    def test_save_atomic_write(self, tmp_path: Path) -> None:
        """Test save uses atomic write (temp file + rename)."""
        state_file = tmp_path / "state.json"
        state = SyncState(state_file)

        state.set_issue_hash("issue-1", "hash123")
        state.save()

        # Verify main file exists
        assert state_file.exists()

        # Verify temp file was cleaned up
        temp_file = state_file.with_suffix(".tmp")
        assert not temp_file.exists()

    def test_state_file_default_path(self) -> None:
        """Test default state file path is correct."""
        state = SyncState()
        assert state.state_file == Path(".beads/linear_sync_state.json")

    def test_state_file_custom_path(self) -> None:
        """Test custom state file path."""
        custom_path = Path("/custom/path/state.json")
        state = SyncState(custom_path)
        assert state.state_file == custom_path
