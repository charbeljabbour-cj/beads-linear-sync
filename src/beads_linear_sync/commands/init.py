"""Init command: Initialize beads-linear-sync in a project.

This command sets up the Claude Code hooks for automatic Linear sync:
- Creates .claude/hooks/ directory structure
- Installs the beads_linear_sync.sh hook script
- Configures .claude/settings.local.json for the Stop hook
- Validates the setup
"""

from __future__ import annotations

import json
import os
import stat
from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import Any, cast

from beads_linear_sync.exceptions import ConfigurationError
from beads_linear_sync.project import ProjectInfo, detect_project, find_beads_root
from beads_linear_sync.templates import SETTINGS_HOOK_ENTRY, get_hook_script, get_settings_json

from .base import BaseCommand


class InitCommand(BaseCommand):
    """Initialize beads-linear-sync in a project."""

    name = "init"
    help = "Initialize beads-linear-sync hooks in a Beads project"
    description = """Initialize beads-linear-sync in a Beads project.

Sets up Claude Code hooks for automatic Linear sync:
  - Creates .claude/hooks/ directory structure
  - Installs the sync hook script
  - Configures .claude/settings.local.json for the Stop hook

After initialization, sync will run automatically after each
Claude Code session."""
    epilog = """Examples:
  # Initialize in current directory
  beads-linear-sync init

  # Initialize with two-way sync mode
  beads-linear-sync init --mode sync

  # Check current setup without making changes
  beads-linear-sync init --check

  # Re-initialize (overwrite existing hooks)
  beads-linear-sync init --force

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
            help="Overwrite existing hook files",
        )

        parser.add_argument(
            "--check",
            action="store_true",
            help="Check if project is properly configured without making changes",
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

            # Initialize the project
            return self._initialize(project, args.mode, args.force)

        except ConfigurationError as e:
            self.logger.error(f"Configuration error: {e}")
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

        # Check .claude directory
        if project.claude_dir.is_dir():
            print(f"[OK] .claude directory: {project.claude_dir}")
        else:
            issues.append(".claude directory not found (run 'beads-linear-sync init')")

        # Check hooks directory
        if project.hooks_dir.is_dir():
            print(f"[OK] Hooks directory: {project.hooks_dir}")
        else:
            issues.append(".claude/hooks directory not found")

        # Check hook script
        hook_script = project.hooks_dir / "beads_linear_sync.sh"
        if hook_script.exists():
            print(f"[OK] Hook script: {hook_script}")
            # Check if executable
            if os.name != "nt" and not os.access(hook_script, os.X_OK):
                warnings.append("Hook script is not executable")
        else:
            issues.append("Hook script not found (run 'beads-linear-sync init')")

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
        else:
            issues.append("Settings file not found (run 'beads-linear-sync init')")

        # Check LINEAR_API_KEY
        if os.environ.get("LINEAR_API_KEY"):
            print("[OK] LINEAR_API_KEY environment variable is set")
        else:
            warnings.append("LINEAR_API_KEY environment variable not set")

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

    def _initialize(self, project: ProjectInfo, mode: str, force: bool) -> int:
        """Initialize the project with hook files.

        Args:
            project: Project information
            mode: Sync mode ('push' or 'sync')
            force: Whether to overwrite existing files

        Returns:
            Exit code (0 for success, 1 for error)
        """

        print(f"\nInitializing beads-linear-sync in {project.root}")
        print("=" * 50)

        # Check for existing configuration
        if project.has_linear_sync and not force:
            self.logger.warning(
                "Project already has beads-linear-sync configuration.\n"
                "Use --force to overwrite existing files."
            )
            print("\nRun 'beads-linear-sync init --check' to verify the setup.")
            return 1

        # Create .claude directory if needed
        if not project.claude_dir.exists():
            project.claude_dir.mkdir(parents=True)
            print(f"Created: {project.claude_dir}")

        # Create hooks directory if needed
        if not project.hooks_dir.exists():
            project.hooks_dir.mkdir(parents=True)
            print(f"Created: {project.hooks_dir}")

        # Write hook script
        hook_script = project.hooks_dir / "beads_linear_sync.sh"
        hook_content = get_hook_script(mode)

        with hook_script.open("w", encoding="utf-8", newline="\n") as f:
            f.write(hook_content)

        # Make executable on Unix
        if os.name != "nt":
            hook_script.chmod(hook_script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        print(f"Created: {hook_script}")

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
            print(f"Updated: {settings_file}")
        else:
            # Create new settings file
            with settings_file.open("w", encoding="utf-8") as f:
                f.write(get_settings_json())
            print(f"Created: {settings_file}")

        print("=" * 50)
        print(f"\nbeads-linear-sync initialized with '{mode}' mode.")
        print("\nNext steps:")
        print("  1. Set LINEAR_API_KEY environment variable")
        print("  2. Optionally set LINEAR_TEAM_ID or LINEAR_TEAM_KEY")
        print("  3. Run 'beads-linear-sync status' to verify setup")
        print("  4. Run 'beads-linear-sync push' to sync issues to Linear")

        return 0
