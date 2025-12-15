"""Beads JSONL reader/writer module.

This module handles reading and writing Beads issues from/to JSONL format.
The JSONL file location is determined from .beads/metadata.json.
"""

import json
from pathlib import Path
from typing import Any, TypedDict

from .exceptions import BeadsError
from .logger import get_logger


class BeadsIssue(TypedDict, total=False):
    """Type definition for a Beads issue.

    Note: Using total=False because not all fields are required in all contexts.
    """

    id: str
    title: str
    description: str
    status: str
    priority: int
    issue_type: str
    created_at: str
    updated_at: str
    external_ref: str | None
    dependencies: list[dict[str, Any]]
    closed_at: str | None


class BeadsMetadata(TypedDict):
    """Type definition for .beads/metadata.json."""

    database: str
    jsonl_export: str


class BeadsStore:
    """Handles reading and writing Beads issues from/to JSONL format."""

    def __init__(self, beads_dir: Path | None = None) -> None:
        """Initialize the Beads store.

        Args:
            beads_dir: Path to .beads directory. If None, defaults to .beads in current dir.
        """
        self.beads_dir = beads_dir or Path(".beads")
        self._metadata: BeadsMetadata | None = None
        self._issues_path: Path | None = None
        self.logger = get_logger(f"{__name__}.BeadsStore")

    @classmethod
    def detect_jsonl_path(cls, beads_dir: Path | None = None) -> Path | None:
        """Auto-detect issues.jsonl path from .beads/metadata.json.

        Args:
            beads_dir: Path to .beads directory. If None, defaults to .beads in current dir.

        Returns:
            Path to issues.jsonl, or None if metadata file doesn't exist or is invalid.
        """
        beads_path = beads_dir or Path(".beads")
        metadata_path = beads_path / "metadata.json"

        if not metadata_path.exists():
            return None

        try:
            with metadata_path.open("r", encoding="utf-8") as f:
                metadata: BeadsMetadata = json.load(f)
                jsonl_filename = metadata.get("jsonl_export", "issues.jsonl")
                return beads_path / jsonl_filename
        except (json.JSONDecodeError, OSError, KeyError):
            return None

    @property
    def metadata(self) -> BeadsMetadata:
        """Load and cache metadata from .beads/metadata.json."""
        if self._metadata is None:
            metadata_path = self.beads_dir / "metadata.json"
            if not metadata_path.exists():
                self.logger.error(f"Beads metadata file not found: {metadata_path}")
                raise BeadsError(
                    f"Beads metadata file not found: {metadata_path}. Is this a Beads repository?"
                )

            try:
                with metadata_path.open("r", encoding="utf-8") as f:
                    loaded_metadata: BeadsMetadata = json.load(f)
                    self._metadata = loaded_metadata
                    self.logger.debug(f"Loaded metadata from {metadata_path}")
            except json.JSONDecodeError as e:
                self.logger.error(f"Failed to parse metadata file: {e}")
                raise BeadsError(f"Invalid JSON in metadata file: {metadata_path}") from e
            except OSError as e:
                self.logger.error(f"Failed to read metadata file: {e}")
                raise BeadsError(f"Failed to read metadata file: {metadata_path}") from e

        # At this point, _metadata is guaranteed to be non-None
        assert self._metadata is not None
        return self._metadata

    @property
    def issues_path(self) -> Path:
        """Get the path to the issues JSONL file from metadata."""
        if self._issues_path is None:
            jsonl_filename = self.metadata["jsonl_export"]
            self._issues_path = self.beads_dir / jsonl_filename

        return self._issues_path

    def read_issues(self) -> list[BeadsIssue]:
        """Read all issues from the JSONL file.

        Returns:
            List of issue dictionaries.

        Raises:
            BeadsError: If the JSONL file cannot be read.
        """
        issues: list[BeadsIssue] = []

        if not self.issues_path.exists():
            # Return empty list if file doesn't exist (no issues yet)
            self.logger.debug(f"Issues file does not exist yet: {self.issues_path}")
            return issues

        try:
            with self.issues_path.open("r", encoding="utf-8") as f:
                for line_num, line in enumerate(f, start=1):
                    line = line.strip()
                    if not line:
                        continue

                    try:
                        issue = json.loads(line)
                        issues.append(issue)
                    except json.JSONDecodeError as e:
                        # Log malformed line and skip
                        self.logger.warning(f"Skipping malformed JSON at line {line_num}: {e}")
                        continue

            self.logger.debug(f"Read {len(issues)} issues from {self.issues_path}")
            return issues
        except OSError as e:
            self.logger.error(f"Failed to read issues file: {e}")
            raise BeadsError(f"Failed to read issues file: {self.issues_path}") from e

    def write_issue(self, issue: BeadsIssue) -> None:
        """Update or append an issue to the JSONL file.

        This function reads all issues, updates the matching one (by id),
        or appends if not found, then rewrites the entire file.

        Args:
            issue: The issue to write/update.

        Raises:
            BeadsError: If the issue does not have an 'id' field or write fails.
        """
        if "id" not in issue:
            self.logger.error("Attempted to write issue without 'id' field")
            raise BeadsError("Issue must have an 'id' field")

        try:
            issues = self.read_issues()

            # Find and update existing issue, or append if not found
            updated = False
            for i, existing in enumerate(issues):
                if existing.get("id") == issue["id"]:
                    issues[i] = issue
                    updated = True
                    break

            if not updated:
                issues.append(issue)
                self.logger.debug(f"Appending new issue: {issue['id']}")
            else:
                self.logger.debug(f"Updating existing issue: {issue['id']}")

            # Write all issues back
            with self.issues_path.open("w", encoding="utf-8") as f:
                for iss in issues:
                    json.dump(iss, f, ensure_ascii=False)
                    f.write("\n")

            self.logger.info(f"Wrote issue {issue['id']} to {self.issues_path}")
        except OSError as e:
            self.logger.error(f"Failed to write issue: {e}")
            raise BeadsError(f"Failed to write issue to {self.issues_path}") from e

    def get_issue_by_id(self, issue_id: str) -> BeadsIssue | None:
        """Get a single issue by its ID.

        Args:
            issue_id: The ID of the issue to retrieve.

        Returns:
            The issue dict if found, None otherwise.
        """
        issues = self.read_issues()
        for issue in issues:
            if issue.get("id") == issue_id:
                return issue
        return None

    def get_issues_by_external_ref(self, external_ref: str) -> list[BeadsIssue]:
        """Get all issues with a matching external_ref.

        Args:
            external_ref: The external_ref value to match (e.g., "linear:123abc").

        Returns:
            List of issues with matching external_ref.
        """
        issues = self.read_issues()
        return [issue for issue in issues if issue.get("external_ref") == external_ref]


# Convenience functions for backward compatibility / simpler usage


def get_beads_store(beads_dir: Path | None = None) -> BeadsStore:
    """Get a BeadsStore instance.

    Args:
        beads_dir: Path to .beads directory. If None, defaults to .beads in current dir.

    Returns:
        A BeadsStore instance.
    """
    return BeadsStore(beads_dir)


def read_issues(beads_dir: Path | None = None) -> list[BeadsIssue]:
    """Read all issues from the JSONL file.

    Args:
        beads_dir: Path to .beads directory. If None, defaults to .beads in current dir.

    Returns:
        List of issue dictionaries.
    """
    store = get_beads_store(beads_dir)
    return store.read_issues()


def write_issue(issue: BeadsIssue, beads_dir: Path | None = None) -> None:
    """Update or append an issue to the JSONL file.

    Args:
        issue: The issue to write/update.
        beads_dir: Path to .beads directory. If None, defaults to .beads in current dir.
    """
    store = get_beads_store(beads_dir)
    store.write_issue(issue)


def get_issue_by_id(issue_id: str, beads_dir: Path | None = None) -> BeadsIssue | None:
    """Get a single issue by its ID.

    Args:
        issue_id: The ID of the issue to retrieve.
        beads_dir: Path to .beads directory. If None, defaults to .beads in current dir.

    Returns:
        The issue dict if found, None otherwise.
    """
    store = get_beads_store(beads_dir)
    return store.get_issue_by_id(issue_id)


def get_issues_by_external_ref(
    external_ref: str, beads_dir: Path | None = None
) -> list[BeadsIssue]:
    """Get all issues with a matching external_ref.

    Args:
        external_ref: The external_ref value to match (e.g., "linear:123abc").
        beads_dir: Path to .beads directory. If None, defaults to .beads in current dir.

    Returns:
        List of issues with matching external_ref.
    """
    store = get_beads_store(beads_dir)
    return store.get_issues_by_external_ref(external_ref)
