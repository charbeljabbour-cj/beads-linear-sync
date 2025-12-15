"""Status command: Show sync status and statistics.

This command displays:
- Last sync timestamp
- Number of linked/unlinked issues
- Pending changes summary
- Azure DevOps connection info
"""

from argparse import ArgumentParser, Namespace
from datetime import UTC, datetime
from pathlib import Path

from beads_azdo_sync.beads_store import BeadsIssue, BeadsStore
from beads_azdo_sync.config import get_config
from beads_azdo_sync.exceptions import BeadsError, ConfigurationError
from beads_azdo_sync.sync_state import SyncState

from .base import BaseCommand


class StatusCommand(BaseCommand):
    """Show sync status and statistics."""

    name = "status"
    help = "Show sync status and statistics"
    description = """Display sync status and statistics.

Shows:
  - Azure DevOps connection status
  - Last sync timestamp
  - Total issues, linked to Azure DevOps, and unlinked
  - Issues with pending changes

Use --verbose to see detailed issue lists."""
    epilog = """Examples:
  # Show sync status
  beads-azdo-sync status

  # Show detailed status with issue lists
  beads-azdo-sync status --verbose"""

    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add status-specific arguments."""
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
            default=Path(".beads/azdo_sync_state.json"),
            help=(
                "Path to sync state file that tracks last sync timestamps and hashes "
                "(default: .beads/azdo_sync_state.json)"
            ),
        )

        parser.add_argument(
            "-v",
            "--verbose",
            action="store_true",
            help="Enable verbose output with issue details",
        )

    def run(self, args: Namespace) -> int:
        """Execute the status command.

        Args:
            args: Parsed command-line arguments

        Returns:
            Exit code (0 for success, 1 for error)
        """
        self.setup_logging(args.verbose)

        try:
            # Resolve paths
            beads_jsonl = self.resolve_beads_path(args.beads_jsonl)
            state_file = args.state_file

            # Load Beads issues
            beads_store = BeadsStore(beads_jsonl.parent)
            issues = beads_store.read_issues()

            # Load sync state
            sync_state = SyncState(state_file)
            sync_state.load()

            # Load config for Azure DevOps info
            config = get_config()

            # Calculate statistics
            total_issues = len(issues)
            linked_issues = 0
            unlinked_issues = 0
            pending_changes = 0

            linked_list: list[tuple[str, str, str]] = []  # (beads_id, title, ado_ref)
            unlinked_list: list[tuple[str, str]] = []  # (beads_id, title)
            changed_list: list[tuple[str, str]] = []  # (beads_id, title)

            # Get last sync timestamp for change detection
            last_sync = sync_state.get_last_sync()

            for issue in issues:
                beads_id = issue.get("id", "unknown")
                title = issue.get("title", "Untitled")
                external_ref = issue.get("external_ref")

                if external_ref and external_ref.startswith("azdo:"):
                    linked_issues += 1
                    ado_id = external_ref[5:]
                    linked_list.append((beads_id, title, ado_id))

                    # Check if issue has pending changes (updated after last sync)
                    if self._has_pending_changes(issue, last_sync):
                        pending_changes += 1
                        changed_list.append((beads_id, title))
                else:
                    unlinked_issues += 1
                    unlinked_list.append((beads_id, title))

            # Get last sync time
            last_sync = sync_state.get_last_sync()
            if last_sync:
                time_ago = self._format_time_ago(last_sync)
                last_sync_str = f"{last_sync.strftime('%Y-%m-%d %H:%M:%S')} ({time_ago})"
            else:
                last_sync_str = "Never"

            # Get Azure DevOps connection info
            ado_org = config.get_azure_devops_org() or "(not configured)"
            ado_project = config.get_azure_devops_project() or "(not configured)"
            ado_pat_configured = "Yes" if config.get_azure_devops_pat() else "No"

            # Print status
            print("\nBeads <-> Azure DevOps Sync Status")
            print("=" * 50)
            print(f"Organization:      {ado_org}")
            print(f"Project:           {ado_project}")
            print(f"PAT configured:    {ado_pat_configured}")
            print("-" * 50)
            print(f"Last sync:         {last_sync_str}")
            print(f"Total issues:      {total_issues}")
            print(f"Linked to ADO:     {linked_issues}")
            print(f"Not linked:        {unlinked_issues}")
            print(f"Pending changes:   {pending_changes}")
            print("=" * 50)

            # Verbose output with issue lists
            if args.verbose:
                if unlinked_list:
                    print(f"\nUnlinked issues ({len(unlinked_list)}):")
                    for beads_id, title in unlinked_list:
                        print(f"  - {beads_id}: {title}")

                if changed_list:
                    print(f"\nIssues with pending changes ({len(changed_list)}):")
                    for beads_id, title in changed_list:
                        print(f"  - {beads_id}: {title}")

                if linked_list and not unlinked_list and not changed_list:
                    print(f"\nLinked issues ({len(linked_list)}):")
                    for beads_id, title, ado_id in linked_list[:10]:
                        print(f"  - {beads_id}: {title} -> ADO #{ado_id}")
                    if len(linked_list) > 10:
                        print(f"  ... and {len(linked_list) - 10} more")

            # Summary message
            if unlinked_issues > 0:
                print(f"\nRun 'beads-azdo-sync push' to sync {unlinked_issues} unlinked issues")
            elif pending_changes > 0:
                print(f"\nRun 'beads-azdo-sync push' to sync {pending_changes} pending changes")
            else:
                print("\nAll issues are synced with Azure DevOps")

            return 0

        except ConfigurationError as e:
            self.logger.error(f"Configuration error: {e}")
            return 1
        except BeadsError as e:
            self.logger.error(f"Beads error: {e}")
            return 1
        except Exception as e:
            self.logger.critical(f"Unexpected error: {e}", exc_info=args.verbose)
            return 1

    def _has_pending_changes(
        self, issue: BeadsIssue, last_sync: datetime | None
    ) -> bool:
        """Check if issue has pending changes based on updated_at.

        Args:
            issue: Beads issue dictionary
            last_sync: Timestamp of last sync, or None if never synced

        Returns:
            True if issue was updated after last sync
        """
        if last_sync is None:
            return True

        updated_at_str = issue.get("updated_at")
        if not updated_at_str:
            return True

        try:
            updated_at = datetime.fromisoformat(updated_at_str)
            if updated_at.tzinfo is None:
                updated_at = updated_at.replace(tzinfo=UTC)
            return updated_at > last_sync
        except (ValueError, TypeError):
            return True

    def _format_time_ago(self, dt: datetime) -> str:
        """Format a datetime as a human-readable time ago string.

        Args:
            dt: Datetime to format

        Returns:
            Human-readable string like "5 minutes ago"
        """
        now = datetime.now(UTC)
        diff = now - dt

        seconds = diff.total_seconds()

        if seconds < 60:
            return "just now"
        elif seconds < 3600:
            minutes = int(seconds / 60)
            return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
        elif seconds < 86400:
            hours = int(seconds / 3600)
            return f"{hours} hour{'s' if hours != 1 else ''} ago"
        elif seconds < 604800:
            days = int(seconds / 86400)
            return f"{days} day{'s' if days != 1 else ''} ago"
        else:
            weeks = int(seconds / 604800)
            return f"{weeks} week{'s' if weeks != 1 else ''} ago"
