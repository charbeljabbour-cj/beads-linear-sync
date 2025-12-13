"""Project detection and configuration module.

This module provides utilities for detecting Beads projects and
managing project-level configuration for beads-linear-sync.
"""

from dataclasses import dataclass
from pathlib import Path

from .logger import get_logger

logger = get_logger(__name__)


@dataclass
class ProjectInfo:
    """Information about a detected Beads project.

    Attributes:
        root: The project root directory (parent of .beads/)
        beads_dir: Path to the .beads directory
        jsonl_path: Path to the issues.jsonl file (if detected)
        claude_dir: Path to .claude directory (may not exist)
        hooks_dir: Path to .claude/hooks directory (may not exist)
        has_linear_sync: Whether Linear sync is already configured
    """

    root: Path
    beads_dir: Path
    jsonl_path: Path | None
    claude_dir: Path
    hooks_dir: Path
    has_linear_sync: bool


def find_beads_root(start_path: Path | None = None, max_depth: int = 10) -> Path | None:
    """Find the Beads project root by searching up the directory tree.

    Searches for a .beads/ directory starting from start_path and
    moving up through parent directories.

    Args:
        start_path: Directory to start searching from (defaults to cwd)
        max_depth: Maximum number of parent directories to check

    Returns:
        Path to the project root (parent of .beads/), or None if not found
    """
    current = (start_path or Path.cwd()).resolve()

    for _ in range(max_depth):
        beads_dir = current / ".beads"
        if beads_dir.is_dir():
            logger.debug(f"Found .beads directory at {beads_dir}")
            return current

        parent = current.parent
        if parent == current:
            # Reached filesystem root
            break
        current = parent

    logger.debug(
        f"No .beads directory found within {max_depth} levels of {start_path or Path.cwd()}"
    )
    return None


def detect_jsonl_path(beads_dir: Path) -> Path | None:
    """Detect the issues.jsonl path from .beads/metadata.json.

    Args:
        beads_dir: Path to the .beads directory

    Returns:
        Path to issues.jsonl, or None if not detectable
    """
    import json

    metadata_path = beads_dir / "metadata.json"
    if not metadata_path.exists():
        # Fall back to default filename
        default_path = beads_dir / "issues.jsonl"
        if default_path.exists():
            return default_path
        return None

    try:
        with metadata_path.open("r", encoding="utf-8") as f:
            metadata = json.load(f)
            jsonl_filename = metadata.get("jsonl_export", "issues.jsonl")
            return beads_dir / jsonl_filename
    except (json.JSONDecodeError, OSError):
        return None


def detect_project(start_path: Path | None = None) -> ProjectInfo | None:
    """Detect a Beads project and gather configuration info.

    Args:
        start_path: Directory to start searching from (defaults to cwd)

    Returns:
        ProjectInfo with detected configuration, or None if not a Beads project
    """
    root = find_beads_root(start_path)
    if root is None:
        return None

    beads_dir = root / ".beads"
    claude_dir = root / ".claude"
    hooks_dir = claude_dir / "hooks"

    # Detect JSONL path
    jsonl_path = detect_jsonl_path(beads_dir)

    # Check if Linear sync is already configured
    has_linear_sync = False
    hook_script = hooks_dir / "beads_linear_sync.sh"
    settings_file = claude_dir / "settings.local.json"

    if hook_script.exists() or settings_file.exists():
        has_linear_sync = True

    return ProjectInfo(
        root=root,
        beads_dir=beads_dir,
        jsonl_path=jsonl_path,
        claude_dir=claude_dir,
        hooks_dir=hooks_dir,
        has_linear_sync=has_linear_sync,
    )


def is_beads_project(path: Path | None = None) -> bool:
    """Check if the given path is within a Beads project.

    Args:
        path: Path to check (defaults to cwd)

    Returns:
        True if path is within a Beads project
    """
    return find_beads_root(path) is not None


def get_project_or_fail(start_path: Path | None = None) -> ProjectInfo:
    """Get project info or raise an error if not in a Beads project.

    Args:
        start_path: Directory to start searching from (defaults to cwd)

    Returns:
        ProjectInfo for the detected project

    Raises:
        ConfigurationError: If not in a Beads project
    """
    from .exceptions import ConfigurationError

    project = detect_project(start_path)
    if project is None:
        raise ConfigurationError(
            "Not in a Beads project. Run this command from a directory containing .beads/ "
            "or use 'beads-linear-sync init' to set up a new project."
        )
    return project
