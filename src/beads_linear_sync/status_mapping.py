"""Status mapping between Beads and Linear.

This module provides bidirectional status mapping between Beads issue statuses
and Linear workflow states.

Beads statuses: "open", "in_progress", "closed", "blocked"
Linear states: Workflow-dependent, typically "Backlog", "Todo", "In Progress", "In Review", "Done", "Canceled"
"""

# Beads to Linear state name mapping
# Maps Beads status strings to preferred Linear state names
BEADS_TO_LINEAR_STATE: dict[str, str] = {
    "open": "Backlog",  # Could also map to "Todo" depending on workflow
    "in_progress": "In Progress",
    "closed": "Done",
    "blocked": "Backlog",  # Blocked issues go back to Backlog with a note
}

# Linear to Beads status mapping
# Maps Linear state names to Beads status strings
LINEAR_TO_BEADS_STATUS: dict[str, str] = {
    "Backlog": "open",
    "Todo": "open",
    "In Progress": "in_progress",
    "In Review": "in_progress",  # Consider "In Review" as active work
    "Done": "closed",
    "Canceled": "closed",  # Canceled issues are considered closed in Beads
    "Completed": "closed",  # Some workflows use "Completed" instead of "Done"
}


def beads_status_to_linear_state(
    beads_status: str,
    workflow_states: dict[str, str],
) -> str | None:
    """Convert Beads status to Linear state ID.

    Args:
        beads_status: Beads status string ("open", "in_progress", "closed", "blocked")
        workflow_states: Dictionary mapping Linear state names to state IDs
                        (obtained from LinearClient.get_workflow_states())

    Returns:
        Linear state ID if mapping found, None otherwise

    Example:
        >>> workflow_states = {"Backlog": "state123", "In Progress": "state456"}
        >>> beads_status_to_linear_state("open", workflow_states)
        'state123'
        >>> beads_status_to_linear_state("in_progress", workflow_states)
        'state456'
    """
    # Get the preferred Linear state name for this Beads status
    preferred_state_name = BEADS_TO_LINEAR_STATE.get(beads_status)

    if not preferred_state_name:
        return None

    # Look up the state ID from the workflow states
    return workflow_states.get(preferred_state_name)


def linear_state_to_beads_status(linear_state_name: str) -> str | None:
    """Convert Linear state name to Beads status.

    Args:
        linear_state_name: Linear workflow state name (e.g., "Backlog", "In Progress", "Done")

    Returns:
        Beads status string if mapping found, None otherwise

    Example:
        >>> linear_state_to_beads_status("Backlog")
        'open'
        >>> linear_state_to_beads_status("In Progress")
        'in_progress'
        >>> linear_state_to_beads_status("Done")
        'closed'
    """
    return LINEAR_TO_BEADS_STATUS.get(linear_state_name)


def get_fallback_state_id(
    workflow_states: dict[str, str],
    preferred_names: list[str],
) -> str | None:
    """Get fallback state ID when preferred state is not found.

    This is useful when the Linear workflow doesn't have the exact state name
    we're looking for (e.g., "Backlog" might not exist, but "Todo" does).

    Args:
        workflow_states: Dictionary mapping Linear state names to state IDs
        preferred_names: List of state names to try in order of preference

    Returns:
        First matching state ID, or None if no matches found

    Example:
        >>> workflow_states = {"Todo": "state123", "Backlog": "state456"}
        >>> get_fallback_state_id(workflow_states, ["Backlog", "Todo"])
        'state456'
        >>> get_fallback_state_id(workflow_states, ["In Progress", "Todo"])
        'state123'
    """
    for state_name in preferred_names:
        state_id = workflow_states.get(state_name)
        if state_id:
            return state_id
    return None


def beads_status_to_linear_state_with_fallback(
    beads_status: str,
    workflow_states: dict[str, str],
) -> str | None:
    """Convert Beads status to Linear state ID with fallback logic.

    This function attempts to map Beads status to Linear state with intelligent
    fallbacks when the preferred state doesn't exist in the workflow.

    Args:
        beads_status: Beads status string ("open", "in_progress", "closed", "blocked")
        workflow_states: Dictionary mapping Linear state names to state IDs

    Returns:
        Linear state ID if any mapping found, None otherwise

    Example:
        >>> workflow_states = {"Todo": "state123", "In Progress": "state456", "Done": "state789"}
        >>> beads_status_to_linear_state_with_fallback("open", workflow_states)
        'state123'  # Falls back to "Todo" if "Backlog" doesn't exist
    """
    # Define fallback preferences for each Beads status
    fallback_preferences: dict[str, list[str]] = {
        "open": ["Backlog", "Todo", "Triage"],
        "in_progress": ["In Progress", "In Review", "Started"],
        "closed": ["Done", "Completed", "Closed"],
        "blocked": ["Backlog", "Todo", "Blocked"],
    }

    # Get fallback list for this status
    fallbacks = fallback_preferences.get(beads_status, [])

    # Try to find a matching state
    return get_fallback_state_id(workflow_states, fallbacks)
