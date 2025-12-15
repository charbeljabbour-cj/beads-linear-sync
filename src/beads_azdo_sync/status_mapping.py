"""Status and field mapping between Beads and Azure DevOps.

This module provides bidirectional mapping between Beads issue fields
and Azure DevOps work item fields.

Beads statuses: "open", "in_progress", "closed", "blocked"
ADO state categories: Proposed, InProgress, Resolved, Completed, Removed

Beads issue_types: "task", "bug", "feature", "epic", "chore"
ADO work item types: Task, Bug, User Story, Feature, Epic (process-dependent)

Beads priorities: 0 (critical) -> 4 (backlog)
ADO priorities: 1 (highest) -> 4 (lowest)
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .azure_devops_client import AzureDevOpsClient

# =============================================================================
# Status Mapping
# =============================================================================

# Azure DevOps state categories (common across all processes)
# Each process template (Agile, Scrum, Basic, CMMI) uses these categories
# but may have different state names.
ADO_STATE_CATEGORY_PROPOSED = "Proposed"
ADO_STATE_CATEGORY_IN_PROGRESS = "InProgress"
ADO_STATE_CATEGORY_RESOLVED = "Resolved"
ADO_STATE_CATEGORY_COMPLETED = "Completed"
ADO_STATE_CATEGORY_REMOVED = "Removed"

# Beads status to ADO state category mapping
# This allows us to find appropriate states regardless of the process template
BEADS_STATUS_TO_ADO_CATEGORY: dict[str, list[str]] = {
    "open": [ADO_STATE_CATEGORY_PROPOSED],
    "in_progress": [ADO_STATE_CATEGORY_IN_PROGRESS, ADO_STATE_CATEGORY_RESOLVED],
    "closed": [ADO_STATE_CATEGORY_COMPLETED, ADO_STATE_CATEGORY_REMOVED],
    "blocked": [ADO_STATE_CATEGORY_PROPOSED],  # Blocked goes back to proposed
}

# ADO state category to Beads status mapping
ADO_CATEGORY_TO_BEADS_STATUS: dict[str, str] = {
    ADO_STATE_CATEGORY_PROPOSED: "open",
    ADO_STATE_CATEGORY_IN_PROGRESS: "in_progress",
    ADO_STATE_CATEGORY_RESOLVED: "in_progress",  # Resolved is still active work
    ADO_STATE_CATEGORY_COMPLETED: "closed",
    ADO_STATE_CATEGORY_REMOVED: "closed",  # Removed/Canceled = closed
}

# =============================================================================
# Agile Process Template State Names
# =============================================================================

# Default state names for Agile process (most common)
AGILE_STATES: dict[str, dict[str, str]] = {
    "User Story": {
        "New": ADO_STATE_CATEGORY_PROPOSED,
        "Active": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Resolved": ADO_STATE_CATEGORY_RESOLVED,
        "Closed": ADO_STATE_CATEGORY_COMPLETED,
        "Removed": ADO_STATE_CATEGORY_REMOVED,
    },
    "Task": {
        "New": ADO_STATE_CATEGORY_PROPOSED,
        "Active": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Closed": ADO_STATE_CATEGORY_COMPLETED,
        "Removed": ADO_STATE_CATEGORY_REMOVED,
    },
    "Bug": {
        "New": ADO_STATE_CATEGORY_PROPOSED,
        "Active": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Resolved": ADO_STATE_CATEGORY_RESOLVED,
        "Closed": ADO_STATE_CATEGORY_COMPLETED,
    },
    "Epic": {
        "New": ADO_STATE_CATEGORY_PROPOSED,
        "Active": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Resolved": ADO_STATE_CATEGORY_RESOLVED,
        "Closed": ADO_STATE_CATEGORY_COMPLETED,
        "Removed": ADO_STATE_CATEGORY_REMOVED,
    },
    "Feature": {
        "New": ADO_STATE_CATEGORY_PROPOSED,
        "Active": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Resolved": ADO_STATE_CATEGORY_RESOLVED,
        "Closed": ADO_STATE_CATEGORY_COMPLETED,
        "Removed": ADO_STATE_CATEGORY_REMOVED,
    },
}

# Beads status to preferred Agile state names
BEADS_TO_AGILE_STATE: dict[str, str] = {
    "open": "New",
    "in_progress": "Active",
    "closed": "Closed",
    "blocked": "New",  # Blocked goes back to New with a note
}

# Agile state to Beads status mapping
AGILE_STATE_TO_BEADS: dict[str, str] = {
    "New": "open",
    "Active": "in_progress",
    "Resolved": "in_progress",  # Still being reviewed
    "Closed": "closed",
    "Removed": "closed",
}

# =============================================================================
# Scrum Process Template State Names
# =============================================================================

SCRUM_STATES: dict[str, dict[str, str]] = {
    "Product Backlog Item": {
        "New": ADO_STATE_CATEGORY_PROPOSED,
        "Approved": ADO_STATE_CATEGORY_PROPOSED,
        "Committed": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Done": ADO_STATE_CATEGORY_COMPLETED,
        "Removed": ADO_STATE_CATEGORY_REMOVED,
    },
    "Task": {
        "To Do": ADO_STATE_CATEGORY_PROPOSED,
        "In Progress": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Done": ADO_STATE_CATEGORY_COMPLETED,
        "Removed": ADO_STATE_CATEGORY_REMOVED,
    },
    "Bug": {
        "New": ADO_STATE_CATEGORY_PROPOSED,
        "Approved": ADO_STATE_CATEGORY_PROPOSED,
        "Committed": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Done": ADO_STATE_CATEGORY_COMPLETED,
        "Removed": ADO_STATE_CATEGORY_REMOVED,
    },
    "Epic": {
        "New": ADO_STATE_CATEGORY_PROPOSED,
        "In Progress": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Done": ADO_STATE_CATEGORY_COMPLETED,
        "Removed": ADO_STATE_CATEGORY_REMOVED,
    },
    "Feature": {
        "New": ADO_STATE_CATEGORY_PROPOSED,
        "In Progress": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Done": ADO_STATE_CATEGORY_COMPLETED,
        "Removed": ADO_STATE_CATEGORY_REMOVED,
    },
}

# Beads status to preferred Scrum state names (varies by work item type)
BEADS_TO_SCRUM_STATE: dict[str, dict[str, str]] = {
    "Task": {
        "open": "To Do",
        "in_progress": "In Progress",
        "closed": "Done",
        "blocked": "To Do",
    },
    "_default": {
        "open": "New",
        "in_progress": "Committed",
        "closed": "Done",
        "blocked": "New",
    },
}

# =============================================================================
# Basic Process Template State Names
# =============================================================================

BASIC_STATES: dict[str, dict[str, str]] = {
    "Issue": {
        "To Do": ADO_STATE_CATEGORY_PROPOSED,
        "Doing": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Done": ADO_STATE_CATEGORY_COMPLETED,
    },
    "Task": {
        "To Do": ADO_STATE_CATEGORY_PROPOSED,
        "Doing": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Done": ADO_STATE_CATEGORY_COMPLETED,
    },
    "Epic": {
        "To Do": ADO_STATE_CATEGORY_PROPOSED,
        "Doing": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Done": ADO_STATE_CATEGORY_COMPLETED,
    },
}

BEADS_TO_BASIC_STATE: dict[str, str] = {
    "open": "To Do",
    "in_progress": "Doing",
    "closed": "Done",
    "blocked": "To Do",
}

# =============================================================================
# CMMI Process Template State Names
# =============================================================================

CMMI_STATES: dict[str, dict[str, str]] = {
    "Requirement": {
        "Proposed": ADO_STATE_CATEGORY_PROPOSED,
        "Active": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Resolved": ADO_STATE_CATEGORY_RESOLVED,
        "Closed": ADO_STATE_CATEGORY_COMPLETED,
    },
    "Task": {
        "Proposed": ADO_STATE_CATEGORY_PROPOSED,
        "Active": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Closed": ADO_STATE_CATEGORY_COMPLETED,
    },
    "Bug": {
        "Proposed": ADO_STATE_CATEGORY_PROPOSED,
        "Active": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Resolved": ADO_STATE_CATEGORY_RESOLVED,
        "Closed": ADO_STATE_CATEGORY_COMPLETED,
    },
    "Epic": {
        "Proposed": ADO_STATE_CATEGORY_PROPOSED,
        "Active": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Resolved": ADO_STATE_CATEGORY_RESOLVED,
        "Closed": ADO_STATE_CATEGORY_COMPLETED,
    },
    "Feature": {
        "Proposed": ADO_STATE_CATEGORY_PROPOSED,
        "Active": ADO_STATE_CATEGORY_IN_PROGRESS,
        "Resolved": ADO_STATE_CATEGORY_RESOLVED,
        "Closed": ADO_STATE_CATEGORY_COMPLETED,
    },
}

BEADS_TO_CMMI_STATE: dict[str, str] = {
    "open": "Proposed",
    "in_progress": "Active",
    "closed": "Closed",
    "blocked": "Proposed",
}

# =============================================================================
# Issue Type Mapping
# =============================================================================

# Beads issue_type to ADO work item type mapping
# Note: This varies by process template. User Story is Agile, PBI is Scrum, etc.
BEADS_TYPE_TO_ADO_TYPE: dict[str, str] = {
    "task": "Task",
    "bug": "Bug",
    "feature": "User Story",  # Default to User Story; could be Feature in some processes
    "epic": "Epic",
    "chore": "Task",  # Map chore to Task
}

# ADO work item type to Beads issue_type mapping
ADO_TYPE_TO_BEADS_TYPE: dict[str, str] = {
    "Task": "task",
    "Bug": "bug",
    "User Story": "feature",
    "Product Backlog Item": "feature",  # Scrum equivalent
    "Requirement": "feature",  # CMMI equivalent
    "Issue": "task",  # Basic process
    "Epic": "epic",
    "Feature": "feature",
}

# =============================================================================
# Priority Mapping
# =============================================================================

# Beads priority (0-4, where 0 is critical) to ADO priority (1-4, where 1 is highest)
# Beads: 0=critical, 1=high, 2=medium, 3=low, 4=backlog
# ADO:   1=highest, 2=high, 3=medium, 4=low
BEADS_PRIORITY_TO_ADO: dict[int, int] = {
    0: 1,  # critical -> highest
    1: 1,  # high -> highest
    2: 2,  # medium -> high
    3: 3,  # low -> medium
    4: 4,  # backlog -> low
}

# ADO priority to Beads priority
ADO_PRIORITY_TO_BEADS: dict[int, int] = {
    1: 1,  # highest -> high (0 is reserved for critical)
    2: 2,  # high -> medium
    3: 3,  # medium -> low
    4: 4,  # low -> backlog
}


# =============================================================================
# Conversion Functions
# =============================================================================


def beads_status_to_ado_state(
    beads_status: str,
    work_item_type: str,
    workflow_states: dict[str, str],
    process_name: str = "Agile",
) -> str | None:
    """Convert Beads status to Azure DevOps state name.

    Args:
        beads_status: Beads status string ("open", "in_progress", "closed", "blocked")
        work_item_type: ADO work item type (e.g., "Task", "Bug", "User Story")
        workflow_states: Dictionary mapping state name to state category
                        (obtained from AzureDevOpsClient.get_workflow_states())
        process_name: Process template name ("Agile", "Scrum", "Basic", "CMMI")

    Returns:
        ADO state name if mapping found, None otherwise

    Example:
        >>> workflow_states = {"New": "Proposed", "Active": "InProgress", "Closed": "Completed"}
        >>> beads_status_to_ado_state("open", "Task", workflow_states, "Agile")
        'New'
        >>> beads_status_to_ado_state("in_progress", "Task", workflow_states, "Agile")
        'Active'
    """
    # Get preferred state name based on process template
    preferred_state: str | None = None

    if process_name == "Scrum":
        type_mapping = BEADS_TO_SCRUM_STATE.get(
            work_item_type, BEADS_TO_SCRUM_STATE["_default"]
        )
        preferred_state = type_mapping.get(beads_status)
    elif process_name == "Basic":
        preferred_state = BEADS_TO_BASIC_STATE.get(beads_status)
    elif process_name == "CMMI":
        preferred_state = BEADS_TO_CMMI_STATE.get(beads_status)
    else:  # Default to Agile
        preferred_state = BEADS_TO_AGILE_STATE.get(beads_status)

    # Check if preferred state exists in workflow
    if preferred_state and preferred_state in workflow_states:
        return preferred_state

    # Fall back to category-based matching
    target_categories = BEADS_STATUS_TO_ADO_CATEGORY.get(beads_status, [])
    for state_name, category in workflow_states.items():
        if category in target_categories:
            return state_name

    return None


def ado_state_to_beads_status(
    ado_state: str,
    workflow_states: dict[str, str],
) -> str | None:
    """Convert Azure DevOps state name to Beads status.

    Args:
        ado_state: Azure DevOps state name (e.g., "New", "Active", "Closed")
        workflow_states: Dictionary mapping state name to state category

    Returns:
        Beads status string if mapping found, None otherwise

    Example:
        >>> workflow_states = {"New": "Proposed", "Active": "InProgress", "Closed": "Completed"}
        >>> ado_state_to_beads_status("New", workflow_states)
        'open'
        >>> ado_state_to_beads_status("Active", workflow_states)
        'in_progress'
        >>> ado_state_to_beads_status("Closed", workflow_states)
        'closed'
    """
    # Get the category for this state
    category = workflow_states.get(ado_state)
    if not category:
        return None

    # Map category to Beads status
    return ADO_CATEGORY_TO_BEADS_STATUS.get(category)


def beads_type_to_ado_type(
    beads_type: str,
    available_types: list[str] | None = None,
) -> str:
    """Convert Beads issue type to Azure DevOps work item type.

    Args:
        beads_type: Beads issue type ("task", "bug", "feature", "epic", "chore")
        available_types: List of available work item types in the project.
                        If provided, will verify the mapped type exists.

    Returns:
        ADO work item type name

    Example:
        >>> beads_type_to_ado_type("task")
        'Task'
        >>> beads_type_to_ado_type("feature")
        'User Story'
        >>> beads_type_to_ado_type("feature", ["Product Backlog Item", "Task", "Bug"])
        'Product Backlog Item'
    """
    mapped_type = BEADS_TYPE_TO_ADO_TYPE.get(beads_type, "Task")

    # If available types provided, verify or find alternative
    if available_types:
        if mapped_type in available_types:
            return mapped_type

        # Handle Scrum process (PBI instead of User Story)
        if mapped_type == "User Story" and "Product Backlog Item" in available_types:
            return "Product Backlog Item"

        # Handle CMMI process (Requirement instead of User Story)
        if mapped_type == "User Story" and "Requirement" in available_types:
            return "Requirement"

        # Handle Basic process (Issue instead of User Story)
        if mapped_type == "User Story" and "Issue" in available_types:
            return "Issue"

        # Fall back to Task if nothing else matches
        if "Task" in available_types:
            return "Task"

    return mapped_type


def ado_type_to_beads_type(ado_type: str) -> str:
    """Convert Azure DevOps work item type to Beads issue type.

    Args:
        ado_type: ADO work item type (e.g., "Task", "Bug", "User Story")

    Returns:
        Beads issue type string

    Example:
        >>> ado_type_to_beads_type("Task")
        'task'
        >>> ado_type_to_beads_type("User Story")
        'feature'
        >>> ado_type_to_beads_type("Product Backlog Item")
        'feature'
    """
    return ADO_TYPE_TO_BEADS_TYPE.get(ado_type, "task")


def beads_priority_to_ado(beads_priority: int) -> int:
    """Convert Beads priority to Azure DevOps priority.

    Args:
        beads_priority: Beads priority (0-4, where 0 is critical)

    Returns:
        ADO priority (1-4, where 1 is highest)

    Example:
        >>> beads_priority_to_ado(0)
        1
        >>> beads_priority_to_ado(2)
        2
        >>> beads_priority_to_ado(4)
        4
    """
    # Clamp to valid range
    beads_priority = max(0, min(4, beads_priority))
    return BEADS_PRIORITY_TO_ADO.get(beads_priority, 3)


def ado_priority_to_beads(ado_priority: int) -> int:
    """Convert Azure DevOps priority to Beads priority.

    Args:
        ado_priority: ADO priority (1-4, where 1 is highest)

    Returns:
        Beads priority (0-4, where 0 is critical)

    Example:
        >>> ado_priority_to_beads(1)
        1
        >>> ado_priority_to_beads(2)
        2
        >>> ado_priority_to_beads(4)
        4
    """
    # Clamp to valid range
    ado_priority = max(1, min(4, ado_priority))
    return ADO_PRIORITY_TO_BEADS.get(ado_priority, 2)


# =============================================================================
# Dynamic State Discovery
# =============================================================================


def discover_workflow_states(
    client: AzureDevOpsClient,
    work_item_type: str,
) -> dict[str, str]:
    """Dynamically discover workflow states for a work item type.

    This fetches the actual states from the Azure DevOps project,
    which is more reliable than using hardcoded mappings.

    Args:
        client: Azure DevOps client instance
        work_item_type: Work item type to get states for

    Returns:
        Dictionary mapping state name to state category
    """
    return client.get_workflow_states(work_item_type)


def detect_process_template(client: AzureDevOpsClient) -> str:
    """Detect the process template used by the project.

    Args:
        client: Azure DevOps client instance

    Returns:
        Process template name ("Agile", "Scrum", "Basic", "CMMI", or "Unknown")
    """
    try:
        process = client.get_process_template()
        name = process.get("name", "Unknown")

        # Normalize common variations
        name_lower = name.lower()
        if "agile" in name_lower:
            return "Agile"
        elif "scrum" in name_lower:
            return "Scrum"
        elif "basic" in name_lower:
            return "Basic"
        elif "cmmi" in name_lower:
            return "CMMI"

        return name
    except Exception:
        return "Unknown"


def get_available_work_item_types(client: AzureDevOpsClient) -> list[str]:
    """Get list of available work item types in the project.

    Args:
        client: Azure DevOps client instance

    Returns:
        List of work item type names
    """
    types = client.get_work_item_types()
    return [t.get("name", "") for t in types if t.get("name")]
