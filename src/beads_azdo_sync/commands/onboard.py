"""Onboard command: Display AI agent onboarding guide.

This command outputs instructions for AI coding agents on how to
incorporate bls into their workflow.
"""

from argparse import ArgumentParser, Namespace

from .base import BaseCommand

ONBOARD_TEXT = """
Beads-AzDO-Sync - AI Agent Onboarding Guide
============================================

Beads-AzDO-Sync syncs your local Beads issue tracker with Azure DevOps,
enabling seamless project management between AI coding sessions and team
visibility.

WHEN TO RUN
-----------
Run 'beads-azdo-sync sync' at the END of each coding session, after
completing your beads commands (bd sync). This ensures all issue changes
are pushed to Azure DevOps for team visibility.

SESSION CLOSE CHECKLIST
-----------------------
1. Complete your work
2. Run: bd sync                # Sync beads with git
3. Run: beads-azdo-sync sync   # Sync beads with Azure DevOps
4. Commit and push code changes

SYNC COMMANDS
-------------
beads-azdo-sync sync          # Two-way sync: pull from Azure DevOps, then push
beads-azdo-sync push          # One-way: push Beads changes to Azure DevOps only
beads-azdo-sync pull          # One-way: pull Azure DevOps changes to Beads only
beads-azdo-sync status        # Show sync status and last sync time

HIERARCHY MAPPING
-----------------
Beads issues map to Azure DevOps work items as follows:
- Epic    -> Azure DevOps Epic (portfolio-level grouping)
- Feature -> Azure DevOps Feature (under Epic if dependency exists)
- Task    -> Azure DevOps Task or User Story/PBI (based on context)
- Bug     -> Azure DevOps Bug (with proper work item type)
- Chore   -> Azure DevOps Task

Dependencies in Beads create parent/child relationships in Azure DevOps,
preserving your project hierarchy.

IMPORTANT NOTES
---------------
- Beads is the source of truth for issue content
- Azure DevOps is for team visibility and collaboration
- Always run 'beads-azdo-sync sync' before ending a session
- Issues deleted in Azure DevOps will be re-created on next sync
- Work item types may vary based on Azure DevOps process template
  (Agile, Scrum, Basic, or CMMI)
""".strip()


class OnboardCommand(BaseCommand):
    """Display AI agent onboarding guide."""

    name = "onboard"
    help = "Display AI agent onboarding guide for Azure DevOps sync workflow"
    description = """Display onboarding instructions for AI coding agents.

This command outputs a guide explaining how to incorporate beads-azdo-sync
into an AI agent's workflow, including when to run sync commands and
how the hierarchy mapping works with Azure DevOps."""
    epilog = """Examples:
  # Show onboarding guide
  beads-azdo-sync onboard"""

    def add_arguments(self, parser: ArgumentParser) -> None:
        """No arguments needed for onboard command."""
        pass

    def run(self, args: Namespace) -> int:
        """Execute the onboard command.

        Args:
            args: Parsed command-line arguments

        Returns:
            Exit code (0 for success)
        """
        print(ONBOARD_TEXT)
        return 0
