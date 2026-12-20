# Job system rules

Reference: ARCHITECTURE.md §6, arc42 §6 runtime. One mode only: DB polling, no Redis/RQ. Every pod runs `_job_worker_loop` ([job_worker.py](job_worker.py)), which claims `job_runs` rows and runs them in a `ThreadPoolExecutor` (`JOB_WORKER_CONCURRENCY`).

## Invariants (break one and production fails silently)

- **Claiming is one statement.** `crud.claim_next_job()` does `UPDATE … WHERE id = (SELECT … FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING id`. Never reintroduce a peek-then-claim pair: two pods would run the same job.
- **Heartbeat and recovery are a pair.** `_HEARTBEAT_INTERVAL` (30 s) and `requeue_interrupted_jobs(stale_after_seconds=300)` change together or live jobs get requeued.
- **`pause_reason`** (`user | shutdown | preempt`) decides auto-resume. A `user` pause stays paused.
- **Dedup** via `dedup_key` + partial unique index: at most one active job of a type per org. Opt out only in `_compute_dedup_key`'s `NO_DEDUP`.
- **Handlers are registry-only:** add to `JOB_HANDLERS` in [job_handlers/__init__.py](job_handlers/__init__.py). Progress goes to the `job_runs` row only; the UI reads it via the SSE poller.
- Lifecycle: `queued → running → [paused ↔ running] → completed | failed | cancelled`, plus `waiting_external` for Anthropic Batch API jobs.

## Pod routing (the allow-list-drift bug class)

Pods are specialised by job type: worker pods run only their `JOB_TYPE_WHITELIST`, the web pod runs everything except `JOB_TYPE_BLACKLIST`, and `DISABLE_JOB_WORKER=true` stops it entirely. **A new job type missing from every whitelist is queued forever with no error.** `tests/test_job_whitelists.py` catches this; never weaken it. Use `/new-job-type` for the full checklist.

## Handler pattern

Process companies in keyset batches, report `ctx.progress`, call `ctx.assert_not_cancelled()` between batches, consider credit cost (`_resolve_credit_action_and_count`).
