"""CLI entry point for beads-linear-sync."""

import argparse
import sys
from pathlib import Path

from beads_linear_sync.beads_store import BeadsStore
from beads_linear_sync.exceptions import BeadsError, ConfigurationError, LinearSyncError
from beads_linear_sync.linear_client import LinearAPIError
from beads_linear_sync.logger import setup_logger
from beads_linear_sync.sync_engine import create_sync_engine


def create_parser() -> argparse.ArgumentParser:
    """
    Create and configure the argument parser.

    Returns:
        Configured ArgumentParser instance.
    """
    parser = argparse.ArgumentParser(
        prog="beads-linear-sync",
        description="Sync Beads issues with Linear project tracker",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # One-way push from Beads to Linear
  beads-linear-sync --mode push

  # Two-way sync (pull from Linear, then push from Beads)
  beads-linear-sync --mode pull-push

  # Dry-run to see what would be synced
  beads-linear-sync --mode push --dry-run

  # Custom paths
  beads-linear-sync --mode push --beads-jsonl .beads/issues.jsonl --state-file .beads/sync_state.json
        """,
    )

    parser.add_argument(
        "--mode",
        required=True,
        choices=["push", "pull-push"],
        help=(
            "Sync mode: 'push' for one-way Beads -> Linear sync, "
            "'pull-push' for two-way sync (fetch Linear changes first, then push Beads changes)"
        ),
    )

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
        help="Show what would be synced without making any actual changes to Linear or Beads",
    )

    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose output for debugging and detailed sync information",
    )

    return parser


def main() -> int:
    """
    Main entry point for the CLI.

    Returns:
        Exit code (0 for success, 1 for error).
    """
    parser = create_parser()
    args = parser.parse_args()

    # Initialize logger with verbose mode if requested
    logger = setup_logger("beads_linear_sync", verbose=args.verbose)

    try:
        # Auto-detect beads-jsonl if not provided
        beads_jsonl = args.beads_jsonl
        if beads_jsonl is None:
            logger.debug("Auto-detecting Beads JSONL path from metadata")
            detected_path = BeadsStore.detect_jsonl_path()
            if detected_path is None:
                raise ConfigurationError(
                    "Could not auto-detect Beads JSONL path. "
                    "Please specify --beads-jsonl explicitly."
                )
            beads_jsonl = detected_path
            logger.debug(f"Detected Beads JSONL path: {beads_jsonl}")

        # Validate that beads-jsonl exists
        if not beads_jsonl.exists():
            raise BeadsError(f"Beads JSONL file not found: {beads_jsonl}")

        # Log parsed configuration
        logger.info("Beads <-> Linear Sync")
        logger.info("=" * 50)
        logger.info(f"Mode:            {args.mode}")
        logger.info(f"Beads JSONL:     {beads_jsonl}")
        logger.info(f"State file:      {args.state_file}")
        logger.info(f"Dry-run:         {args.dry_run}")
        logger.info(f"Verbose:         {args.verbose}")
        logger.info("=" * 50)

        if args.dry_run:
            logger.info("\n[DRY-RUN MODE] No changes will be made")

        # Create sync engine
        sync_engine = create_sync_engine(
            beads_jsonl=beads_jsonl,
            state_file=args.state_file,
            dry_run=args.dry_run,
        )

        # Execute sync based on mode
        if args.mode == "push":
            logger.info("\nStarting push sync (Beads → Linear)...")
            result = sync_engine.push()
            logger.info(f"\nSync complete: {result.summary()}")

            # Report failures
            if result.failed:
                logger.warning("\nFailed issues:")
                for beads_id, error in result.failed:
                    logger.warning(f"  - {beads_id}: {error}")
                return 1 if len(result.failed) == result.total_processed else 0

        elif args.mode == "pull-push":
            # Phase 2: Two-way sync (pull then push)
            logger.info("\nStarting two-way sync (Linear → Beads, then Beads → Linear)...")

            # First, pull changes from Linear
            logger.info("\n[1/2] Pulling changes from Linear...")
            pull_result = sync_engine.pull()
            logger.info(f"Pull complete: {pull_result.summary()}")

            # Report pull failures
            if pull_result.failed:
                logger.warning("\nFailed to pull:")
                for beads_id, error in pull_result.failed:
                    logger.warning(f"  - {beads_id}: {error}")

            # Then, push changes to Linear
            logger.info("\n[2/2] Pushing changes to Linear...")
            push_result = sync_engine.push()
            logger.info(f"Push complete: {push_result.summary()}")

            # Report push failures
            if push_result.failed:
                logger.warning("\nFailed to push:")
                for beads_id, error in push_result.failed:
                    logger.warning(f"  - {beads_id}: {error}")

            # Combined summary
            logger.info("\n" + "=" * 50)
            logger.info("Two-way sync complete")
            logger.info(f"  Pull:  {pull_result.summary()}")
            logger.info(f"  Push:  {push_result.summary()}")
            logger.info("=" * 50)

            # Return error code if any failures occurred
            total_failed = len(pull_result.failed) + len(push_result.failed)
            total_processed = pull_result.total_processed + push_result.total_processed
            return 1 if total_failed > 0 and total_failed == total_processed else 0

        return 0

    except ConfigurationError as e:
        logger.error(f"Configuration error: {e}")
        return 1
    except BeadsError as e:
        logger.error(f"Beads error: {e}")
        return 1
    except LinearAPIError as e:
        logger.error(f"Linear API error: {e}")
        return 1
    except LinearSyncError as e:
        logger.error(f"Sync error: {e}")
        return 1
    except Exception as e:
        logger.critical(f"Unexpected error: {e}", exc_info=args.verbose)
        return 1


if __name__ == "__main__":
    sys.exit(main())
