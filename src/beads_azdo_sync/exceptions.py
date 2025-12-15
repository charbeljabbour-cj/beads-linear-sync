"""Custom exceptions for beads-azdo-sync.

This module defines custom exception classes for the package,
providing better error handling and categorization of failures.
"""


class SyncError(Exception):
    """Base exception for all sync-related errors.

    All custom exceptions in this package should inherit from this class.
    """

    def __init__(self, message: str, cause: Exception | None = None) -> None:
        """Initialize SyncError.

        Args:
            message: Error message describing what went wrong
            cause: Optional underlying exception that caused this error
        """
        super().__init__(message)
        self.message = message
        self.cause = cause

    def __str__(self) -> str:
        """Return string representation of the error."""
        if self.cause:
            return f"{self.message} (caused by: {self.cause})"
        return self.message


class BeadsError(SyncError):
    """Exception raised for Beads-specific errors.

    This includes errors reading/writing Beads JSONL files,
    parsing Beads metadata, or processing Beads issue data.
    """

    pass


class LinearSyncError(SyncError):
    """Exception raised for Linear synchronization errors.

    This includes errors during the sync process such as:
    - State management failures
    - Mapping errors between Beads and Linear
    - Sync conflict resolution issues

    Note: This is separate from LinearAPIError which handles
    direct API communication failures.

    DEPRECATED: Use AzureDevOpsSyncError instead.
    """

    pass


class AzureDevOpsSyncError(SyncError):
    """Exception raised for Azure DevOps synchronization errors.

    This includes errors during the sync process such as:
    - State management failures
    - Mapping errors between Beads and Azure DevOps
    - Sync conflict resolution issues

    Note: This is separate from AzureDevOpsAPIError which handles
    direct API communication failures.
    """

    pass


class ConfigurationError(SyncError):
    """Exception raised for configuration-related errors.

    This includes missing environment variables, invalid settings,
    or misconfigured paths.
    """

    pass


class ValidationError(SyncError):
    """Exception raised for data validation errors.

    This includes invalid issue data, malformed fields,
    or constraint violations.
    """

    pass
