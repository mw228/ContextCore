from __future__ import annotations

import math
import unittest
from datetime import datetime, timedelta, timezone

from contextcore import ContextObject, InvalidContextData


class ContextObjectTests(unittest.TestCase):
    def test_defaults_create_unique_ids_and_utc_timestamps(self) -> None:
        first = ContextObject()
        second = ContextObject()
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(first.created_at.tzinfo, timezone.utc)
        self.assertEqual(first.updated_at.tzinfo, timezone.utc)

    def test_accepts_empty_and_nested_json_objects(self) -> None:
        self.assertEqual(ContextObject().data, {})
        data = {
            "string": "value",
            "number": 3.5,
            "boolean": True,
            "nothing": None,
            "array": [1, {"nested": "value"}],
        }
        self.assertEqual(ContextObject(data=data).data, data)

    def test_type_is_optional_and_normalized_when_provided(self) -> None:
        self.assertIsNone(ContextObject().type)
        self.assertEqual(ContextObject(type=" job ").type, "job")

    def test_rejects_empty_or_non_string_types(self) -> None:
        for value in ("", "   ", 123):
            with self.subTest(value=value), self.assertRaises(ValueError):
                ContextObject(type=value)  # type: ignore[arg-type]

    def test_data_is_detached_from_the_input_mapping(self) -> None:
        source = {"nested": {"value": 1}}
        context_object = ContextObject(data=source)
        source["nested"]["value"] = 2
        self.assertEqual(context_object.data, {"nested": {"value": 1}})

    def test_rejects_non_mapping_data(self) -> None:
        for value in ([], "text", 1, None):
            with self.subTest(value=value), self.assertRaises(InvalidContextData):
                ContextObject(data=value)  # type: ignore[arg-type]

    def test_rejects_non_string_keys_at_any_depth(self) -> None:
        for value in ({1: "value"}, {"nested": {1: "value"}}):
            with self.subTest(value=value), self.assertRaises(InvalidContextData):
                ContextObject(data=value)  # type: ignore[arg-type]

    def test_rejects_non_json_values_and_non_finite_numbers(self) -> None:
        for value in (object(), math.nan, math.inf, -math.inf):
            with self.subTest(value=value), self.assertRaises(InvalidContextData):
                ContextObject(data={"value": value})

    def test_rejects_empty_or_non_string_ids(self) -> None:
        for value in ("", "   ", 123):
            with self.subTest(value=value), self.assertRaises(ValueError):
                ContextObject(id=value)  # type: ignore[arg-type]

    def test_rejects_naive_timestamps(self) -> None:
        naive = datetime(2026, 1, 1)
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            ContextObject(created_at=naive)
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            ContextObject(updated_at=naive)

    def test_normalizes_aware_timestamps_to_utc(self) -> None:
        eastern = timezone(-timedelta(hours=5))
        local_time = datetime(2026, 1, 1, 12, 0, tzinfo=eastern)
        context_object = ContextObject(created_at=local_time, updated_at=local_time)
        self.assertEqual(context_object.created_at.hour, 17)
        self.assertEqual(context_object.created_at.tzinfo, timezone.utc)


if __name__ == "__main__":
    unittest.main()
