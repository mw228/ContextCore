"""Domain model for generic context objects."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from .exceptions import InvalidContextData


def utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def normalize_data(data: Mapping[str, Any]) -> dict[str, Any]:
    """Validate JSON object data and return a detached, normalized copy."""
    if not isinstance(data, Mapping):
        raise InvalidContextData("data must be a mapping")
    _validate_keys(data)
    try:
        serialized = json.dumps(data, allow_nan=False, separators=(",", ":"))
        normalized = json.loads(serialized)
    except (TypeError, ValueError) as error:
        raise InvalidContextData("data must contain only JSON-compatible values") from error
    return normalized


def _validate_keys(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            if not isinstance(key, str):
                raise InvalidContextData("all object keys must be strings")
            _validate_keys(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _validate_keys(child)


@dataclass(frozen=True, slots=True)
class ContextObject:
    """An application-owned JSON object with engine-owned identity and timestamps."""

    data: Mapping[str, Any] = field(default_factory=dict)
    type: str | None = None
    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("id must be a non-empty string")
        if self.type is not None:
            if not isinstance(self.type, str) or not self.type.strip():
                raise ValueError("type must be a non-empty string or None")
            object.__setattr__(self, "type", self.type.strip())
        if self.created_at.tzinfo is None or self.updated_at.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        object.__setattr__(self, "data", normalize_data(self.data))
        object.__setattr__(self, "created_at", self.created_at.astimezone(timezone.utc))
        object.__setattr__(self, "updated_at", self.updated_at.astimezone(timezone.utc))
