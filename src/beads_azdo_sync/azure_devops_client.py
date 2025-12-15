"""Azure DevOps REST API client for Beads sync."""

from __future__ import annotations

import base64
import os
from typing import Any, NotRequired, TypedDict

import httpx

from .exceptions import ConfigurationError
from .logger import get_logger


class AzureDevOpsWorkItem(TypedDict):
    """Azure DevOps work item response data."""

    id: int
    rev: int
    url: str
    fields: dict[str, Any]


class WorkItemCreateInput(TypedDict):
    """Input for creating an Azure DevOps work item."""

    title: str
    description: NotRequired[str]
    state: NotRequired[str]
    area_path: NotRequired[str]
    iteration_path: NotRequired[str]
    priority: NotRequired[int]
    tags: NotRequired[str]
    parent_id: NotRequired[int]


class WorkItemUpdateInput(TypedDict):
    """Input for updating an Azure DevOps work item."""

    title: NotRequired[str]
    description: NotRequired[str]
    state: NotRequired[str]
    area_path: NotRequired[str]
    iteration_path: NotRequired[str]
    priority: NotRequired[int]
    tags: NotRequired[str]
    parent_id: NotRequired[int]


class JsonPatchOperation(TypedDict):
    """JSON Patch operation for Azure DevOps API."""

    op: str
    path: str
    value: NotRequired[Any]
    from_: NotRequired[str]


class AzureDevOpsAPIError(Exception):
    """Raised when Azure DevOps API returns an error."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        """Initialize AzureDevOpsAPIError.

        Args:
            message: Error message
            status_code: HTTP status code (if applicable)
        """
        super().__init__(message)
        self.message = message
        self.status_code = status_code

    def __str__(self) -> str:
        """Return string representation."""
        if self.status_code:
            return f"[{self.status_code}] {self.message}"
        return self.message


class AzureDevOpsClient:
    """Client for interacting with Azure DevOps REST API.

    Authentication uses Personal Access Tokens (PAT) via Basic auth.
    The PAT is used as the password with an empty username.
    """

    API_VERSION = "7.1"

    def __init__(
        self,
        organization: str | None = None,
        project: str | None = None,
        pat: str | None = None,
        use_config: bool = True,
    ) -> None:
        """Initialize Azure DevOps client.

        Args:
            organization: Azure DevOps organization name
            project: Azure DevOps project name
            pat: Personal Access Token for authentication
            use_config: Whether to use the config system for defaults (default True)

        Raises:
            ConfigurationError: If required credentials are not provided
        """
        self.logger = get_logger(f"{__name__}.AzureDevOpsClient")

        # Get values from config system or fall back to env vars
        if use_config:
            from .config import get_config

            config = get_config()
            self.organization = (
                organization
                or config.get("azure_devops_org")
                or os.environ.get("AZURE_DEVOPS_ORG")
            )
            self.project = (
                project
                or config.get("azure_devops_project")
                or os.environ.get("AZURE_DEVOPS_PROJECT")
            )
            self.pat = (
                pat
                or config.get("azure_devops_pat")
                or os.environ.get("AZURE_DEVOPS_PAT")
            )
        else:
            # Direct env var access (for testing or explicit control)
            self.organization = organization or os.environ.get("AZURE_DEVOPS_ORG")
            self.project = project or os.environ.get("AZURE_DEVOPS_PROJECT")
            self.pat = pat or os.environ.get("AZURE_DEVOPS_PAT")

        # Validate required configuration
        if not self.pat:
            self.logger.error("Azure DevOps PAT not provided")
            raise ConfigurationError(
                "Azure DevOps PAT required. Set via:\n"
                "  - AZURE_DEVOPS_PAT environment variable\n"
                "  - beads-azdo-sync config set azure_devops_pat YOUR_PAT\n"
                "  - pat constructor argument"
            )

        if not self.organization:
            self.logger.error("Azure DevOps organization not provided")
            raise ConfigurationError(
                "Azure DevOps organization required. Set via:\n"
                "  - AZURE_DEVOPS_ORG environment variable\n"
                "  - beads-azdo-sync config set azure_devops_org YOUR_ORG\n"
                "  - organization constructor argument"
            )

        if not self.project:
            self.logger.error("Azure DevOps project not provided")
            raise ConfigurationError(
                "Azure DevOps project required. Set via:\n"
                "  - AZURE_DEVOPS_PROJECT environment variable\n"
                "  - beads-azdo-sync config set azure_devops_project YOUR_PROJECT\n"
                "  - project constructor argument"
            )

        self.logger.debug(
            f"Initialized AzureDevOpsClient (org={self.organization}, "
            f"project={self.project})"
        )

        self.client = httpx.Client(timeout=30.0)

    def __enter__(self) -> AzureDevOpsClient:
        """Context manager entry."""
        return self

    def __exit__(self, *args: Any) -> None:
        """Context manager exit - cleanup client."""
        self.client.close()

    def close(self) -> None:
        """Close the HTTP client."""
        self.client.close()

    @property
    def base_url(self) -> str:
        """Get the base URL for the Azure DevOps API.

        Returns:
            Base URL in format: https://dev.azure.com/{organization}/{project}/_apis
        """
        return f"https://dev.azure.com/{self.organization}/{self.project}/_apis"

    @property
    def org_url(self) -> str:
        """Get the organization-level URL (for APIs that don't require project).

        Returns:
            Organization URL in format: https://dev.azure.com/{organization}/_apis
        """
        return f"https://dev.azure.com/{self.organization}/_apis"

    def _get_auth_header(self) -> str:
        """Get the Basic auth header value.

        Azure DevOps uses Basic auth with empty username and PAT as password.
        Format: Basic base64(":PAT")

        Returns:
            Authorization header value
        """
        # PAT is guaranteed to be non-None by __init__ validation
        assert self.pat is not None
        credentials = f":{self.pat}"
        encoded = base64.b64encode(credentials.encode()).decode()
        return f"Basic {encoded}"

    def _get_headers(self, content_type: str = "application/json") -> dict[str, str]:
        """Get common headers for API requests.

        Args:
            content_type: Content-Type header value

        Returns:
            Headers dictionary
        """
        return {
            "Authorization": self._get_auth_header(),
            "Content-Type": content_type,
            "Accept": "application/json",
        }

    def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        content_type: str = "application/json",
        use_org_url: bool = False,
    ) -> dict[str, Any]:
        """Execute an HTTP request against Azure DevOps API.

        Args:
            method: HTTP method (GET, POST, PATCH, etc.)
            endpoint: API endpoint (relative to base URL)
            params: Query parameters
            json: JSON body (for POST/PATCH)
            content_type: Content-Type header
            use_org_url: If True, use org-level URL instead of project URL

        Returns:
            Response JSON data

        Raises:
            AzureDevOpsAPIError: If the API returns an error or request fails
        """
        base = self.org_url if use_org_url else self.base_url
        url = f"{base}/{endpoint.lstrip('/')}"

        # Add API version to params
        if params is None:
            params = {}
        params["api-version"] = self.API_VERSION

        headers = self._get_headers(content_type)

        self.logger.debug(f"Request: {method} {url}")

        try:
            response = self.client.request(
                method=method,
                url=url,
                params=params,
                json=json,
                headers=headers,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            error_msg = e.response.text
            try:
                error_data = e.response.json()
                if "message" in error_data:
                    error_msg = error_data["message"]
            except Exception:
                pass
            self.logger.error(f"HTTP error {e.response.status_code}: {error_msg}")
            raise AzureDevOpsAPIError(
                f"HTTP error: {error_msg}",
                status_code=e.response.status_code,
            ) from e
        except httpx.RequestError as e:
            self.logger.error(f"Request failed: {e}")
            raise AzureDevOpsAPIError(f"Request failed: {e}") from e

        # Handle empty responses (e.g., 204 No Content)
        if response.status_code == 204 or not response.content:
            return {}

        data = response.json()
        self.logger.debug("Request executed successfully")
        return data

    def get(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
        use_org_url: bool = False,
    ) -> dict[str, Any]:
        """Execute a GET request.

        Args:
            endpoint: API endpoint
            params: Query parameters
            use_org_url: If True, use org-level URL

        Returns:
            Response JSON data
        """
        return self._request("GET", endpoint, params=params, use_org_url=use_org_url)

    def post(
        self,
        endpoint: str,
        json: Any | None = None,
        params: dict[str, Any] | None = None,
        content_type: str = "application/json",
        use_org_url: bool = False,
    ) -> dict[str, Any]:
        """Execute a POST request.

        Args:
            endpoint: API endpoint
            json: Request body
            params: Query parameters
            content_type: Content-Type header
            use_org_url: If True, use org-level URL

        Returns:
            Response JSON data
        """
        return self._request(
            "POST",
            endpoint,
            json=json,
            params=params,
            content_type=content_type,
            use_org_url=use_org_url,
        )

    def patch(
        self,
        endpoint: str,
        json: Any | None = None,
        params: dict[str, Any] | None = None,
        content_type: str = "application/json-patch+json",
        use_org_url: bool = False,
    ) -> dict[str, Any]:
        """Execute a PATCH request.

        Azure DevOps uses JSON Patch format for updates.

        Args:
            endpoint: API endpoint
            json: Request body (typically JSON Patch operations)
            params: Query parameters
            content_type: Content-Type header (defaults to json-patch+json)
            use_org_url: If True, use org-level URL

        Returns:
            Response JSON data
        """
        return self._request(
            "PATCH",
            endpoint,
            json=json,
            params=params,
            content_type=content_type,
            use_org_url=use_org_url,
        )

    def delete(
        self,
        endpoint: str,
        params: dict[str, Any] | None = None,
        use_org_url: bool = False,
    ) -> dict[str, Any]:
        """Execute a DELETE request.

        Args:
            endpoint: API endpoint
            params: Query parameters
            use_org_url: If True, use org-level URL

        Returns:
            Response JSON data
        """
        return self._request("DELETE", endpoint, params=params, use_org_url=use_org_url)

    def verify_connection(self) -> dict[str, Any]:
        """Verify the connection and credentials by fetching project info.

        Returns:
            Project information

        Raises:
            AzureDevOpsAPIError: If connection or authentication fails
        """
        self.logger.debug("Verifying connection...")

        # Fetch the project to verify credentials and access
        # Use the projects endpoint at org level
        endpoint = f"projects/{self.project}"
        data = self.get(endpoint, use_org_url=True)

        self.logger.info(f"Verified connection to project: {data.get('name')}")
        return data

    # =========================================================================
    # Work Item Methods
    # =========================================================================

    def _build_json_patch(
        self, fields: dict[str, Any], op: str = "add"
    ) -> list[dict[str, Any]]:
        """Build JSON Patch operations from a fields dictionary.

        Args:
            fields: Dictionary of field paths to values
            op: Operation type (add, replace, remove)

        Returns:
            List of JSON Patch operations
        """
        operations: list[dict[str, Any]] = []
        for path, value in fields.items():
            if value is not None:
                operations.append({"op": op, "path": path, "value": value})
        return operations

    def create_work_item(
        self,
        work_item_type: str,
        title: str,
        description: str | None = None,
        state: str | None = None,
        area_path: str | None = None,
        iteration_path: str | None = None,
        priority: int | None = None,
        tags: str | None = None,
        parent_id: int | None = None,
    ) -> AzureDevOpsWorkItem:
        """Create a new Azure DevOps work item.

        Args:
            work_item_type: Type of work item (Task, Bug, User Story, Epic, etc.)
            title: Work item title (required)
            description: Work item description (optional)
            state: Workflow state (optional, defaults to initial state)
            area_path: Area path for categorization (optional)
            iteration_path: Iteration/sprint path (optional)
            priority: Priority 1-4 (optional)
            tags: Semicolon-separated tags (optional)
            parent_id: Parent work item ID for hierarchy (optional)

        Returns:
            Created work item data

        Raises:
            AzureDevOpsAPIError: If creation fails
        """
        self.logger.debug(f"Creating {work_item_type}: '{title}'")

        # Build field mappings
        fields: dict[str, Any] = {
            "/fields/System.Title": title,
        }

        if description:
            fields["/fields/System.Description"] = description

        if state:
            fields["/fields/System.State"] = state

        if area_path:
            fields["/fields/System.AreaPath"] = area_path
        else:
            # Default to project root area path
            fields["/fields/System.AreaPath"] = self.project

        if iteration_path:
            fields["/fields/System.IterationPath"] = iteration_path
        else:
            # Default to project root iteration path
            fields["/fields/System.IterationPath"] = self.project

        if priority is not None:
            # Azure DevOps uses Microsoft.VSTS.Common.Priority (1-4, where 1 is highest)
            fields["/fields/Microsoft.VSTS.Common.Priority"] = priority

        if tags:
            fields["/fields/System.Tags"] = tags

        # Build JSON Patch operations
        operations = self._build_json_patch(fields)

        # Add parent link if specified
        if parent_id is not None:
            operations.append(
                {
                    "op": "add",
                    "path": "/relations/-",
                    "value": {
                        "rel": "System.LinkTypes.Hierarchy-Reverse",
                        "url": f"{self.org_url}/wit/workitems/{parent_id}",
                        "attributes": {"comment": "Parent work item"},
                    },
                }
            )

        # Create work item via POST with JSON Patch
        # Endpoint: POST /_apis/wit/workitems/${type}
        endpoint = f"wit/workitems/${work_item_type}"

        data = self.post(
            endpoint,
            json=operations,
            content_type="application/json-patch+json",
        )

        work_item_id = data.get("id")
        if not work_item_id:
            self.logger.error("Failed to create work item - no ID returned")
            raise AzureDevOpsAPIError("Failed to create work item - no ID returned")

        self.logger.info(f"Created {work_item_type} #{work_item_id}: '{title}'")
        return data  # type: ignore[return-value]

    def update_work_item(
        self,
        work_item_id: int,
        title: str | None = None,
        description: str | None = None,
        state: str | None = None,
        area_path: str | None = None,
        iteration_path: str | None = None,
        priority: int | None = None,
        tags: str | None = None,
        parent_id: int | None = None,
    ) -> AzureDevOpsWorkItem:
        """Update an existing Azure DevOps work item.

        Args:
            work_item_id: Work item ID to update
            title: New title (optional)
            description: New description (optional)
            state: New workflow state (optional)
            area_path: New area path (optional)
            iteration_path: New iteration path (optional)
            priority: New priority 1-4 (optional)
            tags: New semicolon-separated tags (optional)
            parent_id: New parent work item ID (optional)

        Returns:
            Updated work item data

        Raises:
            AzureDevOpsAPIError: If update fails
            ValueError: If no fields provided for update
        """
        # Build field mappings for provided values only
        fields: dict[str, Any] = {}

        if title is not None:
            fields["/fields/System.Title"] = title

        if description is not None:
            fields["/fields/System.Description"] = description

        if state is not None:
            fields["/fields/System.State"] = state

        if area_path is not None:
            fields["/fields/System.AreaPath"] = area_path

        if iteration_path is not None:
            fields["/fields/System.IterationPath"] = iteration_path

        if priority is not None:
            fields["/fields/Microsoft.VSTS.Common.Priority"] = priority

        if tags is not None:
            fields["/fields/System.Tags"] = tags

        # Check if we have any fields to update (excluding parent_id which is a relation)
        if not fields and parent_id is None:
            self.logger.error("No fields provided for update")
            raise ValueError("At least one field must be provided for update")

        self.logger.debug(f"Updating work item #{work_item_id}: {list(fields.keys())}")

        # Build JSON Patch operations - use "replace" for updates
        operations = self._build_json_patch(fields, op="replace")

        # Add parent link if specified
        if parent_id is not None:
            operations.append(
                {
                    "op": "add",
                    "path": "/relations/-",
                    "value": {
                        "rel": "System.LinkTypes.Hierarchy-Reverse",
                        "url": f"{self.org_url}/wit/workitems/{parent_id}",
                        "attributes": {"comment": "Parent work item"},
                    },
                }
            )

        # Update work item via PATCH with JSON Patch
        # Endpoint: PATCH /_apis/wit/workitems/{id}
        endpoint = f"wit/workitems/{work_item_id}"

        data = self.patch(endpoint, json=operations)

        self.logger.info(f"Updated work item #{work_item_id}")
        return data  # type: ignore[return-value]

    def get_work_item(
        self,
        work_item_id: int,
        expand: str | None = None,
    ) -> AzureDevOpsWorkItem:
        """Get a work item by ID.

        Args:
            work_item_id: Work item ID
            expand: Optional expansion (None, Relations, Fields, Links, All)

        Returns:
            Work item data

        Raises:
            AzureDevOpsAPIError: If fetch fails
        """
        self.logger.debug(f"Fetching work item #{work_item_id}")

        endpoint = f"wit/workitems/{work_item_id}"
        params: dict[str, Any] = {}
        if expand:
            params["$expand"] = expand

        data = self.get(endpoint, params=params if params else None)

        self.logger.debug(f"Fetched work item #{work_item_id}")
        return data  # type: ignore[return-value]

    def get_work_items(
        self,
        work_item_ids: list[int],
        expand: str | None = None,
    ) -> list[AzureDevOpsWorkItem]:
        """Get multiple work items by IDs.

        Args:
            work_item_ids: List of work item IDs (max 200)
            expand: Optional expansion (None, Relations, Fields, Links, All)

        Returns:
            List of work item data

        Raises:
            AzureDevOpsAPIError: If fetch fails
        """
        if not work_item_ids:
            return []

        if len(work_item_ids) > 200:
            self.logger.warning("Azure DevOps limits batch get to 200 items")
            work_item_ids = work_item_ids[:200]

        self.logger.debug(f"Fetching {len(work_item_ids)} work items")

        # Use batch endpoint
        endpoint = "wit/workitems"
        params: dict[str, Any] = {"ids": ",".join(str(id) for id in work_item_ids)}
        if expand:
            params["$expand"] = expand

        data = self.get(endpoint, params=params)

        work_items = data.get("value", [])
        self.logger.debug(f"Fetched {len(work_items)} work items")
        return work_items  # type: ignore[return-value]

    # =========================================================================
    # WIQL Query Methods
    # =========================================================================

    def query_work_items(
        self,
        wiql: str,
        top: int | None = None,
    ) -> list[AzureDevOpsWorkItem]:
        """Query work items using WIQL (Work Item Query Language).

        Args:
            wiql: WIQL query string
            top: Maximum number of results (optional)

        Returns:
            List of work items matching the query

        Raises:
            AzureDevOpsAPIError: If query fails

        Example WIQL:
            SELECT [System.Id], [System.Title], [System.State]
            FROM WorkItems
            WHERE [System.TeamProject] = @project
            AND [System.ChangedDate] > @today - 7
            ORDER BY [System.ChangedDate] DESC
        """
        self.logger.debug(f"Executing WIQL query: {wiql[:100]}...")

        endpoint = "wit/wiql"
        params: dict[str, Any] = {}
        if top is not None:
            params["$top"] = top

        body = {"query": wiql}

        # WIQL returns work item references (id and url only)
        data = self.post(endpoint, json=body, params=params if params else None)

        work_item_refs = data.get("workItems", [])
        if not work_item_refs:
            self.logger.debug("WIQL query returned no results")
            return []

        # Extract IDs and fetch full work item data
        work_item_ids = [ref["id"] for ref in work_item_refs]
        self.logger.debug(f"WIQL query returned {len(work_item_ids)} work item IDs")

        # Fetch work items in batches of 200
        all_work_items: list[AzureDevOpsWorkItem] = []
        for i in range(0, len(work_item_ids), 200):
            batch_ids = work_item_ids[i : i + 200]
            batch_items = self.get_work_items(batch_ids)
            all_work_items.extend(batch_items)

        self.logger.info(f"WIQL query returned {len(all_work_items)} work items")
        return all_work_items

    def fetch_work_items_updated_since(
        self,
        updated_after: str,
        work_item_types: list[str] | None = None,
    ) -> list[AzureDevOpsWorkItem]:
        """Fetch work items updated since a given timestamp.

        Args:
            updated_after: ISO 8601 datetime string (e.g., "2024-01-15T00:00:00Z")
            work_item_types: Optional list of work item types to filter (e.g., ["Task", "Bug"])

        Returns:
            List of work items updated since the timestamp

        Raises:
            AzureDevOpsAPIError: If query fails
        """
        self.logger.debug(f"Fetching work items updated since {updated_after}")

        # Build WIQL query
        wiql = f"""
        SELECT [System.Id]
        FROM WorkItems
        WHERE [System.TeamProject] = '{self.project}'
        AND [System.ChangedDate] >= '{updated_after}'
        """

        if work_item_types:
            types_str = ", ".join(f"'{t}'" for t in work_item_types)
            wiql += f" AND [System.WorkItemType] IN ({types_str})"

        wiql += " ORDER BY [System.ChangedDate] DESC"

        return self.query_work_items(wiql)

    def get_work_items_by_external_ids(
        self,
        external_ids: list[str],
    ) -> dict[str, AzureDevOpsWorkItem | None]:
        """Fetch work items by their external IDs (beads IDs stored in a custom field).

        This is useful for looking up Azure DevOps work items that were created
        from Beads issues, where the Beads ID is stored in a tag or custom field.

        Args:
            external_ids: List of external IDs to look up

        Returns:
            Dict mapping external_id -> work item (or None if not found)

        Raises:
            AzureDevOpsAPIError: If query fails
        """
        if not external_ids:
            return {}

        self.logger.debug(f"Looking up {len(external_ids)} work items by external IDs")

        # Query work items with matching tags
        # We store beads ID as a tag in format "beads:ID"
        results: dict[str, AzureDevOpsWorkItem | None] = {
            eid: None for eid in external_ids
        }

        # Build WIQL query to find work items with beads tags
        wiql = f"""
        SELECT [System.Id]
        FROM WorkItems
        WHERE [System.TeamProject] = '{self.project}'
        AND [System.Tags] CONTAINS 'beads:'
        """

        work_items = self.query_work_items(wiql)

        # Match work items to external IDs by parsing tags
        for work_item in work_items:
            tags = work_item.get("fields", {}).get("System.Tags", "")
            if tags:
                for tag in tags.split(";"):
                    tag = tag.strip()
                    if tag.startswith("beads:"):
                        beads_id = tag[6:]  # Remove "beads:" prefix
                        if beads_id in results:
                            results[beads_id] = work_item

        found_count = sum(1 for v in results.values() if v is not None)
        self.logger.debug(f"Found {found_count} of {len(external_ids)} work items")
        return results

    # =========================================================================
    # Work Item Type and Workflow State Methods
    # =========================================================================

    def get_work_item_types(self) -> list[dict[str, Any]]:
        """Get all work item types available in the project.

        Returns:
            List of work item type definitions

        Raises:
            AzureDevOpsAPIError: If fetch fails
        """
        self.logger.debug("Fetching work item types")

        endpoint = "wit/workitemtypes"
        data = self.get(endpoint)

        work_item_types = data.get("value", [])
        self.logger.info(f"Fetched {len(work_item_types)} work item types")
        return work_item_types

    def get_work_item_type(self, type_name: str) -> dict[str, Any]:
        """Get a specific work item type definition.

        Args:
            type_name: Work item type name (e.g., "Task", "Bug", "User Story")

        Returns:
            Work item type definition

        Raises:
            AzureDevOpsAPIError: If fetch fails
        """
        self.logger.debug(f"Fetching work item type: {type_name}")

        endpoint = f"wit/workitemtypes/{type_name}"
        data = self.get(endpoint)

        self.logger.debug(f"Fetched work item type: {type_name}")
        return data

    def get_workflow_states(
        self, work_item_type: str
    ) -> dict[str, str]:
        """Get workflow states for a work item type.

        Args:
            work_item_type: Work item type name (e.g., "Task", "Bug")

        Returns:
            Dictionary mapping state name to state category
            (Proposed, InProgress, Resolved, Completed, Removed)

        Raises:
            AzureDevOpsAPIError: If fetch fails
        """
        self.logger.debug(f"Fetching workflow states for {work_item_type}")

        endpoint = f"wit/workitemtypes/{work_item_type}/states"
        data = self.get(endpoint)

        states = data.get("value", [])
        # Map state name to category (useful for sync logic)
        state_mapping = {
            state["name"]: state.get("category", "Unknown")
            for state in states
        }

        self.logger.info(
            f"Fetched {len(state_mapping)} workflow states for {work_item_type}"
        )
        return state_mapping

    def get_all_workflow_states(self) -> dict[str, dict[str, str]]:
        """Get workflow states for all work item types in the project.

        Returns:
            Dictionary mapping work item type -> (state name -> category)

        Raises:
            AzureDevOpsAPIError: If fetch fails
        """
        self.logger.debug("Fetching workflow states for all work item types")

        work_item_types = self.get_work_item_types()
        all_states: dict[str, dict[str, str]] = {}

        for wit in work_item_types:
            type_name = wit.get("name", "")
            if type_name:
                try:
                    states = self.get_workflow_states(type_name)
                    all_states[type_name] = states
                except AzureDevOpsAPIError as e:
                    self.logger.warning(
                        f"Failed to fetch states for {type_name}: {e}"
                    )

        self.logger.info(
            f"Fetched workflow states for {len(all_states)} work item types"
        )
        return all_states

    def get_process_template(self) -> dict[str, Any]:
        """Get the process template for the project.

        This helps identify which process (Agile, Scrum, Basic, CMMI)
        the project uses, which determines available work item types.

        Returns:
            Process template information

        Raises:
            AzureDevOpsAPIError: If fetch fails
        """
        self.logger.debug("Fetching process template")

        # First get project properties to find the process template ID
        endpoint = f"projects/{self.project}/properties"
        data = self.get(endpoint, use_org_url=True)

        properties = data.get("value", [])
        process_id = None
        for prop in properties:
            if prop.get("name") == "System.ProcessTemplateType":
                process_id = prop.get("value")
                break

        if not process_id:
            self.logger.warning("Could not determine process template")
            return {"name": "Unknown", "id": None}

        # Fetch process details
        process_endpoint = f"process/processes/{process_id}"
        process_data = self.get(process_endpoint, use_org_url=True)

        self.logger.info(f"Project uses process: {process_data.get('name')}")
        return process_data

    # =========================================================================
    # Work Item Link Methods
    # =========================================================================

    def add_work_item_link(
        self,
        work_item_id: int,
        target_work_item_id: int,
        link_type: str = "System.LinkTypes.Hierarchy-Forward",
        comment: str | None = None,
    ) -> AzureDevOpsWorkItem:
        """Add a link between two work items.

        Common link types:
        - System.LinkTypes.Hierarchy-Forward: Parent -> Child
        - System.LinkTypes.Hierarchy-Reverse: Child -> Parent
        - System.LinkTypes.Related: Related items
        - System.LinkTypes.Dependency-Forward: Predecessor
        - System.LinkTypes.Dependency-Reverse: Successor

        Args:
            work_item_id: Source work item ID
            target_work_item_id: Target work item ID to link to
            link_type: Type of link relationship
            comment: Optional comment for the link

        Returns:
            Updated work item data

        Raises:
            AzureDevOpsAPIError: If link creation fails
        """
        self.logger.debug(
            f"Adding {link_type} link from #{work_item_id} to #{target_work_item_id}"
        )

        operations = [
            {
                "op": "add",
                "path": "/relations/-",
                "value": {
                    "rel": link_type,
                    "url": f"{self.org_url}/wit/workitems/{target_work_item_id}",
                    "attributes": {"comment": comment or ""},
                },
            }
        ]

        endpoint = f"wit/workitems/{work_item_id}"
        data = self.patch(endpoint, json=operations)

        self.logger.info(
            f"Added {link_type} link from #{work_item_id} to #{target_work_item_id}"
        )
        return data  # type: ignore[return-value]

    def set_parent(
        self,
        work_item_id: int,
        parent_id: int,
        comment: str | None = None,
    ) -> AzureDevOpsWorkItem:
        """Set the parent of a work item.

        Args:
            work_item_id: Child work item ID
            parent_id: Parent work item ID
            comment: Optional comment for the link

        Returns:
            Updated work item data

        Raises:
            AzureDevOpsAPIError: If operation fails
        """
        return self.add_work_item_link(
            work_item_id,
            parent_id,
            link_type="System.LinkTypes.Hierarchy-Reverse",
            comment=comment or "Parent work item",
        )

    def add_child(
        self,
        work_item_id: int,
        child_id: int,
        comment: str | None = None,
    ) -> AzureDevOpsWorkItem:
        """Add a child to a work item.

        Args:
            work_item_id: Parent work item ID
            child_id: Child work item ID
            comment: Optional comment for the link

        Returns:
            Updated work item data

        Raises:
            AzureDevOpsAPIError: If operation fails
        """
        return self.add_work_item_link(
            work_item_id,
            child_id,
            link_type="System.LinkTypes.Hierarchy-Forward",
            comment=comment or "Child work item",
        )

    def remove_work_item_link(
        self,
        work_item_id: int,
        relation_index: int,
    ) -> AzureDevOpsWorkItem:
        """Remove a link from a work item by relation index.

        To find the relation index, first fetch the work item with
        expand="Relations" and find the index of the relation to remove.

        Args:
            work_item_id: Work item ID
            relation_index: Index of the relation to remove

        Returns:
            Updated work item data

        Raises:
            AzureDevOpsAPIError: If operation fails
        """
        self.logger.debug(
            f"Removing relation index {relation_index} from work item #{work_item_id}"
        )

        operations = [
            {
                "op": "remove",
                "path": f"/relations/{relation_index}",
            }
        ]

        endpoint = f"wit/workitems/{work_item_id}"
        data = self.patch(endpoint, json=operations)

        self.logger.info(
            f"Removed relation index {relation_index} from work item #{work_item_id}"
        )
        return data  # type: ignore[return-value]

    def get_work_item_relations(
        self,
        work_item_id: int,
    ) -> list[dict[str, Any]]:
        """Get all relations/links for a work item.

        Args:
            work_item_id: Work item ID

        Returns:
            List of relation objects with rel, url, and attributes

        Raises:
            AzureDevOpsAPIError: If fetch fails
        """
        work_item = self.get_work_item(work_item_id, expand="Relations")
        return work_item.get("relations", [])  # type: ignore[return-value]

    def get_children(self, work_item_id: int) -> list[int]:
        """Get IDs of all child work items.

        Args:
            work_item_id: Parent work item ID

        Returns:
            List of child work item IDs

        Raises:
            AzureDevOpsAPIError: If fetch fails
        """
        relations = self.get_work_item_relations(work_item_id)
        children: list[int] = []

        for rel in relations:
            if rel.get("rel") == "System.LinkTypes.Hierarchy-Forward":
                # Extract ID from URL like ".../wit/workitems/123"
                url = rel.get("url", "")
                if "/wit/workitems/" in url:
                    try:
                        child_id = int(url.split("/wit/workitems/")[-1])
                        children.append(child_id)
                    except ValueError:
                        pass

        self.logger.debug(f"Work item #{work_item_id} has {len(children)} children")
        return children

    def get_parent(self, work_item_id: int) -> int | None:
        """Get the parent work item ID.

        Args:
            work_item_id: Child work item ID

        Returns:
            Parent work item ID or None if no parent

        Raises:
            AzureDevOpsAPIError: If fetch fails
        """
        relations = self.get_work_item_relations(work_item_id)

        for rel in relations:
            if rel.get("rel") == "System.LinkTypes.Hierarchy-Reverse":
                url = rel.get("url", "")
                if "/wit/workitems/" in url:
                    try:
                        return int(url.split("/wit/workitems/")[-1])
                    except ValueError:
                        pass

        return None

    # =========================================================================
    # Tag/Label Methods
    # =========================================================================

    def get_tags(self, work_item_id: int) -> list[str]:
        """Get tags for a work item.

        Args:
            work_item_id: Work item ID

        Returns:
            List of tag strings

        Raises:
            AzureDevOpsAPIError: If fetch fails
        """
        work_item = self.get_work_item(work_item_id)
        tags_str = work_item.get("fields", {}).get("System.Tags", "")
        if not tags_str:
            return []
        return [tag.strip() for tag in tags_str.split(";") if tag.strip()]

    def add_tag(self, work_item_id: int, tag: str) -> AzureDevOpsWorkItem:
        """Add a tag to a work item.

        Args:
            work_item_id: Work item ID
            tag: Tag to add

        Returns:
            Updated work item data

        Raises:
            AzureDevOpsAPIError: If operation fails
        """
        current_tags = self.get_tags(work_item_id)
        if tag not in current_tags:
            current_tags.append(tag)
            new_tags = "; ".join(current_tags)
            return self.update_work_item(work_item_id, tags=new_tags)
        # Tag already exists, return current state
        return self.get_work_item(work_item_id)  # type: ignore[return-value]

    def remove_tag(self, work_item_id: int, tag: str) -> AzureDevOpsWorkItem:
        """Remove a tag from a work item.

        Args:
            work_item_id: Work item ID
            tag: Tag to remove

        Returns:
            Updated work item data

        Raises:
            AzureDevOpsAPIError: If operation fails
        """
        current_tags = self.get_tags(work_item_id)
        if tag in current_tags:
            current_tags.remove(tag)
            new_tags = "; ".join(current_tags) if current_tags else ""
            return self.update_work_item(work_item_id, tags=new_tags)
        # Tag doesn't exist, return current state
        return self.get_work_item(work_item_id)  # type: ignore[return-value]

    def set_tags(self, work_item_id: int, tags: list[str]) -> AzureDevOpsWorkItem:
        """Set all tags for a work item (replaces existing tags).

        Args:
            work_item_id: Work item ID
            tags: List of tags to set

        Returns:
            Updated work item data

        Raises:
            AzureDevOpsAPIError: If operation fails
        """
        tags_str = "; ".join(tags) if tags else ""
        return self.update_work_item(work_item_id, tags=tags_str)
