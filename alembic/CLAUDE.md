# Migration rules

Migrations run automatically at app start (DB-locked, every pod), so a bad one takes production down on deploy. Use `/new-migration`.

- **Only when the task asks for a schema change.** Never as a side effect.
- **Never drop data:** no `drop_table`, `drop_column` or destructive `ALTER` without an explicit task. Report unused tables/columns instead.
- **700k-row safety:** no table rewrites or long locks on `companies` and other large tables. Add nullable columns without defaults that force a rewrite; create indexes `CONCURRENTLY` (outside the transaction via `op.get_context().autocommit_block()`); backfill in batches, not one `UPDATE`.
- **Write a working `downgrade()`.**
- **Chain correctly:** `down_revision` = current head (`alembic heads` must show one head). Name files `NNNN_short_description.py`, following the existing numbering.
- **Postgres-only features** (pgvector, partial indexes, `SKIP LOCKED`) are fine in migrations, but tests run on SQLite via `Base.metadata.create_all`, so model definitions must still create on SQLite.
- Never edit an existing migration; old revisions are already applied in production.
