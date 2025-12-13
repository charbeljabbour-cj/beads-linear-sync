"""Onboard command: Display AI agent onboarding guide.

This command outputs instructions for AI coding agents on how to
incorporate bls into their workflow.
"""

from argparse import ArgumentParser, Namespace

from .base import BaseCommand

ONBOARD_TEXT = """
BLS (Beads-Linear-Sync) - AI Agent Onboarding Guide
====================================================

BLS syncs your local Beads issue tracker with Linear, enabling seamless
project management between AI coding sessions and team visibility.

WHEN TO RUN
-----------
Run 'bls sync' at the END of each coding session, after completing your
beads commands (bd sync). This ensures all issue changes are pushed to
Linear for team visibility.

SESSION CLOSE CHECKLIST
-----------------------
1. Complete your work
2. Run: bd sync        # Sync beads with git
3. Run: bls sync       # Sync beads with Linear
4. Commit and push code changes

BLS COMMANDS
------------
bls sync              # Two-way sync: pull from Linear, then push to Linear
bls push              # One-way: push Beads changes to Linear only
bls pull              # One-way: pull Linear changes to Beads only
bls status            # Show sync status and last sync time

HIERARCHY MAPPING
-----------------
Beads issues map to Linear as follows:
- Epic    -> Linear Milestone (project grouping)
- Feature -> Linear Issue (under milestone if epic dependency)
- Task    -> Linear Sub-issue (under parent if dependency exists)
- Bug     -> Linear Sub-issue (with "bug" label)

Dependencies in Beads create parent/sub-issue relationships in Linear,
preserving your project hierarchy.

IMPORTANT NOTES
---------------
- Beads is the source of truth for issue content
- Linear is for team visibility and collaboration
- Always run 'bls sync' before ending a session
- Issues deleted in Linear will be re-created on next sync
""".strip()


class OnboardCommand(BaseCommand):
    """Display AI agent onboarding guide."""

    name = "onboard"
    help = "Display AI agent onboarding guide for bls workflow"
    description = """Display onboarding instructions for AI coding agents.

This command outputs a guide explaining how to incorporate bls into
an AI agent's workflow, including when to run sync commands and
how the hierarchy mapping works."""
    epilog = """Examples:
  # Show onboarding guide
  bls onboard"""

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
