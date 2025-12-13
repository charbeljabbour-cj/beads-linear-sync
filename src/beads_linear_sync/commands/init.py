"""Init command: Initialize beads-linear-sync in a project.

This command provides an interactive setup wizard that:
- Prompts for Linear API key and verifies it
- Shows available Linear teams and lets user select one
- Optionally shows projects and lets user select one
- Saves configuration to .beads/linear_sync.toml
- Sets up Claude Code hooks for automatic sync
"""

from __future__ import annotations

import getpass
import json
import os
import stat
from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import Any, cast

from beads_linear_sync.config import DEFAULT_PROJECT_CONFIG_FILE, save_config
from beads_linear_sync.exceptions import ConfigurationError
from beads_linear_sync.linear_client import LinearAPIError, LinearClient
from beads_linear_sync.project import ProjectInfo, detect_project, find_beads_root
from beads_linear_sync.templates import SETTINGS_HOOK_ENTRY, get_hook_script, get_settings_json

from .base import BaseCommand


class InitCommand(BaseCommand):
    """Initialize beads-linear-sync in a project."""

    name = "init"
    help = "Initialize beads-linear-sync with interactive setup"
    description = """Initialize beads-linear-sync in a Beads project.

Interactive setup wizard that:
  - Prompts for your Linear API key and verifies it works
  - Shows your Linear teams and lets you select one
  - Optionally assigns issues to a specific project
  - Saves configuration to .beads/linear_sync.toml
  - Sets up Claude Code hooks for automatic sync

The configuration is stored per-project, avoiding conflicts with
your project's own .env file."""
    epilog = """Examples:
  # Interactive setup (recommended)
  beads-linear-sync init

  # Check current setup without making changes
  beads-linear-sync init --check

  # Re-initialize (reconfigure)
  beads-linear-sync init --force

  # Skip hooks installation (config only)
  beads-linear-sync init --no-hooks

  # Initialize in a specific directory
  beads-linear-sync init --path /path/to/project"""

    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add init-specific arguments."""
        parser.add_argument(
            "--path",
            type=Path,
            default=None,
            help="Path to project root (defaults to current directory)",
        )

        parser.add_argument(
            "--mode",
            choices=["push", "sync"],
            default="push",
            help="Sync mode: 'push' (one-way) or 'sync' (two-way). Default: push",
        )

        parser.add_argument(
            "--force",
            action="store_true",
            help="Overwrite existing configuration",
        )

        parser.add_argument(
            "--check",
            action="store_true",
            help="Check if project is properly configured without making changes",
        )

        parser.add_argument(
            "--no-hooks",
            action="store_true",
            help="Skip Claude Code hooks installation (config only)",
        )

        parser.add_argument(
            "-v",
            "--verbose",
            action="store_true",
            help="Enable verbose output",
        )

    def run(self, args: Namespace) -> int:
        """Execute the init command.

        Args:
            args: Parsed command-line arguments

        Returns:
            Exit code (0 for success, 1 for error)
        """
        self.setup_logging(args.verbose)
        start_path = args.path or Path.cwd()

        try:
            # Find or validate the Beads project
            project_root = find_beads_root(start_path)

            if project_root is None:
                # Check if .beads exists in the specified path directly
                if (start_path / ".beads").is_dir():
                    project_root = start_path
                else:
                    self.logger.error(
                        f"No .beads directory found in {start_path} or its parents.\n"
                        "This command must be run in a Beads project (a directory with .beads/)."
                    )
                    return 1

            project = detect_project(project_root)
            if project is None:
                self.logger.error("Failed to detect project configuration")
                return 1

            # Check mode
            if args.check:
                return self._check_setup(project)

            # Check for existing configuration
            config_path = project.root / DEFAULT_PROJECT_CONFIG_FILE
            if config_path.exists() and not args.force:
                print(f"\nConfiguration already exists: {config_path}")
                print("Use --force to reconfigure, or --check to verify setup.")
                return 1

            # Run interactive setup
            return self._interactive_setup(project, args.mode, not args.no_hooks)

        except ConfigurationError as e:
            self.logger.error(f"Configuration error: {e}")
            return 1
        except KeyboardInterrupt:
            print("\n\nSetup cancelled.")
            return 1
        except Exception as e:
            self.logger.critical(f"Unexpected error: {e}", exc_info=args.verbose)
            return 1

    def _check_setup(self, project: ProjectInfo) -> int:
        """Check if the project is properly configured.

        Args:
            project: Project information

        Returns:
            Exit code (0 if configured, 1 if not)
        """

        print(f"\nProject: {project.root}")
        print("=" * 50)

        issues: list[str] = []
        warnings: list[str] = []

        # Check .beads directory
        if project.beads_dir.is_dir():
            print(f"[OK] .beads directory: {project.beads_dir}")
        else:
            issues.append(".beads directory not found")

        # Check issues.jsonl
        if project.jsonl_path and project.jsonl_path.exists():
            print(f"[OK] Issues file: {project.jsonl_path}")
        elif project.jsonl_path:
            warnings.append(f"Issues file not found: {project.jsonl_path}")
        else:
            warnings.append("Could not detect issues.jsonl path")

        # Check project config (linear_sync.toml)
        config_path = project.root / DEFAULT_PROJECT_CONFIG_FILE
        if config_path.exists():
            print(f"[OK] Config file: {config_path}")
            # Try to load and validate
            try:
                import tomllib

                with config_path.open("rb") as f:
                    config = tomllib.load(f)
                if config.get("linear_api_key"):
                    print("[OK] Linear API key configured")
                else:
                    warnings.append("Linear API key not set in config")
                if config.get("linear_team_id") or config.get("linear_team_key"):
                    print("[OK] Linear team configured")
                else:
                    warnings.append("Linear team not configured")
                if config.get("linear_project_id"):
                    print(f"[OK] Linear project: {config.get('linear_project_id')}")
            except Exception as e:
                warnings.append(f"Could not read config file: {e}")
        else:
            issues.append(f"Config file not found: {config_path}")
            issues.append("Run 'beads-linear-sync init' to configure")

        # Check .claude directory
        if project.claude_dir.is_dir():
            print(f"[OK] .claude directory: {project.claude_dir}")
        else:
            warnings.append(".claude directory not found (hooks not installed)")

        # Check hooks directory
        if project.hooks_dir.is_dir():
            print(f"[OK] Hooks directory: {project.hooks_dir}")

            # Check hook script
            hook_script = project.hooks_dir / "beads_linear_sync.sh"
            if hook_script.exists():
                print(f"[OK] Hook script: {hook_script}")
                # Check if executable
                if os.name != "nt" and not os.access(hook_script, os.X_OK):
                    warnings.append("Hook script is not executable")
            else:
                warnings.append("Hook script not found")
        else:
            warnings.append(".claude/hooks directory not found")

        # Check settings file
        settings_file = project.claude_dir / "settings.local.json"
        if settings_file.exists():
            print(f"[OK] Settings file: {settings_file}")
            # Validate settings content
            try:
                with settings_file.open("r", encoding="utf-8") as f:
                    settings = json.load(f)
                    if "hooks" in settings and "Stop" in settings.get("hooks", {}):
                        print("[OK] Stop hook configured")
                    else:
                        warnings.append("Stop hook not configured in settings")
            except (json.JSONDecodeError, OSError) as e:
                warnings.append(f"Could not read settings file: {e}")

        # Check for legacy .env configuration (potential conflict)
        env_file = project.root / ".env"
        if env_file.exists():
            try:
                content = env_file.read_text()
                if "LINEAR_API_KEY" in content:
                    warnings.append(
                        ".env file contains LINEAR_API_KEY (may conflict with project config)"
                    )
            except Exception:
                pass

        print("=" * 50)

        # Report issues and warnings
        if warnings:
            print("\nWarnings:")
            for w in warnings:
                print(f"  - {w}")

        if issues:
            print("\nIssues:")
            for i in issues:
                print(f"  - {i}")
            print("\nProject is NOT properly configured.")
            return 1

        print("\nProject is properly configured for beads-linear-sync.")
        return 0

    def _interactive_setup(self, project: ProjectInfo, mode: str, install_hooks: bool) -> int:
        """Run interactive setup wizard.

        Args:
            project: Project information
            mode: Sync mode ('push' or 'sync')
            install_hooks: Whether to install Claude Code hooks

        Returns:
            Exit code (0 for success, 1 for error)
        """

        print("\n" + "=" * 60)
        print("  Beads-Linear-Sync Interactive Setup")
        print("=" * 60)
        print(f"\nProject: {project.root}")
        print("\nThis wizard will configure your Linear integration.")
        print("Configuration will be saved to: .beads/linear_sync.toml\n")

        # Step 1: Get and verify API key (with retry)
        print("-" * 40)
        print("Step 1: Linear API Key")
        print("-" * 40)
        print("\nGet your API key from: Linear -> Settings -> API -> Personal API keys")
        print("(Input is hidden for security)")
        print("Press Ctrl+C or enter empty key to cancel.\n")

        client = None
        while True:
            api_key = self._prompt_api_key()
            if not api_key:
                print("\nSetup cancelled.")
                return 1

            # Verify API key
            print("\nVerifying API key...")
            try:
                # Create client with explicit API key (bypass config)
                client = LinearClient(api_key=api_key, use_config=False)
                viewer = client.verify_api_key()
                print(f"  Authenticated as: {viewer['name']} ({viewer['email']})")
                break  # Success - exit loop
            except LinearAPIError as e:
                print(f"\n  ERROR: Invalid API key - {e}")
                print("  Please try again (or press Enter to cancel).\n")

        # Step 2: Select team
        print("\n" + "-" * 40)
        print("Step 2: Select Linear Team")
        print("-" * 40)

        teams = client.get_teams()
        if not teams:
            print("\n  ERROR: No teams found. Make sure you have access to at least one team.")
            client.close()
            return 1

        print("\nAvailable teams:\n")
        for i, team in enumerate(teams, 1):
            print(f"  [{i}] {team['name']} ({team['key']})")

        team_choice = self._prompt_choice("Select team", len(teams))
        if team_choice is None:
            print("\nTeam selection is required. Setup cancelled.")
            client.close()
            return 1

        selected_team = teams[team_choice - 1]
        print(f"\n  Selected: {selected_team['name']} ({selected_team['key']})")

        # Step 3: Optionally select project
        print("\n" + "-" * 40)
        print("Step 3: Select Linear Project (Optional)")
        print("-" * 40)

        projects = client.get_projects(selected_team["id"])
        selected_project_id: str | None = None

        if projects:
            print("\nAvailable projects:\n")
            print("  [0] No project (sync to team backlog)")
            for i, proj in enumerate(projects, 1):
                print(f"  [{i}] {proj['name']}")

            project_choice = self._prompt_choice(
                "Select project (0 for none)", len(projects), allow_zero=True
            )

            if project_choice and project_choice > 0:
                selected_project = projects[project_choice - 1]
                selected_project_id = selected_project["id"]
                print(f"\n  Selected: {selected_project['name']}")
            else:
                print("\n  Selected: No project (team backlog)")
        else:
            print("\nNo active projects found in this team.")
            print("Issues will be synced to the team backlog.")

        client.close()

        # Step 4: Save configuration
        print("\n" + "-" * 40)
        print("Step 4: Save Configuration")
        print("-" * 40)

        config_values: dict[str, Any] = {
            "linear_api_key": api_key,
            "linear_team_id": selected_team["id"],
            "linear_team_key": selected_team["key"],
            "sync_mode": mode,
        }

        if selected_project_id:
            config_values["linear_project_id"] = selected_project_id

        config_path = project.root / DEFAULT_PROJECT_CONFIG_FILE
        save_config(config_values, config_path, merge=False)
        print(f"\n  Saved: {config_path}")

        # Add to .gitignore if not already there
        self._update_gitignore(project.root / ".beads")

        # Step 5: Install hooks (optional)
        if install_hooks:
            print("\n" + "-" * 40)
            print("Step 5: Install Claude Code Hooks")
            print("-" * 40)

            self._install_hooks(project, mode)

        # Summary
        print("\n" + "=" * 60)
        print("  Setup Complete!")
        print("=" * 60)
        print(f"""
Configuration:
  Team:    {selected_team["name"]} ({selected_team["key"]})
  Project: {selected_project_id or "None (team backlog)"}
  Mode:    {mode}
  Config:  {config_path}

Next steps:
  1. Run 'bls status' to verify setup
  2. Run 'bls push --dry-run' to preview sync
  3. Run 'bls push' to sync issues to Linear
""")

        return 0

    def _prompt_api_key(self) -> str | None:
        """Prompt for API key with hidden input.

        Returns:
            API key or None if cancelled
        """
        try:
            # Try getpass for hidden input
            api_key = getpass.getpass("Enter Linear API key: ")
            return api_key.strip() if api_key else None
        except (EOFError, KeyboardInterrupt):
            return None

    def _prompt_choice(self, prompt: str, max_value: int, allow_zero: bool = False) -> int | None:
        """Prompt for a numeric choice.

        Args:
            prompt: Prompt text
            max_value: Maximum valid value
            allow_zero: Whether 0 is a valid choice

        Returns:
            Selected number or None if cancelled
        """
        min_value = 0 if allow_zero else 1

        while True:
            try:
                value = input(f"\n{prompt} [{min_value}-{max_value}]: ").strip()
                if not value:
                    return None
                choice = int(value)
                if min_value <= choice <= max_value:
                    return choice
                print(f"  Please enter a number between {min_value} and {max_value}")
            except ValueError:
                print("  Please enter a valid number")
            except (EOFError, KeyboardInterrupt):
                return None

    def _update_gitignore(self, beads_dir: Path) -> None:
        """Ensure linear_sync.toml is in .gitignore (contains API key).

        Args:
            beads_dir: Path to .beads directory
        """
        gitignore_path = beads_dir / ".gitignore"
        entry = "linear_sync.toml"

        # Check if already ignored
        if gitignore_path.exists():
            content = gitignore_path.read_text()
            if entry in content:
                return
            # Append
            with gitignore_path.open("a") as f:
                f.write(f"\n# Contains API key - do not commit\n{entry}\n")
        else:
            # Create new
            gitignore_path.write_text(f"# Contains API key - do not commit\n{entry}\n")

        print(f"  Updated: {gitignore_path}")

    def _install_hooks(self, project: ProjectInfo, mode: str) -> None:
        """Install Claude Code hooks.

        Args:
            project: Project information
            mode: Sync mode ('push' or 'sync')
        """

        # Create .claude directory if needed
        if not project.claude_dir.exists():
            project.claude_dir.mkdir(parents=True)
            print(f"  Created: {project.claude_dir}")

        # Create hooks directory if needed
        if not project.hooks_dir.exists():
            project.hooks_dir.mkdir(parents=True)
            print(f"  Created: {project.hooks_dir}")

        # Write hook script
        hook_script = project.hooks_dir / "beads_linear_sync.sh"
        hook_content = get_hook_script(mode)

        with hook_script.open("w", encoding="utf-8", newline="\n") as f:
            f.write(hook_content)

        # Make executable on Unix
        if os.name != "nt":
            hook_script.chmod(
                hook_script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
            )

        print(f"  Created: {hook_script}")

        # Handle settings file
        settings_file = project.claude_dir / "settings.local.json"

        if settings_file.exists():
            # Merge with existing settings
            try:
                with settings_file.open("r", encoding="utf-8") as f:
                    settings: dict[str, Any] = json.load(f)
            except (json.JSONDecodeError, OSError):
                settings = {}

            # Add our hook to Stop hooks
            if "hooks" not in settings:
                settings["hooks"] = {}
            if "Stop" not in settings["hooks"]:
                settings["hooks"]["Stop"] = []

            # Check if our hook is already there
            hook_exists = False
            stop_hooks = cast(list[dict[str, str]], settings["hooks"]["Stop"])
            for hook in stop_hooks:
                if "beads_linear_sync" in hook.get("command", ""):
                    hook_exists = True
                    break

            if not hook_exists:
                settings["hooks"]["Stop"].append(SETTINGS_HOOK_ENTRY)

            with settings_file.open("w", encoding="utf-8") as f:
                json.dump(settings, f, indent=2)
            print(f"  Updated: {settings_file}")
        else:
            # Create new settings file
            with settings_file.open("w", encoding="utf-8") as f:
                f.write(get_settings_json())
            print(f"  Created: {settings_file}")
