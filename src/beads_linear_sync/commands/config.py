"""Config command: Manage beads-linear-sync configuration.

This command provides subcommands for managing configuration:
- config get KEY: Get a configuration value
- config set KEY VALUE: Set a configuration value
- config list: List all configuration values
- config path: Show configuration file paths
"""

from __future__ import annotations

import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path

from beads_linear_sync.config import (
    CONFIG_KEY_TO_ENV,
    CONFIG_SCHEMA,
    get_config,
    get_config_paths,
)

from .base import BaseCommand


class ConfigCommand(BaseCommand):
    """Manage beads-linear-sync configuration."""

    name = "config"
    help = "Manage configuration settings"
    description = """Manage beads-linear-sync configuration.

Configuration is loaded from multiple sources with priority:
  1. Environment variables (highest)
  2. Project config (.beads/linear_sync.toml)
  3. Global config (~/.config/beads-linear-sync/config.toml)

Subcommands:
  get KEY      - Get a configuration value
  set KEY VAL  - Set a configuration value
  list         - List all configuration values
  path         - Show configuration file paths
  keys         - List available configuration keys"""
    epilog = """Examples:
  # List all configuration
  beads-linear-sync config list

  # Get Linear API key (masked)
  beads-linear-sync config get linear_api_key

  # Set Linear team key in project config
  beads-linear-sync config set linear_team_key ENG

  # Set API key in global config
  beads-linear-sync config set linear_api_key YOUR_KEY --global

  # Show config file paths
  beads-linear-sync config path

  # List available configuration keys
  beads-linear-sync config keys"""

    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add config-specific arguments."""
        subparsers = parser.add_subparsers(
            title="config commands",
            dest="config_command",
            metavar="<action>",
        )

        # config get
        get_parser = subparsers.add_parser(
            "get",
            help="Get a configuration value",
        )
        get_parser.add_argument(
            "key",
            help="Configuration key to get",
        )

        # config set
        set_parser = subparsers.add_parser(
            "set",
            help="Set a configuration value",
        )
        set_parser.add_argument(
            "key",
            help="Configuration key to set",
        )
        set_parser.add_argument(
            "value",
            help="Value to set",
        )
        set_parser.add_argument(
            "--global",
            dest="use_global",
            action="store_true",
            help="Set in global config (~/.config/beads-linear-sync/config.toml)",
        )
        set_parser.add_argument(
            "--local",
            dest="use_local",
            action="store_true",
            help="Set in project config (.beads/linear_sync.toml)",
        )

        # config list
        subparsers.add_parser(
            "list",
            help="List all configuration values",
        )

        # config path
        subparsers.add_parser(
            "path",
            help="Show configuration file paths",
        )

        # config keys
        subparsers.add_parser(
            "keys",
            help="List available configuration keys",
        )

        parser.add_argument(
            "-v",
            "--verbose",
            action="store_true",
            help="Enable verbose output",
        )

    def run(self, args: Namespace) -> int:
        """Execute the config command.

        Args:
            args: Parsed command-line arguments

        Returns:
            Exit code (0 for success, 1 for error)
        """
        self.setup_logging(getattr(args, "verbose", False))

        config_cmd = getattr(args, "config_command", None)

        if config_cmd is None:
            # No subcommand - show help
            print("Usage: beads-linear-sync config <action> [args]")
            print("\nActions:")
            print("  get KEY       Get a configuration value")
            print("  set KEY VAL   Set a configuration value")
            print("  list          List all configuration values")
            print("  path          Show configuration file paths")
            print("  keys          List available configuration keys")
            return 0

        if config_cmd == "get":
            return self._cmd_get(args.key)
        elif config_cmd == "set":
            return self._cmd_set(
                args.key,
                args.value,
                use_global=args.use_global,
                use_local=args.use_local,
            )
        elif config_cmd == "list":
            return self._cmd_list()
        elif config_cmd == "path":
            return self._cmd_path()
        elif config_cmd == "keys":
            return self._cmd_keys()

        return 0

    def _cmd_get(self, key: str) -> int:
        """Get a configuration value.

        Args:
            key: Configuration key

        Returns:
            Exit code
        """
        if key not in CONFIG_SCHEMA:
            print(f"Unknown configuration key: {key}", file=sys.stderr)
            print(f"Available keys: {', '.join(sorted(CONFIG_SCHEMA.keys()))}", file=sys.stderr)
            return 1

        config = get_config()
        value = config.get(key)
        source = config.get_source(key)

        if value is None:
            print(f"{key}: (not set)")
        else:
            # Mask API keys for security
            if "api_key" in key and isinstance(value, str) and len(value) > 8:
                display_value = value[:4] + "..." + value[-4:]
            else:
                display_value = value
            print(f"{key}: {display_value} (from {source})")

        return 0

    def _cmd_set(
        self,
        key: str,
        value: str,
        use_global: bool = False,
        use_local: bool = False,
    ) -> int:
        """Set a configuration value.

        Args:
            key: Configuration key
            value: Value to set
            use_global: Write to global config
            use_local: Write to project config

        Returns:
            Exit code
        """
        if key not in CONFIG_SCHEMA:
            print(f"Unknown configuration key: {key}", file=sys.stderr)
            print(f"Available keys: {', '.join(sorted(CONFIG_SCHEMA.keys()))}", file=sys.stderr)
            return 1

        # Determine which config file to write to
        if use_global and use_local:
            print("Cannot use both --global and --local", file=sys.stderr)
            return 1

        paths = get_config_paths()

        if use_global:
            config_path = paths["global"]
        elif use_local:
            config_path = paths["project"]
            if config_path is None:
                print("Not in a Beads project. Cannot use --local.", file=sys.stderr)
                return 1
        else:
            # Default to project config if in a project, otherwise global
            config_path = paths["project"] or paths["global"]

        if config_path is None:
            print("Could not determine config file path", file=sys.stderr)
            return 1

        # Convert value to appropriate type
        expected_type = CONFIG_SCHEMA[key]
        typed_value: bool | str = (
            value.lower() in ("true", "1", "yes") if expected_type is bool else value
        )

        # Write to config file
        try:
            self._write_config({key: typed_value}, config_path)
            print(f"Set {key} in {config_path}")
            return 0
        except Exception as e:
            print(f"Failed to write config: {e}", file=sys.stderr)
            return 1

    def _write_config(self, values: dict[str, object], path: Path) -> None:
        """Write configuration values to a TOML file.

        Args:
            values: Values to write
            path: Config file path
        """
        import tomllib

        # Read existing config
        existing: dict[str, object] = {}
        if path.exists():
            with path.open("rb") as f:
                existing = tomllib.load(f)

        # Merge values
        existing.update(values)

        # Ensure parent directory exists
        path.parent.mkdir(parents=True, exist_ok=True)

        # Write TOML manually (since tomli_w may not be installed)
        with path.open("w", encoding="utf-8") as f:
            for k, v in existing.items():
                if isinstance(v, bool):
                    f.write(f'{k} = {"true" if v else "false"}\n')
                elif isinstance(v, str):
                    # Escape the string properly
                    escaped = v.replace("\\", "\\\\").replace('"', '\\"')
                    f.write(f'{k} = "{escaped}"\n')
                elif isinstance(v, int):
                    f.write(f"{k} = {v}\n")
                else:
                    f.write(f'{k} = "{v}"\n')

    def _cmd_list(self) -> int:
        """List all configuration values.

        Returns:
            Exit code
        """
        config = get_config()
        all_values = config.get_all()

        if not all_values:
            print("No configuration values set")
            print("\nTo set a value:")
            print("  beads-linear-sync config set KEY VALUE")
            return 0

        print("Configuration values:")
        print("=" * 60)

        for key in sorted(CONFIG_SCHEMA.keys()):
            if key in all_values:
                value, source = all_values[key]
                # Mask API keys
                if "api_key" in key and isinstance(value, str) and len(value) > 8:
                    display_value = value[:4] + "..." + value[-4:]
                else:
                    display_value = value
                print(f"  {key}: {display_value}")
                print(f"    source: {source}")
            else:
                env_var = CONFIG_KEY_TO_ENV.get(key, "")
                print(f"  {key}: (not set)")
                if env_var:
                    print(f"    env var: {env_var}")

        print("=" * 60)
        return 0

    def _cmd_path(self) -> int:
        """Show configuration file paths.

        Returns:
            Exit code
        """
        paths = get_config_paths()

        print("Configuration file paths:")
        print("=" * 60)

        # Global config
        global_path = paths["global"]
        if global_path:
            exists = global_path.exists()
            status = "exists" if exists else "not created"
            print(f"  Global:  {global_path} ({status})")

        # Project config
        project_path = paths["project"]
        if project_path:
            exists = project_path.exists()
            status = "exists" if exists else "not created"
            print(f"  Project: {project_path} ({status})")
        else:
            print("  Project: (not in a Beads project)")

        print("=" * 60)
        print("\nPriority: environment > project > global")
        return 0

    def _cmd_keys(self) -> int:
        """List available configuration keys.

        Returns:
            Exit code
        """
        print("Available configuration keys:")
        print("=" * 60)

        for key in sorted(CONFIG_SCHEMA.keys()):
            env_var = CONFIG_KEY_TO_ENV.get(key, "")
            key_type = CONFIG_SCHEMA[key].__name__
            print(f"  {key} ({key_type})")
            if env_var:
                print(f"    env var: {env_var}")

        print("=" * 60)
        return 0
