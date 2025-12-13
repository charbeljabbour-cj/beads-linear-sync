"""Pull command: One-way sync from Linear to Beads.

This command pulls changes from Linear to local Beads:
- Fetches Linear issues updated since last sync
- Updates corresponding Beads issues when Linear is newer
- Uses timestamp-based conflict resolution (last writer wins)
"""

from argparse import ArgumentParser, Namespace

from beads_linear_sync.exceptions import BeadsError, ConfigurationError, LinearSyncError
from beads_linear_sync.linear_client import LinearAPIError

from .base import BaseCommand, add_common_arguments


class PullCommand(BaseCommand):
    """Pull Linear issues to Beads."""

    name = "pull"
    help = "Pull Linear issues to Beads (one-way sync)"
    description = """Pull changes from Linear to local Beads (one-way sync).

Fetches Linear issues updated since the last sync and updates the
corresponding Beads issues when Linear is newer. Uses timestamp-based
conflict resolution (last writer wins)."""
    epilog = """Examples:
  # Pull all changes from Linear
  beads-linear-sync pull

  # Preview what would be pulled
  beads-linear-sync pull --dry-run

  # Pull with verbose logging
  beads-linear-sync pull --verbose"""

    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add pull-specific arguments."""
        add_common_arguments(parser)

    def run(self, args: Namespace) -> int:
        """Execute the pull command.

        Args:
            args: Parsed command-line arguments

        Returns:
            Exit code (0 for success, 1 for error)
        """
        ctx = self.create_context(args)
        self.setup_logging(ctx.verbose)

        try:
            self.print_header("Linear -> Beads Pull", ctx)

            # Create sync engine
            sync_engine = self.create_sync_engine(ctx)

            # Execute pull
            self.logger.info("\nStarting pull sync (Linear -> Beads)...")
            result = sync_engine.pull()
            self.logger.info(f"\nSync complete: {result.summary()}")

            # Report failures
            if result.failed:
                self.logger.warning("\nFailed issues:")
                for beads_id, error in result.failed:
                    self.logger.warning(f"  - {beads_id}: {error}")

                # Return error only if all issues failed
                if len(result.failed) == result.total_processed:
                    return 1

            return 0

        except ConfigurationError as e:
            self.logger.error(f"Configuration error: {e}")
            return 1
        except BeadsError as e:
            self.logger.error(f"Beads error: {e}")
            return 1
        except LinearAPIError as e:
            self.logger.error(f"Linear API error: {e}")
            return 1
        except LinearSyncError as e:
            self.logger.error(f"Sync error: {e}")
            return 1
        except Exception as e:
            self.logger.critical(f"Unexpected error: {e}", exc_info=ctx.verbose)
            return 1
