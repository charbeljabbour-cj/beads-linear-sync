"""Sync command: Two-way sync between Beads and Azure DevOps.

This command performs a full bidirectional sync:
1. Pull changes from Azure DevOps to Beads (Azure DevOps → Beads)
2. Push changes from Beads to Azure DevOps (Beads → Azure DevOps)

Uses timestamp-based conflict resolution (last writer wins).
"""

from argparse import ArgumentParser, Namespace

from beads_azdo_sync.azure_devops_client import AzureDevOpsAPIError
from beads_azdo_sync.exceptions import AzureDevOpsSyncError, BeadsError, ConfigurationError

from .base import BaseCommand, add_common_arguments


class SyncCommand(BaseCommand):
    """Two-way sync between Beads and Azure DevOps."""

    name = "sync"
    help = "Two-way sync between Beads and Azure DevOps (pull then push)"
    description = """Two-way bidirectional sync between Beads and Azure DevOps.

Performs a full sync in two phases:
  1. Pull: Fetch changes from Azure DevOps to Beads
  2. Push: Push changes from Beads to Azure DevOps

Uses timestamp-based conflict resolution (last writer wins)."""
    epilog = """Examples:
  # Full two-way sync
  beads-azdo-sync sync

  # Preview what would be synced
  beads-azdo-sync sync --dry-run

  # Sync with verbose logging
  beads-azdo-sync sync --verbose"""

    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add sync-specific arguments."""
        add_common_arguments(parser)

    def run(self, args: Namespace) -> int:
        """Execute the sync command.

        Args:
            args: Parsed command-line arguments

        Returns:
            Exit code (0 for success, 1 for error)
        """
        ctx = self.create_context(args)
        self.setup_logging(ctx.verbose)

        try:
            self.print_header("Beads <-> Azure DevOps Sync", ctx)

            # Create sync engine
            sync_engine = self.create_sync_engine(ctx)

            # Phase 1: Pull from Azure DevOps
            self.logger.info("\n[1/2] Pulling changes from Azure DevOps...")
            pull_result = sync_engine.pull()
            self.logger.info(f"Pull complete: {pull_result.summary()}")

            # Report pull failures
            if pull_result.failed:
                self.logger.warning("\nFailed to pull:")
                for beads_id, error in pull_result.failed:
                    self.logger.warning(f"  - {beads_id}: {error}")

            # Phase 2: Push to Azure DevOps
            self.logger.info("\n[2/2] Pushing changes to Azure DevOps...")
            push_result = sync_engine.push()
            self.logger.info(f"Push complete: {push_result.summary()}")

            # Report push failures
            if push_result.failed:
                self.logger.warning("\nFailed to push:")
                for beads_id, error in push_result.failed:
                    self.logger.warning(f"  - {beads_id}: {error}")

            # Combined summary
            self.logger.info("\n" + "=" * 50)
            self.logger.info("Two-way sync complete")
            self.logger.info(f"  Pull:  {pull_result.summary()}")
            self.logger.info(f"  Push:  {push_result.summary()}")
            self.logger.info("=" * 50)

            # Return error code if any failures occurred
            total_failed = len(pull_result.failed) + len(push_result.failed)
            total_processed = pull_result.total_processed + push_result.total_processed

            if total_failed > 0 and total_failed == total_processed:
                return 1

            return 0

        except ConfigurationError as e:
            self.logger.error(f"Configuration error: {e}")
            return 1
        except BeadsError as e:
            self.logger.error(f"Beads error: {e}")
            return 1
        except AzureDevOpsAPIError as e:
            self.logger.error(f"Azure DevOps API error: {e}")
            return 1
        except AzureDevOpsSyncError as e:
            self.logger.error(f"Sync error: {e}")
            return 1
        except Exception as e:
            self.logger.critical(f"Unexpected error: {e}", exc_info=ctx.verbose)
            return 1
