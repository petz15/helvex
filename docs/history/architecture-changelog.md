# Architecture changelog

Incident write-ups and design-evolution notes moved out of `ARCHITECTURE.md` on 2026-10-15, verbatim. They explain *why* the current design looks the way it does. The current state is in `ARCHITECTURE.md` and `docs/arc42/`. Some statements here describe code that has since changed.

## Cancelling `web_search_batch` with `concurrency > 1` used to hang (2026-07-29)

Reported symptom: stopping a Serper/ScrapingDog batch job left it stuck — job
stayed "running", no new progress, never flipped to "cancelled". Root cause in
`run_batch_collect`'s concurrent branch (`use_concurrent = concurrency > 1`):
`futures = {pool.submit(...): c for c in companies}` submits the *entire*
chunk (up to `_BATCH_LOAD_CHUNK = 1000` companies) to the `ThreadPoolExecutor`
up front. Cancellation is detected via the throttled `_maybe_progress` →
`progress_cb` → `ctx.assert_not_cancelled()`, which raises `JobCancelledError`
straight out of the `for future in as_completed(futures)` loop. Exiting the
`with ThreadPoolExecutor(...)` block on that exception still runs the default
`__exit__`, i.e. `pool.shutdown(wait=True)` — which blocks until *every*
already-submitted future finishes, not just the in-flight one(s). With
`concurrency=1` that means every remaining company in the chunk still gets its
Serper call run, one at a time, before the exception can propagate — looking
exactly like a hang from the outside. The circuit-breaker path already avoided
this (`for f in futures: f.cancel()` before breaking); the
cancellation-via-exception path never got the same treatment. Fixed: the
`as_completed` loop is now wrapped in `try/except BaseException` that cancels
every not-yet-started future before re-raising, so shutdown only has to wait
for the currently-running task(s).


## Phase-B crawl hygiene (2026-08-18)

Three bugs found from one company's Crawl-Coverage table (remarkt.ch). Phase A itself was
correct — it fetched exactly homepage + impressum; the other 16 rows were phase B. (Handy
diagnostic: phase-A rows have NULL `lang`/`image_count` because of `metrics=False`, phase-B
rows are populated. That difference tells you which phase produced a row.)

**1. Binaries were crawled, stored and extracted.** `is_crawlable_page_url` filters by URL
**suffix**, so an extensionless download endpoint like `/download_file/view/51/187` passed
straight through — and the crawler fetched, S3-stored and text-extracted whole PDFs
(50,987 "words", `lang=EN`, 0 images). Beyond the wasted bandwidth/storage/CPU, that text
enters `resolve_company_extract` and dilutes name matching, actively harming identity
confidence. Fixed with `_is_html_response()` in `_fetch`, checked **before** the body is
read. Only an explicit, clearly-non-HTML Content-Type is rejected — a missing one stays
crawlable, since many small CH servers omit it. Suffix filtering cannot solve this class;
the response header can.

**2. Every re-crawl duplicated the whole sitemap inventory.** Inventory rows carry
`url_candidate_id IS NULL`, so the candidate-scoped `delete_web_pages_for_candidate`
(introduced with the batched fallback chain) never matched them, and
`save_page_inventory` only de-dupes against URLs fetched in the *same* run. Each re-crawl
appended another full copy, up to `_MAX_INVENTORY_URLS` rows, unbounded. The delete now
also clears `url_candidate_id IS NULL AND crawled = FALSE` rows — they are re-derived from
the fresh sitemap on that very crawl.

**3. Trailing-slash variants were crawled twice.** `/Unterstuetzung/spenden` and
`/Unterstuetzung/spenden/` were two frontier entries and two `visited` keys, so both were
fetched, stored and extracted. `normalize_page_url()` now strips the fragment and a
trailing slash (the bare root keeps its slash) and is applied both in
`extract_internal_links` and at every `visited` boundary in the HTTP and Playwright
frontier crawlers.


## Identity extraction: two false-negative classes (2026-08-18)

Both found from one reported company (ReMarkt, CHE-130.637.800) whose impressum carried
the correct UID *and* the correct address yet scored low confidence. Both are
false negatives on **correct** sites, so they depress the confirmed-identity rate
silently — nothing errors, the company just looks unverified.

**1. `_UID_RE` only matched the ASCII hyphen.** `CHE[-\s]?` matches none of the Unicode
dashes (U+2010/2011/2012/2013/2014/2212) that editors and CMSes substitute routinely and
which are visually identical to a hyphen. remarkt.ch writes `CHE‑130.637.800` with a
non-breaking hyphen (U+2011), so **no UID was extracted at all** — losing
`uid_matches_zefix`, the single *decisive* signal in the confidence ladder. Compounding
it, `_extract_uids` runs on the **raw HTML string**, where entities are never decoded, so
`CHE&nbsp;130.637.800` and `CHE&#8209;130.637.800` also failed.

Fixed by `_normalize_uid_text()`, applied inside `_extract_uids`: `html.unescape` when the
text contains `&`, then a translation table folding Unicode dashes and exotic spaces to
ASCII. The digit-group separator class also now accepts `-` (sites write
`CHE-130-637-800`); that is only safe because every hit is checksum-validated via
`stdnum.ch.uid`, which is what rejects phone numbers and dates.

**2. Address verification checked only ONE address.** A company may legitimately publish
several — postal box plus visiting address, workshop plus registered seat, a group
impressum listing sister entities. `address` keeps only the first (or the impressum's), so
when Zefix holds the *second* one the site scored as having no address match. ReMarkt
lists Grienweg 16, 4226 Breitenbach first and the Zefix seat Kastelstrasse 444, 4204
Himmelried second.

`addr_full_match` / `addr_partial_match` are now evaluated against every address-bearing
string (the stored `address` **and** the impressum/contact text). This mirrors the rule
the UID path already had — *"if the target's UID is among ANY found, that's the match"* —
which the two verification paths should not disagree on.

**Remediation is free.** Both are extractor bugs, not crawl bugs, and the HTML is already
in S3: `POST /api/v1/admin/jobs/crawler/reextract` (`reset_extraction_flags` +
`web_extract`) re-runs against stored pages with no re-crawl and no network cost.


## web_extract placement + extract memory bound (2026-08-04)

`web_extract` was whitelisted on the **ML worker only** — not crawler-http, not
api-worker, and the web pod runs no jobs (`DISABLE_JOB_WORKER=true` when both
workers are enabled). So the identity-critical step (crawled HTML → website
verdict) sat behind NOGA *and* Chromium on that pod's single slot: one stuck
browser crawl stalled the whole pipeline. It now runs on crawler-http as well.
Still dedup'd, so this relocates it rather than parallelising it.

Two things had to change for that move to be safe:

**1. spaCy NER actually works off the ML image now.** `Dockerfile.ml-base`
installs all four models (`de_core_news_md`, `fr/it/en_core_news_sm`), but the
base image built with `INSTALL_SPACY_MODEL=false` had none — and
`_get_spacy_ner` swallows the load failure and caches `None`, so
`_extract_persons_ner` silently returns `[]` and only the regex pass runs.
Moving `web_extract` to a base-image pod would have quietly degraded person
extraction. Fixed by setting `INSTALL_SPACY_MODEL=true` in both deploy workflows
**and** extending the base `Dockerfile` to download all four models — it fetched
only `de`, so fr/it/en pages fell back to regex even when enabled.

**2. `page_blobs` is byte-bounded.** `handle_web_extract` downloads EVERY page of
a candidate before extracting: ~3 in the identity phase, but up to `max_pages`
(60) after phase B — ~120 MB resident at `MAX_PAGE_BYTES`, plus ~10x transient
during parse. Survivable at 6Gi, fatal at 1Gi. Now capped at
`_MAX_EXTRACT_BLOB_BYTES` (16 MB), with `_order_pages_for_extract` putting
homepage/impressum/contact/about/team first so the cap can only ever drop
coverage-residual pages, never the UID/address ones the confidence ladder reads.

`crawlerHttpWorker` memory raised 1Gi → 2Gi (requests 512Mi → 1Gi) to cover
lingua + the four lazily-loaded spaCy models + page-worker churn + one capped
blob set (≈1.1–1.2Gi peak).


## Dedup + paused = silent dead end (2026-08-04)

`find_active_by_dedup_key` counts `paused` as active, so a paused job blocks every
new enqueue of its type. Combined with `resume_all_paused_jobs` deliberately
skipping `pause_reason='user'`, that produced a **permanent, invisible** block: the
trigger route returned `202` with the paused job's id, the UI read that as
"started", and nothing ever ran. There was no self-heal — only the restart-cap
branch could clear a dedup blocker.

`_enqueue_job_in_session` now re-queues a paused dedup blocker instead of handing
it back idle: pressing the button IS the instruction to run it. `resume_paused_job`
already turns a cancel-pending row terminal, so this cannot resurrect a zombie.
Note it commits (expiring attributes), so the row is `refresh`ed before `expunge` —
otherwise the caller's `JobOut.from_orm_obj()` raises `DetachedInstanceError`.


## Background Job System — Design Evolution

This section records the architectural changes made to the job system and the
rationale behind each decision.

> **Historical note:** parts of this section were written when the job system had
> an optional Redis/RQ worker mode. That mode has been removed entirely — there is
> no `USE_RQ`, no `REDIS_URL` for jobs, and no `app/worker_entrypoint.py`. Every
> pod now runs the same DB-polling `_job_worker_loop` and is specialised by
> `JOB_TYPE_WHITELIST` / `JOB_TYPE_BLACKLIST`.

### Overview of changes (migration 0048)

Two columns were added to `job_runs`:

| Column | Type | Purpose |
|---|---|---|
| `dedup_key` | `VARCHAR(64)` nullable | Prevents duplicate active jobs per org/type |
| `last_heartbeat_at` | `TIMESTAMPTZ` nullable | Lets startup skip live worker-pod jobs |

---

### Real-time job status via SSE (replaces 3 s SWR polling)

**Before:** The Jobs page called `GET /api/v1/jobs` every 3 seconds per browser tab using SWR `refreshInterval`. With N users each having the jobs page open, the server received N×20 requests/minute of pure overhead — most returning unchanged data.

**After:** A single persistent `EventSource` connection per browser tab to `GET /api/v1/jobs/stream/active`. The server pushes updates; the client is silent.

**Two backend modes:**

| Mode | Trigger | Latency | Use case |
|---|---|---|---|
| **Redis pub/sub** (RQ mode) | Workers publish to `jobs:{org_id}` channel on status transitions | <1 s for transitions | Separate worker process with Redis |
| **DB poll** (Thread mode) | SSE endpoint polls DB every 1 s | ~1 s | Default; single thread, no Redis |

In RQ mode with Redis, a **2 s periodic DB poll** runs alongside pub/sub to deliver progress-bar updates. Workers do not publish on every progress tick (which would flood Redis with dozens of messages per second for fast jobs); the periodic poll closes this gap with a 2 s lag that is invisible to users.

**Trade-offs:**
- **Advantage:** Near-zero polling overhead; status transitions (complete/fail/pause) reach the browser in <1 s in production.
- **Disadvantage:** Each open SSE connection holds one synchronous uvicorn worker thread (blocking I/O). At current scale (<50 concurrent users) this is fine; at higher scale the endpoint should be rewritten as `async def` with `anyio.sleep` and an async Redis client.

---

### Job deduplication (idempotent enqueue)

**Before:** Clicking "Run" twice created two identical jobs, charged credits twice, and ran redundant work. Nightly schedulers running on multiple pods each independently created jobs, causing duplicate downstream chains.

**After (migration 0093):** Two-layer guarantee:

1. **App layer** — `_compute_dedup_key()` in `job_worker.py` produces a key before inserting. `find_active_by_dedup_key()` returns the existing job if one is active. Credits are not charged again.

2. **DB layer** — partial unique index `ix_job_runs_dedup_active` on `job_runs(dedup_key) WHERE status IN ('queued','running','paused','waiting_external') AND dedup_key IS NOT NULL`. If two pods race past the app-layer check simultaneously, the DB rejects the second INSERT. `_enqueue_job_in_session` catches the `IntegrityError`, rolls back, re-queries the winning pod's row, and returns it.

**Dedup semantics — default is "one active per org per type":**

| Behaviour | Job types |
|---|---|
| **Default** — one active per org | All job types not listed below |
| One active per org + param hash | `claude_classify` (distinct prompt configs may run concurrently) |
| Per-company | `noga_v2_explain` |
| No dedup (parallel-safe) | `csv_export`, `web_select_url`, `web_crawl_single`, `web_crawl_http`, `web_crawl_playwright`, `web_crawl_content` |

New job types are automatically deduplicated without any code change. Add to `NO_DEDUP` only if the type genuinely supports concurrent runs.

**Trade-offs:**
- **Advantage:** Safe to trigger multiple times from UI or multiple pods; no wasted credits or duplicate DB writes.
- **Disadvantage:** A paused job with a dedup key blocks re-enqueue until it is resumed or cancelled. Users who want a fresh run must cancel first.

**`NO_DEDUP` requires per-row claiming.** Only add a type to `NO_DEDUP` if it claims disjoint rows under lock (e.g. `claim_crawl_batch`'s `SELECT ... FOR UPDATE SKIP LOCKED`) — otherwise concurrent runs race over the same query results. `web_search_batch` (formerly named `batch`) used to be in `NO_DEDUP` despite querying companies by filter+`LIMIT` with no locking: two runs (e.g. a double-click before the button disabled, or a retry) would both select the same unprocessed companies and double-spend Serper/ScrapingDog credits, while the second job just sat `queued` behind the first under the default `JOB_WORKER_CONCURRENCY=1`. Fixed by removing it from `NO_DEDUP`, falling back to the default one-active-per-org key (effectively a global singleton here since the route is superadmin-only/catalog-wide with `org_id=None`).

---

### Worker heartbeat + safe job recovery

**Problem:** `requeue_interrupted_jobs()` on web-pod startup re-queued ALL `running` jobs. In RQ mode (separate worker pods), this re-queued jobs that were still alive, causing double-execution.

**After:**
1. A per-job **heartbeat daemon thread** updates `job_runs.last_heartbeat_at` every 30 s while the job executes.
2. `requeue_interrupted_jobs()` now skips jobs whose `last_heartbeat_at` is younger than 120 s — these are alive on a worker pod and must not be touched.
3. Only jobs with a stale or absent heartbeat (truly crashed) are re-queued.

**Trade-offs:**
- **Advantage:** Eliminates double-execution after web-pod restarts; safe for rolling updates.
- **Disadvantage:** Adds one extra DB thread per running job. The thread is a daemon, writes are single-row UPDATEs every 30 s — negligible load. A crashed worker leaves a stale heartbeat; the 2-minute stale window means the job will not be recovered until the next startup after that window expires.

**Restart cap + dedup self-heal (`app/crud/job_run.py` `MAX_RESTART_COUNT = 5`):** Every time `requeue_interrupted_jobs()` / `requeue_recent_abandoned_jobs()` re-queues a crashed job, `restart_count` increments. Once it exceeds `MAX_RESTART_COUNT`, the job is force-marked `failed` instead of re-queued (crash-loop protection).

Observed incident: a `web_crawl_playwright` job (dedup key = one active per org) reached `restart_count` in the hundreds while still showing `status="running"`, permanently blocking every new job of that type via the dedup check — the restart-cap kill path should have caught it far earlier but apparently didn't stick (exact cause not confirmed — suspect a lost-update race between pods' independent periodic sweeps, since `requeue_interrupted_jobs()`'s query has no row lock, unlike `atomic_claim_job()`). As a defense-in-depth fix (not a root-cause fix), `_enqueue_job_in_session()` (`app/services/jobs/job_worker.py`) now checks the restart count of any dedup-blocking job before returning it: if `restart_count > MAX_RESTART_COUNT`, it force-fails that job on the spot (via `crud.mark_failed`) and falls through to the normal enqueue path, so a runaway job can never wedge a job type shut indefinitely.

---

### Graceful shutdown (pause instead of SIGKILL)

**Before:** SIGKILL from K8s left jobs stuck as `running`. On restart they were re-queued from scratch.

**After:**
1. SIGTERM → `_SafeWorker.handle_warm_shutdown_request()` sets `_shutdown_requested = True`.
2. At the next `_assert_not_cancelled()` call inside the job, a `JobPausedError` is raised.
3. The job is saved as `paused` with `progress_done` checkpointed — no work is lost.
4. On next startup, `resume_all_paused_jobs()` re-queues these jobs automatically.
5. `terminationGracePeriodSeconds: 90` on all worker pods gives the job enough time to reach the next checkpoint before K8s sends SIGKILL.

**Trade-offs:**
- **Advantage:** Zero lost progress across rolling updates; users never see a job reset to 0.
- **Disadvantage:** `terminationGracePeriodSeconds: 90` delays K8s rolling updates by up to 90 s per pod. Jobs with very coarse checkpoints (e.g., one checkpoint per canton in `bulk`) may not save progress if the canton takes >90 s to process.
- **Note:** Auto-resume on startup re-queues all paused jobs, including those paused by user action before a restart. Users who want a job to stay paused across a restart should cancel it instead.

> **Bug found post-overhaul (fixed):** the graceful-pause path above only checkpoints
> `job_runs.progress_done` — fine for every handler that reads `ctx.resume_from`, but
> `bulk` (Zefix import) doesn't; it tracks its checkpoint in a separate `CollectionRun`
> row (`last_canton`/`last_offset`) and only continues it when called with
> `resume=True` (`app/services/ingestion/zefix_import.py::bulk_import_zefix`).
> That flag was set only by `requeue_interrupted_jobs()` (the hard-crash/stale-heartbeat
> path). The new graceful pause introduced by the job-worker overhaul (`d02ad59`)
> requeues via `resume_paused_job()` / `resume_all_paused_jobs()` instead — neither set
> the flag, so a `bulk` job interrupted by a *clean* deploy (the common case, since 25 s
> is normally enough to hit a checkpoint) silently restarted the entire Zefix sweep from
> canton A, while a job that got hard-killed before it could pause still resumed
> correctly via the crash path. Fixed by extracting the flag-setting into
> `crud.job_run._force_bulk_resume()` and calling it from all three re-queue paths
> (`requeue_interrupted_jobs`, `resume_paused_job`, `resume_all_paused_jobs`), not just
> the crash one. Covered by `test_resume_paused_job_sets_bulk_resume_flag` and
> `test_resume_all_paused_jobs_sets_bulk_resume_flag` in `tests/test_job_recovery.py`.
> **If a future job handler adds its own out-of-band checkpoint** (something other
> than `progress_done`), it must hook into all three re-queue paths the same way —
> `ctx.resume_from` alone is not enough.

---

### Redis connection pool for pub/sub publish (RQ mode only)

**Note:** This optimization applies only to RQ mode. Thread mode does not use Redis.

**Before:** `_publish_job_update()` created a new `Redis(...)` TCP connection on every call — up to dozens of times per second for a fast-progressing job.

**After:** A module-level `ConnectionPool` (max 5 connections) is shared across all `_publish_job_update()` calls in the worker process.

**Trade-offs:**
- **Advantage:** Eliminates per-call TCP handshake overhead; pool connections are reused.
- **Disadvantage:** The pool is process-scoped. In RQ mode each work-horse subprocess is a fork of the worker process. The forked pool state is safe for Redis (connections are closed+reopened on fork by the redis-py library), so there are no cross-process connection leaks.

---

### Job history retention

**Before:** `job_runs` grew indefinitely — every completed, failed, or cancelled job remained in the table forever.

**After:** `delete_old_finished_jobs(keep_days=30)` runs on every startup and deletes terminal jobs older than 30 days. Active jobs are never deleted.

**Trade-offs:**
- **Advantage:** Prevents unbounded table growth; keeps query performance stable.
- **Disadvantage:** Job history older than 30 days is permanently lost. If longer retention is needed, adjust `keep_days` or move old rows to a separate archive table instead of deleting.

---


## Known bugs fixed (May 2026)

**Bug 1 — Auditors appearing in the people list:**
The SOGC preprocessor creates a mirrored `person_added` row for each auditor entry found within a person section of a publication. The extractor was processing this mirror row, creating bogus `SogcPersonEntity` rows for auditor firms (e.g. "PricewaterhouseCoopers AG").

Fix: Added `_AUDITOR_EXCERPT_RE` in `sogc_person_extractor.py` — a multilingual regex matching Revisionsstelle/organe de révision/ufficio di revisione patterns. Applied as a `continue` guard before `_parse_person` in both extraction paths (`extract_persons_for_publication` and `run_extract_sogc_persons_batch`). Matching excerpts are skipped entirely on the person path (they are already handled by the auditor extractor).

**Bug 2 — Both `is_current = True` for same person at same company:**
`_parse_person()` naively set `is_current = True` for any non-`person_removed` change, regardless of temporal ordering. Two `person_added` rows for the same entity at the same company (years apart) both ended up with `is_current = True`.

Fix: Added `_recompute_is_current_for_entities(db, entity_ids)` in `sogc_person_extractor.py`. Groups appearances by `(entity_id, company_uid)`, sorts by `pub_date` descending, then: sets `is_current = False` for any `person_removed` top row, `is_current = True` for the first non-removed row, `is_current = False` for all older rows. Called after every batch in both extraction functions and also after entity merges in `run_resolve_bisher_links` (`sogc_entity_resolver.py`).

**Existing data repair:** `run_repair_is_current(db, batch_size=2000)` in `sogc_person_extractor.py` iterates all non-merged entity IDs in batches and calls `_recompute_is_current_for_entities`. Exposed as the `repair_is_current` job type via `POST /api/v1/scoring/repair-is-current`. Run once after deploying the fix.


