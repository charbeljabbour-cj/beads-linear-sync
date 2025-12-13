"""CLI entry point for beads-linear-sync.

This module provides the main CLI dispatcher with subcommand support:
- push: One-way sync from Beads to Linear
- pull: One-way sync from Linear to Beads
- sync: Two-way sync (pull then push)
- status: Show sync status and statistics

Backward compatibility: The legacy --mode flag is supported for transition.
"""

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

# Auto-load .env file from current directory or project root
load_dotenv()  # Loads .env from current directory
load_dotenv(Path.cwd() / ".beads" / ".env")  # Also check .beads/.env

from beads_linear_sync import __version__  # noqa: E402
from beads_linear_sync.commands import (  # noqa: E402
    ConfigCommand,
    InitCommand,
    PullCommand,
    PushCommand,
    StatusCommand,
    SyncCommand,
)


def create_parser() -> argparse.ArgumentParser:
    """Create and configure the argument parser with subcommands.

    Returns:
        Configured ArgumentParser instance.
    """
    parser = argparse.ArgumentParser(
        prog="beads-linear-sync",
        description="Sync Beads issues with Linear project tracker",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Push Beads issues to Linear
  beads-linear-sync push

  # Pull Linear issues to Beads
  beads-linear-sync pull

  # Two-way sync (pull then push)
  beads-linear-sync sync

  # Check sync status
  beads-linear-sync status

  # Dry-run to see what would be synced
  beads-linear-sync push --dry-run

  # Custom paths
  beads-linear-sync push --beads-jsonl .beads/issues.jsonl

Legacy mode (deprecated):
  beads-linear-sync --mode push
  beads-linear-sync --mode pull-push
        """,
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    # Legacy --mode flag for backward compatibility
    parser.add_argument(
        "--mode",
        choices=["push", "pull-push"],
        help=argparse.SUPPRESS,  # Hidden from help, but still works
    )

    # Subcommands
    subparsers = parser.add_subparsers(
        title="commands",
        dest="command",
        metavar="<command>",
    )

    # Register each command
    commands = [
        PushCommand(),
        PullCommand(),
        SyncCommand(),
        StatusCommand(),
        InitCommand(),
        ConfigCommand(),
    ]

    for cmd in commands:
        subparser = subparsers.add_parser(
            cmd.name,
            help=cmd.help,
            description=cmd.description or cmd.help,
            epilog=cmd.epilog,
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        cmd.add_arguments(subparser)
        subparser.set_defaults(cmd_instance=cmd)

    return parser


def handle_legacy_mode(args: argparse.Namespace) -> int:
    """Handle legacy --mode flag for backward compatibility.

    Args:
        args: Parsed arguments with --mode flag

    Returns:
        Exit code from the command
    """
    import warnings

    warnings.warn(
        "The --mode flag is deprecated. Use subcommands instead: "
        "'beads-linear-sync push' or 'beads-linear-sync sync'",
        DeprecationWarning,
        stacklevel=2,
    )

    # Map legacy modes to commands
    mode_to_command = {
        "push": PushCommand(),
        "pull-push": SyncCommand(),
    }

    cmd = mode_to_command.get(args.mode)
    if not cmd:
        print(f"Error: Unknown mode '{args.mode}'", file=sys.stderr)
        return 1

    # Build new args from remaining sys.argv
    # Extract common arguments that might be present
    legacy_args = argparse.Namespace()
    legacy_args.beads_jsonl = getattr(args, "beads_jsonl", None)
    legacy_args.state_file = getattr(args, "state_file", Path(".beads/linear_sync_state.json"))
    legacy_args.dry_run = getattr(args, "dry_run", False)
    legacy_args.verbose = getattr(args, "verbose", False)

    # Re-parse with command-specific parser to get all arguments
    cmd_parser = argparse.ArgumentParser()
    cmd.add_arguments(cmd_parser)

    # Filter sys.argv to remove --mode and its value
    filtered_argv: list[str] = []
    skip_next = False
    for arg in sys.argv[1:]:
        if skip_next:
            skip_next = False
            continue
        if arg == "--mode":
            skip_next = True
            continue
        if arg.startswith("--mode="):
            continue
        filtered_argv.append(arg)

    try:
        new_args = cmd_parser.parse_args(filtered_argv)
    except SystemExit:
        return 1

    return cmd.run(new_args)


def main() -> int:
    """Main entry point for the CLI.

    Returns:
        Exit code (0 for success, 1 for error).
    """
    parser = create_parser()

    # Handle case where no arguments provided
    if len(sys.argv) == 1:
        parser.print_help()
        return 0

    # First, check for legacy --mode flag
    # We need to do a partial parse to detect it
    for arg in sys.argv[1:]:
        if arg.startswith("--mode"):
            # Legacy mode detected - do full parse with legacy support
            # Add legacy arguments to parser temporarily
            parser.add_argument("--beads-jsonl", type=Path, default=None)
            parser.add_argument(
                "--state-file", type=Path, default=Path(".beads/linear_sync_state.json")
            )
            parser.add_argument("--dry-run", action="store_true")
            parser.add_argument("-v", "--verbose", action="store_true")

            args = parser.parse_args()
            return handle_legacy_mode(args)

    # Normal subcommand parsing
    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return 0

    # Execute the command
    cmd = args.cmd_instance
    return cmd.run(args)


if __name__ == "__main__":
    sys.exit(main())
