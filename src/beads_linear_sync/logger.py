"""Logging configuration for beads-linear-sync.

This module provides centralized logging configuration for the package,
supporting both normal (INFO) and verbose (DEBUG) modes.
"""

import logging
import sys
from typing import Any


def setup_logger(name: str = "beads_linear_sync", verbose: bool = False) -> logging.Logger:
    """Configure and return a logger for the package.

    Args:
        name: Logger name (default: "beads_linear_sync")
        verbose: If True, set log level to DEBUG; otherwise INFO

    Returns:
        Configured Logger instance
    """
    logger = logging.getLogger(name)

    # Set log level based on verbose flag
    log_level = logging.DEBUG if verbose else logging.INFO
    logger.setLevel(log_level)

    # Avoid duplicate handlers if logger is already configured
    if logger.handlers:
        return logger

    # Create console handler
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(log_level)

    # Create formatter with timestamp, level, and message
    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    handler.setFormatter(formatter)

    # Add handler to logger
    logger.addHandler(handler)

    # Prevent propagation to root logger to avoid duplicate messages
    logger.propagate = False

    return logger


def get_logger(name: str = "beads_linear_sync") -> logging.Logger:
    """Get an existing logger instance.

    Args:
        name: Logger name (default: "beads_linear_sync")

    Returns:
        Logger instance
    """
    return logging.getLogger(name)


class LoggerMixin:
    """Mixin class that provides logging capabilities to any class.

    Usage:
        class MyClass(LoggerMixin):
            def __init__(self):
                self._init_logger()

            def my_method(self):
                self.logger.info("Doing something")
    """

    def _init_logger(self, logger_name: str | None = None, verbose: bool = False) -> None:
        """Initialize logger for the class.

        Args:
            logger_name: Custom logger name (default: class name)
            verbose: Enable verbose logging
        """
        name = logger_name or f"beads_linear_sync.{self.__class__.__name__}"
        self.logger = setup_logger(name, verbose)


# Package-level logger functions for convenience
_default_logger: logging.Logger | None = None


def init_package_logger(verbose: bool = False) -> None:
    """Initialize the package-level logger.

    Args:
        verbose: Enable verbose logging
    """
    global _default_logger
    _default_logger = setup_logger("beads_linear_sync", verbose)


def debug(msg: str, *args: Any, **kwargs: Any) -> None:
    """Log a debug message."""
    if _default_logger:
        _default_logger.debug(msg, *args, **kwargs)


def info(msg: str, *args: Any, **kwargs: Any) -> None:
    """Log an info message."""
    if _default_logger:
        _default_logger.info(msg, *args, **kwargs)


def warning(msg: str, *args: Any, **kwargs: Any) -> None:
    """Log a warning message."""
    if _default_logger:
        _default_logger.warning(msg, *args, **kwargs)


def error(msg: str, *args: Any, **kwargs: Any) -> None:
    """Log an error message."""
    if _default_logger:
        _default_logger.error(msg, *args, **kwargs)


def critical(msg: str, *args: Any, **kwargs: Any) -> None:
    """Log a critical message."""
    if _default_logger:
        _default_logger.critical(msg, *args, **kwargs)
