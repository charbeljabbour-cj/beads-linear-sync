"""Linear GraphQL API client for Beads sync."""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any, NotRequired, TypedDict

import httpx

from .exceptions import ConfigurationError
from .logger import get_logger


class LinearTeam(TypedDict):
    """Linear team data."""

    id: str
    key: str
    name: str


class LinearProject(TypedDict):
    """Linear project data."""

    id: str
    name: str
    slugId: str
    state: str


class LinearViewer(TypedDict):
    """Linear viewer (authenticated user) data."""

    id: str
    name: str
    email: str


class LinearIssue(TypedDict):
    """Linear issue response data."""

    id: str
    identifier: str
    url: str
    title: str
    description: str | None
    updatedAt: str
    state: LinearState


class LinearState(TypedDict):
    """Linear workflow state."""

    id: str
    name: str


class IssueCreateInput(TypedDict):
    """Input for creating a Linear issue."""

    title: str
    description: str
    teamId: str
    stateId: NotRequired[str]
    projectId: NotRequired[str]
    priority: NotRequired[int]


class IssueUpdateInput(TypedDict):
    """Input for updating a Linear issue."""

    title: NotRequired[str]
    description: NotRequired[str]
    stateId: NotRequired[str]
    priority: NotRequired[int]


class LinearAPIError(Exception):
    """Raised when Linear API returns an error."""

    pass


class LinearClient:
    """Client for interacting with Linear's GraphQL API."""

    API_URL = "https://api.linear.app/graphql"

    def __init__(
        self,
        api_key: str | None = None,
        team_id: str | None = None,
        project_id: str | None = None,
        use_config: bool = True,
    ) -> None:
        """Initialize Linear client.

        Args:
            api_key: Linear API key (defaults to config/env var)
            team_id: Linear team ID (defaults to config/env var)
            project_id: Linear project ID (defaults to config/env var)
            use_config: Whether to use the config system for defaults (default True)

        Raises:
            ConfigurationError: If api_key is not provided and not in config/env
        """
        self.logger = get_logger(f"{__name__}.LinearClient")

        # Get values from config system or fall back to env vars
        if use_config:
            from .config import get_config

            config = get_config()
            self.api_key = (
                api_key or config.get_linear_api_key() or os.environ.get("LINEAR_API_KEY")
            )
            self.team_id = (
                team_id or config.get_linear_team_id() or os.environ.get("LINEAR_TEAM_ID")
            )
            self.team_key = config.get_linear_team_key() or os.environ.get("LINEAR_TEAM_KEY")
            self.project_id = (
                project_id or config.get_linear_project_id() or os.environ.get("LINEAR_PROJECT_ID")
            )
        else:
            # Direct env var access (for testing or explicit control)
            self.api_key = api_key or os.environ.get("LINEAR_API_KEY")
            self.team_id = team_id or os.environ.get("LINEAR_TEAM_ID")
            self.team_key = os.environ.get("LINEAR_TEAM_KEY")
            self.project_id = project_id or os.environ.get("LINEAR_PROJECT_ID")

        if not self.api_key:
            self.logger.error("Linear API key not provided")
            raise ConfigurationError(
                "Linear API key required. Set via:\n"
                "  - LINEAR_API_KEY environment variable\n"
                "  - beads-linear-sync config set linear_api_key YOUR_KEY\n"
                "  - api_key constructor argument"
            )

        self.logger.debug(
            f"Initialized LinearClient (team_id={self.team_id}, "
            f"team_key={self.team_key}, project_id={self.project_id})"
        )

        self.client = httpx.Client(timeout=30.0)

    def __enter__(self) -> LinearClient:
        """Context manager entry."""
        return self

    def __exit__(self, *args: Any) -> None:
        """Context manager exit - cleanup client."""
        self.client.close()

    def close(self) -> None:
        """Close the HTTP client."""
        self.client.close()

    def _graphql(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute a GraphQL query against Linear API.

        Args:
            query: GraphQL query or mutation
            variables: Query variables

        Returns:
            GraphQL response data

        Raises:
            LinearAPIError: If the API returns errors or request fails
        """
        # api_key is guaranteed to be non-None by __init__ validation
        assert self.api_key is not None
        headers: dict[str, str] = {
            "Authorization": self.api_key,
            "Content-Type": "application/json",
        }

        payload: dict[str, Any] = {"query": query}
        if variables:
            payload["variables"] = variables

        self.logger.debug(f"Executing GraphQL query with variables: {variables}")

        try:
            response = self.client.post(self.API_URL, json=payload, headers=headers)
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            self.logger.error(f"HTTP error {e.response.status_code}: {e.response.text}")
            raise LinearAPIError(f"HTTP error: {e.response.status_code} - {e.response.text}") from e
        except httpx.RequestError as e:
            self.logger.error(f"Request failed: {e}")
            raise LinearAPIError(f"Request failed: {e}") from e

        data = response.json()

        if "errors" in data:
            errors = data["errors"]
            error_messages = [err.get("message", str(err)) for err in errors]
            self.logger.error(f"GraphQL errors: {error_messages}")
            raise LinearAPIError(f"GraphQL errors: {', '.join(error_messages)}")

        self.logger.debug("GraphQL query executed successfully")
        return data.get("data", {})

    def get_team_id(self) -> str:
        """Get or resolve the team ID.

        Returns:
            Team ID

        Raises:
            ConfigurationError: If team_id and team_key are both not set
            LinearAPIError: If team_key cannot be resolved
        """
        if self.team_id:
            return self.team_id

        if not self.team_key:
            self.logger.error("Neither team_id nor team_key provided")
            raise ConfigurationError("Either team_id or team_key must be provided")

        # Resolve team key to ID
        self.logger.debug(f"Resolving team key '{self.team_key}' to team ID")
        query = """
        query Teams {
            teams {
                nodes {
                    id
                    key
                }
            }
        }
        """

        data = self._graphql(query)
        teams = data.get("teams", {}).get("nodes", [])

        for team in teams:
            if team.get("key") == self.team_key:
                self.team_id = team["id"]
                self.logger.info(f"Resolved team key '{self.team_key}' to ID: {self.team_id}")
                return self.team_id

        self.logger.error(f"Team with key '{self.team_key}' not found")
        raise LinearAPIError(f"Team with key '{self.team_key}' not found")

    def get_workflow_states(self) -> dict[str, str]:
        """Fetch team workflow states and return name->id mapping.

        Returns:
            Dictionary mapping state name to state ID

        Raises:
            LinearAPIError: If API request fails
        """
        team_id = self.get_team_id()

        self.logger.debug(f"Fetching workflow states for team {team_id}")

        query = """
        query TeamStates($teamId: String!) {
            team(id: $teamId) {
                states {
                    nodes {
                        id
                        name
                    }
                }
            }
        }
        """

        data = self._graphql(query, {"teamId": team_id})
        team_data = data.get("team")

        if not team_data:
            self.logger.error(f"Team {team_id} not found")
            raise LinearAPIError(f"Team {team_id} not found")

        states = team_data.get("states", {}).get("nodes", [])
        state_mapping = {state["name"]: state["id"] for state in states}
        self.logger.info(f"Fetched {len(state_mapping)} workflow states")
        return state_mapping

    def create_issue(
        self,
        title: str,
        description: str = "",
        state_id: str | None = None,
        priority: int | None = None,
    ) -> LinearIssue:
        """Create a new Linear issue.

        Args:
            title: Issue title
            description: Issue description
            state_id: Workflow state ID (optional)
            priority: Issue priority 0-4 (optional)

        Returns:
            Created issue data

        Raises:
            LinearAPIError: If creation fails
        """
        team_id = self.get_team_id()

        self.logger.debug(f"Creating issue: '{title}' (team={team_id})")

        input_data: IssueCreateInput = {
            "title": title,
            "description": description,
            "teamId": team_id,
        }

        if state_id:
            input_data["stateId"] = state_id

        if self.project_id:
            input_data["projectId"] = self.project_id

        if priority is not None:
            input_data["priority"] = priority

        mutation = """
        mutation IssueCreate($input: IssueCreateInput!) {
            issueCreate(input: $input) {
                issue {
                    id
                    identifier
                    url
                    title
                    description
                    updatedAt
                    state {
                        id
                        name
                    }
                }
            }
        }
        """

        data = self._graphql(mutation, {"input": input_data})
        issue_data = data.get("issueCreate", {}).get("issue")

        if not issue_data:
            self.logger.error("Failed to create issue - no issue data returned")
            raise LinearAPIError("Failed to create issue - no issue data returned")

        self.logger.info(f"Created issue {issue_data['identifier']} (ID: {issue_data['id']})")
        return issue_data  # type: ignore[return-value]

    def update_issue(
        self,
        issue_id: str,
        title: str | None = None,
        description: str | None = None,
        state_id: str | None = None,
        priority: int | None = None,
    ) -> LinearIssue:
        """Update an existing Linear issue.

        Args:
            issue_id: Linear issue ID
            title: New title (optional)
            description: New description (optional)
            state_id: New state ID (optional)
            priority: New priority 0-4 (optional)

        Returns:
            Updated issue data

        Raises:
            LinearAPIError: If update fails
        """
        input_data: IssueUpdateInput = {}

        if title is not None:
            input_data["title"] = title

        if description is not None:
            input_data["description"] = description

        if state_id is not None:
            input_data["stateId"] = state_id

        if priority is not None:
            input_data["priority"] = priority

        if not input_data:
            self.logger.error("No fields provided for update")
            raise ValueError("At least one field must be provided for update")

        self.logger.debug(f"Updating issue {issue_id}: {list(input_data.keys())}")

        mutation = """
        mutation IssueUpdate($id: String!, $input: IssueUpdateInput!) {
            issueUpdate(id: $id, input: $input) {
                issue {
                    id
                    identifier
                    url
                    title
                    description
                    updatedAt
                    state {
                        id
                        name
                    }
                }
            }
        }
        """

        data = self._graphql(mutation, {"id": issue_id, "input": input_data})
        issue_data = data.get("issueUpdate", {}).get("issue")

        if not issue_data:
            self.logger.error("Failed to update issue - no issue data returned")
            raise LinearAPIError("Failed to update issue - no issue data returned")

        self.logger.info(f"Updated issue {issue_data['identifier']}")
        return issue_data  # type: ignore[return-value]

    def fetch_issues_updated_since(
        self,
        updated_after: datetime,
        limit: int = 100,
    ) -> list[LinearIssue]:
        """Fetch issues updated since a given timestamp.

        Args:
            updated_after: Fetch issues updated after this datetime
            limit: Maximum number of issues per page (default 100)

        Returns:
            List of issue data

        Raises:
            LinearAPIError: If fetch fails
        """
        team_id = self.get_team_id()
        all_issues: list[LinearIssue] = []

        # Format datetime to ISO 8601 string
        updated_after_str = updated_after.isoformat()

        self.logger.debug(f"Fetching issues updated since {updated_after_str}")

        query = """
        query IssuesUpdatedSince($teamId: String!, $updatedAfter: DateTime!, $first: Int!, $after: String) {
            issues(
                filter: {
                    team: { id: { eq: $teamId } }
                    updatedAt: { gte: $updatedAfter }
                }
                first: $first
                after: $after
            ) {
                nodes {
                    id
                    identifier
                    title
                    description
                    url
                    updatedAt
                    state {
                        id
                        name
                    }
                }
                pageInfo {
                    hasNextPage
                    endCursor
                }
            }
        }
        """

        cursor: str | None = None
        has_next_page = True
        page_count = 0

        while has_next_page:
            page_count += 1
            variables: dict[str, Any] = {
                "teamId": team_id,
                "updatedAfter": updated_after_str,
                "first": limit,
            }
            if cursor:
                variables["after"] = cursor

            self.logger.debug(f"Fetching page {page_count}")
            data = self._graphql(query, variables)
            issues_data = data.get("issues", {})

            nodes = issues_data.get("nodes", [])
            all_issues.extend(nodes)
            self.logger.debug(f"Page {page_count}: {len(nodes)} issues")

            page_info = issues_data.get("pageInfo", {})
            has_next_page = page_info.get("hasNextPage", False)
            cursor = page_info.get("endCursor")

        self.logger.info(f"Fetched {len(all_issues)} issues updated since {updated_after_str}")
        return all_issues  # type: ignore[return-value]

    def verify_api_key(self) -> LinearViewer:
        """Verify the API key by fetching the authenticated user.

        Returns:
            Viewer (authenticated user) data

        Raises:
            LinearAPIError: If API key is invalid or request fails
        """
        self.logger.debug("Verifying API key...")

        query = """
        query Viewer {
            viewer {
                id
                name
                email
            }
        }
        """

        data = self._graphql(query)
        viewer = data.get("viewer")

        if not viewer:
            self.logger.error("Failed to verify API key - no viewer data")
            raise LinearAPIError("Invalid API key or unable to fetch user data")

        self.logger.info(f"Verified API key for: {viewer.get('name')} ({viewer.get('email')})")
        return viewer  # type: ignore[return-value]

    def get_teams(self) -> list[LinearTeam]:
        """Fetch all teams accessible to the authenticated user.

        Returns:
            List of teams

        Raises:
            LinearAPIError: If request fails
        """
        self.logger.debug("Fetching teams...")

        query = """
        query Teams {
            teams {
                nodes {
                    id
                    key
                    name
                }
            }
        }
        """

        data = self._graphql(query)
        teams = data.get("teams", {}).get("nodes", [])
        self.logger.info(f"Fetched {len(teams)} teams")
        return teams  # type: ignore[return-value]

    def get_projects(self, team_id: str | None = None) -> list[LinearProject]:
        """Fetch all projects, optionally filtered by team.

        Args:
            team_id: Optional team ID to filter projects

        Returns:
            List of projects

        Raises:
            LinearAPIError: If request fails
        """
        self.logger.debug(f"Fetching projects (team_id={team_id})...")

        # Query with or without team filter
        if team_id:
            query = """
            query TeamProjects($teamId: String!) {
                team(id: $teamId) {
                    projects {
                        nodes {
                            id
                            name
                            slugId
                            state
                        }
                    }
                }
            }
            """
            data = self._graphql(query, {"teamId": team_id})
            team_data = data.get("team")
            if not team_data:
                self.logger.warning(f"Team {team_id} not found")
                return []
            projects = team_data.get("projects", {}).get("nodes", [])
        else:
            query = """
            query Projects {
                projects {
                    nodes {
                        id
                        name
                        slugId
                        state
                    }
                }
            }
            """
            data = self._graphql(query)
            projects = data.get("projects", {}).get("nodes", [])

        # Filter to only active projects
        active_projects = [p for p in projects if p.get("state") != "completed"]
        self.logger.info(f"Fetched {len(active_projects)} active projects")
        return active_projects  # type: ignore[return-value]
