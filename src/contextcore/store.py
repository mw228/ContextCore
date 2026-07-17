"""SQLite-backed storage for generic context objects."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Mapping

from .exceptions import ContextObjectConflict, ContextObjectNotFound
from .models import ContextObject, utc_now


_UNSET = object()


class ContextStore:
    """Create, retrieve, update, delete, list, and search context objects."""

    def __init__(self, database: str | Path = "contextcore.db") -> None:
        self.database = str(database)
        self._closed = False
        self._memory_connection: sqlite3.Connection | None = None
        if self.database == ":memory:":
            self._memory_connection = self._new_connection()
        self._initialize()

    def _new_connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.create_function("casefold", 1, _casefold, deterministic=True)
        return connection

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._closed:
            raise RuntimeError("ContextStore is closed")
        if self._memory_connection is not None:
            yield self._memory_connection
            return
        connection = self._new_connection()
        try:
            yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connect() as connection:
            try:
                connection.execute("SELECT json_valid('{}'), json_type('{}')").fetchone()
            except sqlite3.OperationalError as error:
                raise RuntimeError(
                    "ContextCore requires SQLite with JSON function support"
                ) from error
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS context_objects (
                    id TEXT PRIMARY KEY,
                    type TEXT,
                    data TEXT NOT NULL
                        CHECK (json_valid(data) AND json_type(data) = 'object'),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_context_objects_created_at
                    ON context_objects(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_context_objects_updated_at
                    ON context_objects(updated_at DESC);
                """
            )
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(context_objects)")
            }
            if "type" not in columns:
                connection.execute("ALTER TABLE context_objects ADD COLUMN type TEXT")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_context_objects_type ON context_objects(type)"
            )
            connection.commit()

    def create(
        self,
        data: Mapping[str, Any],
        *,
        type: str | None = None,
        object_id: str | None = None,
    ) -> ContextObject:
        """Create and persist a context object."""
        arguments: dict[str, Any] = {"data": data, "type": type}
        if object_id is not None:
            arguments["id"] = object_id
        context_object = ContextObject(**arguments)
        values = self._to_values(context_object)
        try:
            with self._connect() as connection:
                connection.execute(
                    """INSERT INTO context_objects
                       (id, type, data, created_at, updated_at)
                       VALUES (:id, :type, :data, :created_at, :updated_at)""",
                    values,
                )
                connection.commit()
        except sqlite3.IntegrityError as error:
            raise ContextObjectConflict(
                f"A context object with ID {context_object.id!r} already exists"
            ) from error
        return context_object

    def get(self, object_id: str) -> ContextObject:
        """Return one context object by ID."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM context_objects WHERE id = ?", (object_id,)
            ).fetchone()
        if row is None:
            raise ContextObjectNotFound(f"No context object with ID {object_id!r}")
        return self._from_row(row)

    def update(
        self,
        object_id: str,
        data: Mapping[str, Any],
        *,
        type: str | None | object = _UNSET,
    ) -> ContextObject:
        """Replace an object's complete data document and optionally its type."""
        candidate_type = None if type is _UNSET else type
        candidate = ContextObject(data=data, type=candidate_type)  # type: ignore[arg-type]
        updated_at = utc_now()
        serialized = self._serialize_data(candidate.data)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT type, created_at FROM context_objects WHERE id = ?", (object_id,)
            ).fetchone()
            if row is None:
                raise ContextObjectNotFound(f"No context object with ID {object_id!r}")
            stored_type = row["type"] if type is _UNSET else candidate.type
            connection.execute(
                """UPDATE context_objects
                   SET type = ?, data = ?, updated_at = ?
                   WHERE id = ?""",
                (stored_type, serialized, updated_at.isoformat(), object_id),
            )
            connection.commit()
        return ContextObject(
            id=object_id,
            type=stored_type,
            data=candidate.data,
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=updated_at,
        )

    def delete(self, object_id: str) -> None:
        """Delete a context object by ID."""
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM context_objects WHERE id = ?", (object_id,)
            )
            connection.commit()
        if cursor.rowcount == 0:
            raise ContextObjectNotFound(f"No context object with ID {object_id!r}")

    def list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        type: str | None | object = _UNSET,
    ) -> list[ContextObject]:
        """List objects in deterministic, most-recently-updated order."""
        self._validate_page(limit, offset)
        type_filter = self._normalize_type_filter(type)
        where_sql, parameters = self._type_where(type_filter)
        with self._connect() as connection:
            rows = connection.execute(
                f"""SELECT * FROM context_objects
                   {where_sql}
                   ORDER BY updated_at DESC, id ASC
                   LIMIT ? OFFSET ?""",
                (*parameters, limit, offset),
            ).fetchall()
        return [self._from_row(row) for row in rows]

    def count(self, *, type: str | None | object = _UNSET) -> int:
        """Return the number of stored context objects."""
        type_filter = self._normalize_type_filter(type)
        where_sql, parameters = self._type_where(type_filter)
        with self._connect() as connection:
            return int(
                connection.execute(
                    f"SELECT COUNT(*) FROM context_objects {where_sql}", parameters
                ).fetchone()[0]
            )

    def search(
        self,
        query: str,
        *,
        limit: int = 20,
        offset: int = 0,
        type: str | None | object = _UNSET,
    ) -> list[ContextObject]:
        """Search JSON keys and textual values without searching JSON syntax."""
        self._validate_page(limit, offset)
        if not isinstance(query, str):
            raise TypeError("query must be a string")
        normalized = query.strip().casefold()
        if not normalized:
            return []
        pattern = f"%{self._escape_like(normalized)}%"
        type_filter = self._normalize_type_filter(type)
        type_sql, type_parameters = self._type_and(type_filter)
        with self._connect() as connection:
            rows = connection.execute(
                f"""SELECT object.*
                   FROM context_objects AS object
                   WHERE EXISTS (
                       SELECT 1
                       FROM json_tree(object.data) AS item
                       WHERE (
                           typeof(item.key) = 'text'
                           AND casefold(CAST(item.key AS TEXT)) LIKE ? ESCAPE '\\'
                       ) OR (
                           item.type = 'text'
                           AND casefold(CAST(item.value AS TEXT)) LIKE ? ESCAPE '\\'
                       )
                   )
                   {type_sql}
                   ORDER BY object.updated_at DESC, object.id ASC
                   LIMIT ? OFFSET ?""",
                (pattern, pattern, *type_parameters, limit, offset),
            ).fetchall()
        return [self._from_row(row) for row in rows]

    def close(self) -> None:
        """Close the store and its retained in-memory connection, if any."""
        if self._memory_connection is not None:
            self._memory_connection.close()
            self._memory_connection = None
        self._closed = True

    def __enter__(self) -> "ContextStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @staticmethod
    def _validate_page(limit: int, offset: int) -> None:
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ValueError("limit must be a positive integer")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            raise ValueError("offset must be a non-negative integer")

    @staticmethod
    def _normalize_type_filter(type_filter: str | None | object) -> str | None | object:
        if type_filter is _UNSET or type_filter is None:
            return type_filter
        if not isinstance(type_filter, str) or not type_filter.strip():
            raise ValueError("type must be a non-empty string or None")
        return type_filter.strip()

    @staticmethod
    def _type_where(type_filter: str | None | object) -> tuple[str, tuple[str, ...]]:
        if type_filter is _UNSET:
            return "", ()
        if type_filter is None:
            return "WHERE type IS NULL", ()
        return "WHERE type = ?", (type_filter,)

    @staticmethod
    def _type_and(type_filter: str | None | object) -> tuple[str, tuple[str, ...]]:
        if type_filter is _UNSET:
            return "", ()
        if type_filter is None:
            return "AND object.type IS NULL", ()
        return "AND object.type = ?", (type_filter,)

    @staticmethod
    def _escape_like(value: str) -> str:
        return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    @staticmethod
    def _serialize_data(data: Mapping[str, Any]) -> str:
        return json.dumps(data, allow_nan=False, separators=(",", ":"), sort_keys=True)

    @classmethod
    def _to_values(cls, context_object: ContextObject) -> dict[str, str]:
        return {
            "id": context_object.id,
            "type": context_object.type,
            "data": cls._serialize_data(context_object.data),
            "created_at": context_object.created_at.isoformat(),
            "updated_at": context_object.updated_at.isoformat(),
        }

    @staticmethod
    def _from_row(row: sqlite3.Row) -> ContextObject:
        return ContextObject(
            id=row["id"],
            type=row["type"],
            data=json.loads(row["data"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )


def _casefold(value: object) -> str:
    return str(value).casefold()
