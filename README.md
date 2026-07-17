# ContextCore

ContextCore is a small, generic persistence engine for application-owned
context. It stores arbitrary `ContextObject` data in SQLite and provides CRUD,
listing, and basic search without deciding what an object means.

A ContextObject could represent a job, an NPC, a conversation, a project note,
or anything else an application needs. ContextCore supports optional string
types as generic labels, but it does not contain type definitions, schemas,
relationships, AI calls, or application-specific behavior.

## Requirements

- Python 3.10 or newer
- SQLite with JSON function support (included in modern Python distributions)

ContextCore has no third-party runtime dependencies.

## Installation

From the repository root:

```bash
python3 -m pip install -e .
```

## Quick start

```python
from contextcore import ContextStore

with ContextStore("context.db") as store:
    context = store.create(
        {
            "name": "Mara",
            "notes": ["Prefers the northern route"],
            "details": {"location": "Stonebridge"},
        },
        type="npc",
    )

    loaded = store.get(context.id)
    print(loaded.type)
    print(loaded.data)

    updated = store.update(
        context.id,
        {"name": "Mara", "notes": ["The bridge is unsafe"]},
    )

    matches = store.search("bridge", type="npc")
    all_objects = store.list()
    npcs = store.list(type="npc")
    total = store.count()
    npc_total = store.count(type="npc")

    store.delete(updated.id)
```

Objects stored in a file-backed database remain available when a new
`ContextStore` instance opens the same file.

## ContextObject

Every object has five fields:

- `id`: a stable UUID string by default
- `type`: an optional string label such as `"job"`, `"npc"`, or `"quest"`
- `data`: arbitrary application-owned, JSON-compatible object data
- `created_at`: a timezone-aware UTC creation timestamp
- `updated_at`: a timezone-aware UTC modification timestamp

The `type` field is intentionally small. It is just a generic label that
applications may use to group objects. ContextCore does not define allowed
types, validate type-specific fields, or attach business meaning to a type.

The top-level `data` value must be a mapping with string keys. It may contain
nested mappings, lists, strings, finite numbers, booleans, and null values.

## ContextStore API

- `create(data, type=None, object_id=None)` creates and persists an object.
- `get(object_id)` retrieves one object.
- `update(object_id, data, type=...)` completely replaces its data document and
  can optionally change or clear its type.
- `delete(object_id)` removes it.
- `list(limit=100, offset=0, type=...)` returns objects in deterministic update
  order, optionally filtered by type.
- `count(type=...)` returns the number of stored objects, optionally filtered by
  type.
- `search(query, limit=20, offset=0, type=...)` searches object keys and string
  values, optionally filtered by type.

Search is case-insensitive and traverses nested objects and arrays. It does not
search numbers, booleans, null values, JSON punctuation, or serialized document
formatting. It also does not treat type labels as searchable data; use the
`type` filter for that. Search is intentionally basic and does not provide
relevance scores.

For `list`, `count`, and `search`, omitting `type` means no type filter.
Passing `type="npc"` returns only objects with that type. Passing `type=None`
returns only untyped objects.

Existing v0.1 SQLite databases are migrated automatically by adding a nullable
`type` column. Existing objects remain untyped.

## Run the tests

Without installing the package:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Or, after an editable installation:

```bash
python3 -m unittest discover -s tests -v
```

## Scope

Version 0.2 proves durable generic persistence with optional object typing.
Type definitions, schemas, relationships, retrieval pipelines, full-text or
vector search, embeddings, AI integration, prompt injection, application
schemas, and application-specific logic are intentionally deferred.

## License

ContextCore is available under the MIT License. See [LICENSE](LICENSE).
