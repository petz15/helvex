---
name: new-job-type
description: Checklist for adding (or removing) a background job type in Helvex so it is registered, routed to a pod, deduplicated, billed and wired to the UI. Use whenever a task creates, renames or removes a job type. Prevents the silent "queued forever" allow-list-drift bug.
---

# New job type

Read [app/services/jobs/CLAUDE.md](../../../app/services/jobs/CLAUDE.md) first. Refactor mode forbids new job types unless the task asks for one.

If the UI interaction (where the trigger lives, what progress shows) is not specified in the task, **ask** (interactive) or open a draft PR with the question (autonomous).

## Checklist (every item, in this order)

1. **Handler**: `handle_<type>(ctx: JobContext)` in the matching module under `app/services/jobs/job_handlers/`. Keyset batches over companies, `ctx.progress(...)`, `ctx.assert_not_cancelled()` between batches. Business logic lives in a service, not in the handler.
2. **Registry**: entry in `JOB_HANDLERS` in `app/services/jobs/job_handlers/__init__.py`.
3. **Pod routing**: add the type string to the right `JOB_TYPE_WHITELIST` in `infra/charts/helvex/templates/{api-worker,ml-worker,crawler-http}-deployment.yaml`, and to the web pod's `JOB_TYPE_BLACKLIST` in `deployment.yaml` if the web pod must not run it. ML-only types also go in `_ML_ONLY_JOB_TYPES` (`job_handlers/web_crawl.py`). Editing `infra/` makes the PR need the `needs-human` label.
4. **Dedup**: default is one active job per type per org via `_compute_dedup_key` (`job_worker.py`). Add to `NO_DEDUP` only if parallel runs are intended; say why in the PR.
5. **Credits**: if it spends API money per company, handle it in `_resolve_credit_action_and_count` (`job_worker.py`). Billing logic needs explicit task approval.
6. **Trigger route**: `POST` in `app/api/routes/jobs.py`, thin: parse → service/enqueue → return (≤40 lines).
7. **Frontend**: job catalog entry in `frontend/src/app/[locale]/app/collection/collection-client.tsx` (label, description, when to run); status/progress comes from the existing SSE stream.
8. **Docs**: name the type in the matching arc42 §5.x chapter (e.g. `docs/arc42/05c-ml-classification.md`) and ARCHITECTURE.md §6.
9. **Tests**: a handler test, plus run `pytest tests/test_job_whitelists.py tests/test_architecture_guards.py`. Never weaken those tests to make them pass.

## Removing a job type

All of the above in reverse, then `grep -rn "<type>" app frontend infra tests docs scripts .github`: zero hits allowed (old Alembic migrations excepted).
