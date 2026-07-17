from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from contextcore import (
    ContextObjectConflict,
    ContextObjectNotFound,
    ContextStore,
    InvalidContextData,
)


class ContextStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = ContextStore(":memory:")

    def tearDown(self) -> None:
        self.store.close()

    def test_complete_crud_lifecycle(self) -> None:
        created = self.store.create({"name": "Mara", "level": 4})
        self.assertIsNone(created.type)
        self.assertEqual(self.store.get(created.id), created)
        self.assertEqual(self.store.count(), 1)

        updated = self.store.update(created.id, {"name": "Mara", "level": 5})
        self.assertEqual(updated.data, {"name": "Mara", "level": 5})
        self.assertIsNone(updated.type)
        self.assertEqual(updated.id, created.id)
        self.assertEqual(updated.created_at, created.created_at)
        self.assertGreaterEqual(updated.updated_at, created.updated_at)

        self.store.delete(created.id)
        self.assertEqual(self.store.count(), 0)
        with self.assertRaises(ContextObjectNotFound):
            self.store.get(created.id)

    def test_file_database_survives_store_restart(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "context.db"
            first_store = ContextStore(database)
            created = first_store.create({"project": "ContextCore"})
            first_store.close()

            second_store = ContextStore(database)
            try:
                self.assertEqual(second_store.get(created.id), created)
            finally:
                second_store.close()

    def test_create_accepts_explicit_id(self) -> None:
        created = self.store.create({"known": True}, object_id="known-id")
        self.assertEqual(created.id, "known-id")

    def test_create_accepts_optional_type(self) -> None:
        created = self.store.create({"name": "Mara"}, type="npc")
        self.assertEqual(created.type, "npc")
        self.assertEqual(self.store.get(created.id).type, "npc")

    def test_create_normalizes_type(self) -> None:
        created = self.store.create({"role": "engineer"}, type=" job ")
        self.assertEqual(created.type, "job")

    def test_create_rejects_invalid_type(self) -> None:
        for value in ("", "   ", 123):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.store.create({}, type=value)  # type: ignore[arg-type]

    def test_duplicate_id_raises_conflict(self) -> None:
        self.store.create({"version": 1}, object_id="duplicate")
        with self.assertRaises(ContextObjectConflict):
            self.store.create({"version": 2}, object_id="duplicate")

    def test_missing_object_operations_raise_not_found(self) -> None:
        with self.assertRaises(ContextObjectNotFound):
            self.store.get("missing")
        with self.assertRaises(ContextObjectNotFound):
            self.store.update("missing", {})
        with self.assertRaises(ContextObjectNotFound):
            self.store.delete("missing")

    def test_update_replaces_the_complete_data_document(self) -> None:
        created = self.store.create({"kept": True, "removed": True}, type="quest")
        updated = self.store.update(created.id, {"kept": False})
        self.assertEqual(updated.data, {"kept": False})
        self.assertEqual(updated.type, "quest")
        self.assertEqual(self.store.get(created.id).data, {"kept": False})
        self.assertEqual(self.store.get(created.id).type, "quest")

    def test_update_can_change_or_clear_type(self) -> None:
        created = self.store.create({"name": "Mara"}, type="npc")
        changed = self.store.update(created.id, {"name": "Mara"}, type="player")
        self.assertEqual(changed.type, "player")
        cleared = self.store.update(created.id, {"name": "Mara"}, type=None)
        self.assertIsNone(cleared.type)
        self.assertIsNone(self.store.get(created.id).type)

    def test_update_rejects_invalid_type(self) -> None:
        created = self.store.create({})
        for value in ("", "   ", 123):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.store.update(created.id, {}, type=value)  # type: ignore[arg-type]

    def test_list_paginates_and_count_tracks_objects(self) -> None:
        ids = [self.store.create({"number": number}).id for number in range(3)]
        first_page = self.store.list(limit=2)
        second_page = self.store.list(limit=2, offset=2)
        returned_ids = {item.id for item in first_page + second_page}
        self.assertEqual(returned_ids, set(ids))
        self.assertEqual(self.store.count(), 3)

    def test_list_uses_id_as_a_deterministic_tie_breaker(self) -> None:
        self.store.create({"value": 2}, object_id="b")
        self.store.create({"value": 1}, object_id="a")
        self.store._memory_connection.execute(
            "UPDATE context_objects SET updated_at = '2026-01-01T00:00:00+00:00'"
        )
        self.store._memory_connection.commit()
        self.assertEqual([item.id for item in self.store.list()], ["a", "b"])

    def test_list_and_count_can_filter_by_type(self) -> None:
        job = self.store.create({"name": "Engineer"}, type="job", object_id="job")
        npc = self.store.create({"name": "Mara"}, type="npc", object_id="npc")
        untyped = self.store.create({"name": "Loose note"}, object_id="untyped")

        self.assertEqual(self.store.list(type="job"), [job])
        self.assertEqual(self.store.list(type="npc"), [npc])
        self.assertEqual(self.store.list(type=None), [untyped])
        self.assertEqual(self.store.count(type="job"), 1)
        self.assertEqual(self.store.count(type="missing"), 0)
        self.assertEqual(self.store.count(type=None), 1)

    def test_searches_object_keys_and_string_values(self) -> None:
        key_match = self.store.create({"favorite_weapon": "sword"}, object_id="key")
        value_match = self.store.create({"note": "Carry a FAVORITE map"}, object_id="value")
        self.store.create({"note": "unrelated"}, object_id="other")
        self.assertEqual(
            {item.id for item in self.store.search("favorite")},
            {key_match.id, value_match.id},
        )

    def test_searches_nested_objects_and_string_array_values(self) -> None:
        nested = self.store.create(
            {"profile": {"details": {"city": "Indianapolis"}}}, object_id="nested"
        )
        array = self.store.create(
            {"tags": ["Python", {"topic": "SQLite"}]}, object_id="array"
        )
        self.assertEqual(self.store.search("indianapolis"), [nested])
        self.assertEqual(self.store.search("python"), [array])
        self.assertEqual(self.store.search("topic"), [array])

    def test_search_is_unicode_case_insensitive(self) -> None:
        created = self.store.create({"city": "MÜNCHEN"})
        self.assertEqual(self.store.search("münchen"), [created])

    def test_search_does_not_match_numbers_booleans_or_json_syntax(self) -> None:
        self.store.create({"count": 12345, "active": True, "empty": None})
        self.assertEqual(self.store.search("12345"), [])
        self.assertEqual(self.store.search("true"), [])
        self.assertEqual(self.store.search("\":"), [])

    def test_search_treats_sql_wildcards_as_literals(self) -> None:
        percent = self.store.create({"progress": "100%"})
        underscore = self.store.create({"code": "under_score"})
        self.store.create({"progress": "100 points", "code": "underXscore"})
        self.assertEqual(self.store.search("100%"), [percent])
        self.assertEqual(self.store.search("under_score"), [underscore])

    def test_search_order_and_pagination_match_list_order(self) -> None:
        self.store.create({"term": "shared"}, object_id="b")
        self.store.create({"term": "shared"}, object_id="a")
        self.store._memory_connection.execute(
            "UPDATE context_objects SET updated_at = '2026-01-01T00:00:00+00:00'"
        )
        self.store._memory_connection.commit()
        self.assertEqual([item.id for item in self.store.search("shared")], ["a", "b"])
        self.assertEqual([item.id for item in self.store.search("shared", limit=1, offset=1)], ["b"])

    def test_search_can_filter_by_type(self) -> None:
        job = self.store.create({"name": "Mara"}, type="job", object_id="job")
        npc = self.store.create({"name": "Mara"}, type="npc", object_id="npc")
        untyped = self.store.create({"name": "Mara"}, object_id="untyped")

        self.assertEqual(self.store.search("mara", type="job"), [job])
        self.assertEqual(self.store.search("mara", type="npc"), [npc])
        self.assertEqual(self.store.search("mara", type=None), [untyped])

    def test_search_does_not_match_type_values_as_data(self) -> None:
        self.store.create({"name": "Mara"}, type="npc")
        self.assertEqual(self.store.search("npc"), [])

    def test_empty_search_returns_no_results(self) -> None:
        self.store.create({"anything": "anything"})
        self.assertEqual(self.store.search("  "), [])

    def test_invalid_arguments_are_rejected(self) -> None:
        for limit in (0, -1, 1.5, True):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                self.store.list(limit=limit)
        for offset in (-1, 1.5, True):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                self.store.search("x", offset=offset)
        for value in ("", "   ", 123):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.store.list(type=value)  # type: ignore[arg-type]
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.store.count(type=value)  # type: ignore[arg-type]
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.store.search("x", type=value)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            self.store.search(123)  # type: ignore[arg-type]
        with self.assertRaises(InvalidContextData):
            self.store.update("missing", {"bad": object()})

    def test_schema_contains_the_approved_object_columns(self) -> None:
        rows = self.store._memory_connection.execute(
            "PRAGMA table_info(context_objects)"
        ).fetchall()
        self.assertEqual(
            [row["name"] for row in rows],
            ["id", "type", "data", "created_at", "updated_at"],
        )

    def test_existing_v0_1_database_is_migrated_to_add_type(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "context.db"
            connection = sqlite3.connect(database)
            try:
                connection.executescript(
                    """
                    CREATE TABLE context_objects (
                        id TEXT PRIMARY KEY,
                        data TEXT NOT NULL
                            CHECK (json_valid(data) AND json_type(data) = 'object'),
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    INSERT INTO context_objects
                        (id, data, created_at, updated_at)
                    VALUES
                        (
                            'old',
                            '{"name":"legacy"}',
                            '2026-01-01T00:00:00+00:00',
                            '2026-01-01T00:00:00+00:00'
                        );
                    """
                )
                connection.commit()
            finally:
                connection.close()

            store = ContextStore(database)
            try:
                legacy = store.get("old")
                self.assertIsNone(legacy.type)
                self.assertEqual(legacy.data, {"name": "legacy"})
                typed = store.create({"name": "new"}, type="job")
                self.assertEqual(store.get(typed.id).type, "job")
            finally:
                store.close()

    def test_context_manager_closes_store(self) -> None:
        with ContextStore(":memory:") as store:
            store.create({})
        with self.assertRaisesRegex(RuntimeError, "closed"):
            store.count()


if __name__ == "__main__":
    unittest.main()
