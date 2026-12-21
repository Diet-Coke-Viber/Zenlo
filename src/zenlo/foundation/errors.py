"""Shared errors for ZENLO."""

from __future__ import annotations


class ZenloError(Exception):
    """Base class for expected ZENLO failures."""


class ConfigError(ZenloError):
    """Invalid or missing configuration."""


class ProjectNotFoundError(ZenloError):
    """The selected directory is not an initialized ZENLO project."""


class ProjectAlreadyInitializedError(ZenloError):
    """The selected directory already contains ZENLO data."""


class DatabaseError(ZenloError):
    """A database operation failed."""


class SchemaVersionError(ZenloError):
    """The database schema is missing or newer than this application."""


class StorageBudgetExceeded(ZenloError):
    """A write would exceed the hard project storage cap."""

    def __init__(self, requested: int, available: int, message: str | None = None) -> None:
        self.requested = requested
        self.available = available
        detail = message or (
            f"storage budget exceeded: requested {requested} bytes, available {available} bytes"
        )
        super().__init__(detail)


class PathSecurityError(ZenloError):
    """A path escaped its allowed root or used an unsafe form."""


class ExportError(ZenloError):
    """Visualization export failed."""


class ExportLimitError(ExportError):
    """A complete single-file export would be too large to be usable."""

    def __init__(
        self,
        message: str,
        *,
        nodes: int | None = None,
        edges: int | None = None,
        size_bytes: int | None = None,
        limit: int | None = None,
    ) -> None:
        super().__init__(message)
        self.nodes = nodes
        self.edges = edges
        self.size_bytes = size_bytes
        self.limit = limit


class ScanError(ZenloError):
    """Source discovery or parsing failed for a project."""


class QueryError(ZenloError):
    """A query is invalid or names a missing graph object."""


class GraphError(ZenloError):
    """Graph construction failed because extracted facts were inconsistent."""
