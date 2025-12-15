"""Push command: One-way sync from Beads to Azure DevOps.

This command pushes local Beads issues to Azure DevOps:
- Creates new Azure DevOps work items for unmapped Beads issues
- Updates existing Azure DevOps work items when Beads content changes
- Writes external_ref back to Beads after successful sync
"""

from argparse import ArgumentParser, Namespace

from beads_azdo_sync.azure_devops_client import AzureDevOpsAPIError
from beads_azdo_sync.exceptions import AzureDevOpsSyncError, BeadsError, ConfigurationError

from .base import BaseCommand, add_common_arguments


class PushCommand(BaseCommand):
    """Push Beads issues to Azure DevOps."""

    name = "push"
    help = "Push Beads issues to Azure DevOps (one-way sync)"
    description = """Push local Beads issues to Azure DevOps (one-way sync).

Creates new Azure DevOps work items for unmapped Beads issues and updates
existing Azure DevOps work items when Beads content changes. The Azure DevOps
work item ID is written back to Beads via the external_ref field."""
    epilog = """Examples:
  # Push all Beads issues to Azure DevOps
  beads-azdo-sync push

  # Preview what would be pushed
  beads-azdo-sync push --dry-run

  # Push with verbose logging
  beads-azdo-sync push --verbose

  # Push from custom Beads file
  beads-azdo-sync push --beads-jsonl /path/to/issues.jsonl"""

    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add push-specific arguments."""
        add_common_arguments(parser)

    def run(self, args: Namespace) -> int:
        """Execute the push command.

        Args:
            args: Parsed command-line arguments

        Returns:
            Exit code (0 for success, 1 for error)
        """
        ctx = self.create_context(args)
        self.setup_logging(ctx.verbose)

        try:
            self.print_header("Beads -> Azure DevOps Push", ctx)

            # Create sync engine
            sync_engine = self.create_sync_engine(ctx)

            # Execute push
            self.logger.info("\nStarting push sync (Beads -> Azure DevOps)...")
            result = sync_engine.push()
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
        except AzureDevOpsAPIError as e:
            self.logger.error(f"Azure DevOps API error: {e}")
            return 1
        except AzureDevOpsSyncError as e:
            self.logger.error(f"Sync error: {e}")
            return 1
        except Exception as e:
            self.logger.critical(f"Unexpected error: {e}", exc_info=ctx.verbose)
            return 1
