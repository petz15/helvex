---
name: new-migration
description: Write a safe Alembic migration for Helvex's ~700k-row production Postgres. Use only when the task explicitly asks for a schema change (new table, column, index, constraint or data backfill).
---

# New migration

Rules: [alembic/CLAUDE.md](../../../alembic/CLAUDE.md). No task-level permission for a schema change → stop and ask.

## Steps

1. **Head**: `alembic heads` must show exactly one head; that is your `down_revision`.
2. **File**: `alembic/versions/NNNN_<short_description>.py`, next number in sequence; `revision` = file stem.
3. **Model first**: change the SQLAlchemy model in `app/models/`, then write the migration by hand (or `alembic revision --autogenerate` against a real DB, then prune what autogenerate got wrong).
4. **Safety review** of each operation:
   - New column on a large table → nullable, no volatile default (no rewrite).
   - New index on a large table → `postgresql_concurrently=True` inside `with op.get_context().autocommit_block():`.
   - Data backfill → batched loop (e.g. 10k ids per `UPDATE`), never one statement over `companies`.
   - Drops / type narrowing / NOT NULL on existing data → not without an explicit task. Report instead.
5. **`downgrade()`** reverses `upgrade()` exactly.
6. **SQLite**: tests build the schema with `Base.metadata.create_all` on SQLite. Postgres-only column types need a variant or the model must still create on SQLite; run `pytest`.
7. **Docs**: name new tables in the matching arc42 §5.x chapter and ARCHITECTURE.md §4; `tests/test_architecture_guards.py` checks tables.
8. **PR**: `alembic/versions/` is a protected path, so the PR needs the `needs-human` label. In the PR, list each operation with its expected lock and duration on ~700k rows.
