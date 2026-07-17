"""Public exceptions raised by ContextCore."""


class ContextCoreError(Exception):
    """Base exception for ContextCore operations."""


class ContextObjectNotFound(ContextCoreError):
    """Raised when a requested context object does not exist."""


class ContextObjectConflict(ContextCoreError):
    """Raised when a context object ID already exists."""


class InvalidContextData(ContextCoreError, ValueError):
    """Raised when object data cannot be represented as a JSON object."""
