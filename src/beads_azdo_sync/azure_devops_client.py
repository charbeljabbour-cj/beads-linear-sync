"""Azure DevOps REST API client for Beads sync."""

from __future__ import annotations

import base64
import os
from typing import Any

import httpx

from .exceptions import ConfigurationError
from .logger import get_logger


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
