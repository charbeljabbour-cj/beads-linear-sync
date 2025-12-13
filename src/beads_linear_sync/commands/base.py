"""Base command class for beads-linear-sync CLI commands.

This module provides the abstract base class and shared utilities
for all CLI subcommands.
"""

from abc import ABC, abstractmethod
from argparse import ArgumentParser, Namespace
from dataclasses import dataclass
from pathlib import Path

from beads_linear_sync.beads_store import BeadsStore
from beads_linear_sync.exceptions import BeadsError, ConfigurationError
from beads_linear_sync.logger import get_logger, setup_logger
from beads_linear_sync.sync_engine import SyncEngine, create_sync_engine


@dataclass
class CommandContext:
    """Shared context for command execution.

    Attributes:
        beads_jsonl: Path to Beads JSONL file (None for auto-detect)
        state_file: Path to sync state file
        dry_run: If True, don't make actual changes
        verbose: Enable verbose logging
    """

    beads_jsonl: Path | None = None
    state_file: Path = Path(".beads/linear_sync_state.json")
    dry_run: bool = False
    verbose: bool = False
    force: bool = False


class BaseCommand(ABC):
    """Abstract base class for CLI commands.

    Subclasses must implement:
    - name: Command name (used as subcommand)
    - help: Short help text for the command
    - add_arguments(): Add command-specific arguments
    - run(): Execute the command

    Subclasses may optionally define:
    - description: Longer description shown in subcommand help
    - epilog: Examples shown at the bottom of subcommand help
    """

    name: str
    help: str
    description: str = ""
    epilog: str = ""

    def __init__(self) -> None:
        """Initialize the command."""
        self.logger = get_logger(f"beads_linear_sync.commands.{self.name}")

    @abstractmethod
    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add command-specific arguments to the parser.

        Args:
            parser: ArgumentParser to add arguments to
        """
        pass

    @abstractmethod
    def run(self, args: Namespace) -> int:
        """Execute the command.

        Args:
            args: Parsed command-line arguments

        Returns:
            Exit code (0 for success, non-zero for error)
        """
        pass

    def create_context(self, args: Namespace) -> CommandContext:
        """Create a CommandContext from parsed arguments.

        Args:
            args: Parsed command-line arguments

        Returns:
            CommandContext with values from args
        """
        return CommandContext(
            beads_jsonl=getattr(args, "beads_jsonl", None),
            state_file=getattr(args, "state_file", Path(".beads/linear_sync_state.json")),
            dry_run=getattr(args, "dry_run", False),
            verbose=getattr(args, "verbose", False),
            force=getattr(args, "force", False),
        )

    def setup_logging(self, verbose: bool) -> None:
        """Configure logging for the command.

        Args:
            verbose: Enable verbose (DEBUG) logging
        """
        setup_logger("beads_linear_sync", verbose=verbose)
        self.logger = get_logger(f"beads_linear_sync.commands.{self.name}")

    def resolve_beads_path(self, beads_jsonl: Path | None) -> Path:
        """Resolve the Beads JSONL path, auto-detecting if needed.

        Args:
            beads_jsonl: Explicit path or None for auto-detection

        Returns:
            Resolved path to Beads JSONL file

        Raises:
            ConfigurationError: If path cannot be resolved
            BeadsError: If resolved path doesn't exist
        """
        if beads_jsonl is not None:
            if not beads_jsonl.exists():
                raise BeadsError(f"Beads JSONL file not found: {beads_jsonl}")
            return beads_jsonl

        self.logger.debug("Auto-detecting Beads JSONL path from metadata")
        detected_path = BeadsStore.detect_jsonl_path()

        if detected_path is None:
            raise ConfigurationError(
                "Could not auto-detect Beads JSONL path. "
                "Please specify --beads-jsonl explicitly or run from a directory with .beads/"
            )

        self.logger.debug(f"Detected Beads JSONL path: {detected_path}")
        return detected_path

    def create_sync_engine(self, ctx: CommandContext) -> SyncEngine:
        """Create a configured SyncEngine from context.

        Args:
            ctx: Command context with configuration

        Returns:
            Configured SyncEngine instance
        """
        beads_jsonl = self.resolve_beads_path(ctx.beads_jsonl)

        return create_sync_engine(
            beads_jsonl=beads_jsonl,
            state_file=ctx.state_file,
            dry_run=ctx.dry_run,
            force=ctx.force,
        )

    def print_header(self, title: str, ctx: CommandContext) -> None:
        """Print a formatted header with configuration info.

        Args:
            title: Title for the header
            ctx: Command context
        """
        beads_path = ctx.beads_jsonl or "(auto-detect)"
        self.logger.info(title)
        self.logger.info("=" * 50)
        self.logger.info(f"Beads JSONL:     {beads_path}")
        self.logger.info(f"State file:      {ctx.state_file}")
        self.logger.info(f"Dry-run:         {ctx.dry_run}")
        self.logger.info(f"Verbose:         {ctx.verbose}")
        self.logger.info("=" * 50)

        if ctx.dry_run:
            self.logger.info("\n[DRY-RUN MODE] No changes will be made")


def add_common_arguments(parser: ArgumentParser) -> None:
    """Add common arguments shared by multiple commands.

    Args:
        parser: ArgumentParser to add arguments to
    """
    parser.add_argument(
        "--beads-jsonl",
        type=Path,
        default=None,
        help=(
            "Path to Beads issues.jsonl file. "
            "If not specified, auto-detects from .beads/metadata.json"
        ),
    )

    parser.add_argument(
        "--state-file",
        type=Path,
        default=Path(".beads/linear_sync_state.json"),
        help=(
            "Path to sync state file that tracks last sync timestamps and hashes "
            "(default: .beads/linear_sync_state.json)"
        ),
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be synced without making any actual changes",
    )

    parser.add_argument(
        "--force",
        action="store_true",
        help="Force sync even if no changes detected (useful to re-write external_ref)",
    )

    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose output for debugging",
    )
