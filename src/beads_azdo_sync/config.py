"""Hierarchical configuration system for beads-linear-sync.

Configuration is loaded from multiple sources with the following priority
(highest to lowest):
1. Environment variables
2. Project config (.beads/linear_sync.toml)
3. Global config (~/.config/beads-linear-sync/config.toml)

Supported configuration keys:
- linear_api_key: Linear API key for authentication
- linear_team_id: Linear team UUID
- linear_team_key: Linear team key (e.g., "ENG")
- linear_project_id: Linear project UUID (optional)
- sync_mode: Default sync mode ("push" or "sync")
- dry_run: Default dry-run setting (true/false)
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .logger import get_logger

logger = get_logger(__name__)

# Default paths
DEFAULT_GLOBAL_CONFIG_DIR = Path.home() / ".config" / "beads-linear-sync"
DEFAULT_GLOBAL_CONFIG_FILE = DEFAULT_GLOBAL_CONFIG_DIR / "config.toml"
DEFAULT_PROJECT_CONFIG_FILE = ".beads/linear_sync.toml"

# Environment variable mappings (env var -> config key)
ENV_VAR_MAPPING: dict[str, str] = {
    # Azure DevOps configuration
    "AZURE_DEVOPS_PAT": "azure_devops_pat",
    "AZURE_DEVOPS_ORG": "azure_devops_org",
    "AZURE_DEVOPS_PROJECT": "azure_devops_project",
    # Legacy Linear configuration (for migration)
    "LINEAR_API_KEY": "linear_api_key",
    "LINEAR_TEAM_ID": "linear_team_id",
    "LINEAR_TEAM_KEY": "linear_team_key",
    "LINEAR_PROJECT_ID": "linear_project_id",
    # Common configuration
    "BEADS_JSONL_PATH": "beads_jsonl_path",
    "BEADS_SYNC_STATE_FILE": "sync_state_file",
    "BLS_SYNC_MODE": "sync_mode",
    "BLS_DRY_RUN": "dry_run",
}

# Reverse mapping (config key -> env var)
CONFIG_KEY_TO_ENV: dict[str, str] = {v: k for k, v in ENV_VAR_MAPPING.items()}

# Valid configuration keys with their types
CONFIG_SCHEMA: dict[str, type] = {
    # Azure DevOps configuration
    "azure_devops_pat": str,
    "azure_devops_org": str,
    "azure_devops_project": str,
    # Legacy Linear configuration (for migration)
    "linear_api_key": str,
    "linear_team_id": str,
    "linear_team_key": str,
    "linear_project_id": str,
    # Common configuration
    "beads_jsonl_path": str,
    "sync_state_file": str,
    "sync_mode": str,
    "dry_run": bool,
}


@dataclass
class ConfigSource:
    """Represents a configuration source with its values."""

    name: str
    path: Path | None
    values: dict[str, Any] = field(default_factory=lambda: {})

    def get(self, key: str) -> Any | None:
        """Get a value from this source."""
        return self.values.get(key)


@dataclass
class Config:
    """Hierarchical configuration container.

    Loads configuration from environment, project, and global sources.
    Values are resolved in priority order: env > project > global.
    """

    env_source: ConfigSource
    project_source: ConfigSource
    global_source: ConfigSource

    @classmethod
    def load(
        cls,
        project_root: Path | None = None,
        global_config_path: Path | None = None,
    ) -> Config:
        """Load configuration from all sources.

        Args:
            project_root: Project root directory (for finding project config)
            global_config_path: Path to global config file (defaults to ~/.config/...)

        Returns:
            Loaded Config instance
        """
        # Load environment variables
        env_values: dict[str, Any] = {}
        for env_var, config_key in ENV_VAR_MAPPING.items():
            value = os.environ.get(env_var)
            if value is not None:
                # Convert boolean strings
                if config_key == "dry_run":
                    env_values[config_key] = value.lower() in ("true", "1", "yes")
                else:
                    env_values[config_key] = value

        env_source = ConfigSource(name="environment", path=None, values=env_values)

        # Load project config
        project_values: dict[str, Any] = {}
        project_config_path: Path | None = None

        if project_root:
            project_config_path = project_root / DEFAULT_PROJECT_CONFIG_FILE
        else:
            # Try to find project root
            from .project import find_beads_root

            root = find_beads_root()
            if root:
                project_config_path = root / DEFAULT_PROJECT_CONFIG_FILE

        if project_config_path and project_config_path.exists():
            try:
                project_values = _load_toml(project_config_path)
                logger.debug(f"Loaded project config from {project_config_path}")
            except Exception as e:
                logger.warning(f"Failed to load project config: {e}")

        project_source = ConfigSource(
            name="project",
            path=project_config_path,
            values=project_values,
        )

        # Load global config
        global_path = global_config_path or DEFAULT_GLOBAL_CONFIG_FILE
        global_values: dict[str, Any] = {}

        if global_path.exists():
            try:
                global_values = _load_toml(global_path)
                logger.debug(f"Loaded global config from {global_path}")
            except Exception as e:
                logger.warning(f"Failed to load global config: {e}")

        global_source = ConfigSource(
            name="global",
            path=global_path,
            values=global_values,
        )

        return cls(
            env_source=env_source,
            project_source=project_source,
            global_source=global_source,
        )

    def get(self, key: str, default: Any = None) -> Any:
        """Get a configuration value with priority resolution.

        Priority: environment > project > global > default

        Args:
            key: Configuration key
            default: Default value if not found

        Returns:
            Configuration value or default
        """
        # Check environment first
        value = self.env_source.get(key)
        if value is not None:
            return value

        # Check project config
        value = self.project_source.get(key)
        if value is not None:
            return value

        # Check global config
        value = self.global_source.get(key)
        if value is not None:
            return value

        return default

    def get_source(self, key: str) -> str | None:
        """Get the source name where a key's value comes from.

        Args:
            key: Configuration key

        Returns:
            Source name ("environment", "project", "global") or None
        """
        if self.env_source.get(key) is not None:
            return "environment"
        if self.project_source.get(key) is not None:
            return "project"
        if self.global_source.get(key) is not None:
            return "global"
        return None

    def get_all(self) -> dict[str, tuple[Any, str | None]]:
        """Get all configuration values with their sources.

        Returns:
            Dict mapping keys to (value, source_name) tuples
        """
        result: dict[str, tuple[Any, str | None]] = {}

        for key in CONFIG_SCHEMA:
            value = self.get(key)
            source = self.get_source(key)
            if value is not None:
                result[key] = (value, source)

        return result

    # Azure DevOps configuration getters
    def get_azure_devops_pat(self) -> str | None:
        """Get the Azure DevOps Personal Access Token."""
        return self.get("azure_devops_pat")

    def get_azure_devops_org(self) -> str | None:
        """Get the Azure DevOps organization name."""
        return self.get("azure_devops_org")

    def get_azure_devops_project(self) -> str | None:
        """Get the Azure DevOps project name."""
        return self.get("azure_devops_project")

    # Legacy Linear configuration getters (for migration)
    def get_linear_api_key(self) -> str | None:
        """Get the Linear API key."""
        return self.get("linear_api_key")

    def get_linear_team_id(self) -> str | None:
        """Get the Linear team ID."""
        return self.get("linear_team_id")

    def get_linear_team_key(self) -> str | None:
        """Get the Linear team key."""
        return self.get("linear_team_key")

    def get_linear_project_id(self) -> str | None:
        """Get the Linear project ID."""
        return self.get("linear_project_id")

    # Common configuration getters
    def get_sync_mode(self) -> str:
        """Get the default sync mode."""
        return self.get("sync_mode", "push")

    def is_dry_run(self) -> bool:
        """Get the default dry-run setting."""
        return self.get("dry_run", False)


def _load_toml(path: Path) -> dict[str, Any]:
    """Load a TOML file and return its contents.

    Args:
        path: Path to the TOML file

    Returns:
        Dict with TOML contents

    Raises:
        Exception: If file cannot be read or parsed
    """
    with path.open("rb") as f:
        return tomllib.load(f)


def save_config(
    values: dict[str, Any],
    path: Path,
    merge: bool = True,
) -> None:
    """Save configuration values to a TOML file.

    Args:
        values: Configuration values to save
        path: Path to the config file
        merge: If True, merge with existing values; if False, overwrite
    """
    import contextlib

    import tomli_w

    existing: dict[str, Any] = {}

    if merge and path.exists():
        with contextlib.suppress(Exception):
            existing = _load_toml(path)

    # Merge values
    existing.update(values)

    # Ensure parent directory exists
    path.parent.mkdir(parents=True, exist_ok=True)

    # Write TOML file
    with path.open("wb") as f:
        tomli_w.dump(existing, f)


def get_config_paths() -> dict[str, Path | None]:
    """Get all configuration file paths.

    Returns:
        Dict with "global" and "project" paths
    """
    from .project import find_beads_root

    project_path: Path | None = None
    root = find_beads_root()
    if root:
        project_path = root / DEFAULT_PROJECT_CONFIG_FILE

    return {
        "global": DEFAULT_GLOBAL_CONFIG_FILE,
        "project": project_path,
    }


# Module-level cached config
_cached_config: Config | None = None


def get_config(reload: bool = False) -> Config:
    """Get the global configuration instance.

    Args:
        reload: If True, reload config from disk

    Returns:
        Config instance
    """
    global _cached_config

    if _cached_config is None or reload:
        _cached_config = Config.load()

    return _cached_config


def reset_config() -> None:
    """Reset the cached configuration (for testing)."""
    global _cached_config
    _cached_config = None
