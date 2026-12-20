# Review: docs/arc42/05f-platform-api.md (round 1, 2026-10-17)

| Accuracy | Readability | Structure | Completeness | Consistency | Diagrams | Overall |
|---|---|---|---|---|---|---|
| 2 | 3 | 3 | 3 | 3 | 2 | 2 |

15 findings. None dropped.

## Findings

### F1 · blocker · accuracy · §"HTTP API surface" table, row `companies.list`
**Problem:** The row says the router offers "sync CSV export". There is no synchronous export. `GET /companies/export.csv` checks S3, rate-limits the caller (5 per 10 min), works out the tier row limit and the credit deduction, cancels the user's earlier exports, and then enqueues a `csv_export` job. A developer who believes the export is sync could add a second, unbatched export path over 700k rows, or wonder why the job-runtime table lists `csv_export` too.
**Evidence:** `app/api/routes/companies/list.py:160` (`summary="Export companies as CSV (enqueues async job)"`), `:190` docstring "Enqueue a CSV export job", `:236` `crud.cancel_active_csv_exports`, `:268` `job_type="csv_export"`. The only `text/csv` `StreamingResponse` in routes is `routes.simap` (`simap.py:255`).
**Suggestion:** "`companies.list` | Filtered, sorted, paginated list (`crud.company._apply_filters` does the filtering). `GET /companies/export.csv` enqueues a `csv_export` job (rate-limited, tier-capped, credit-charged), see Job runtime"
**Status:** fixed: verified `list.py:160,268`. The row now says the export enqueues `csv_export`

### F2 · major · accuracy · §"Job runtime", row `job_handlers/export.py → platform.csv_export`
**Problem:** "unlimited paginated export streamed to the S3 exports bucket, kept 7 days" is wrong three times:
1. It is not unlimited. `row_limit` comes from the org tier (`get_export_limit`, default 100). Only superadmins get `None`.
2. It is not streamed. Rows go to a local temp file in `_BATCH` pages using `list_companies` page/offset, and the file is uploaded with `upload_file` at the end.
3. Nothing keeps it for 7 days. Only the presigned URL expires after 7 days. The module says no S3 lifecycle rule exists. The key is per user (`export_s3_key(user_id)`), so the next export overwrites the file and the old one is never deleted.

**Evidence:** `app/services/platform/csv_export.py:1-15` (docstring: "TTL enforced only via the presigned-URL expiry; no automatic S3 lifecycle rule"), `:103` `row_limit`, `:140-203` temp file and page loop, `:207-210` delete then reuse the same key, `:214` `expires_at = now + 7 days`. Also `s3_client.py:97` `generate_presigned_url(expires_in=7*24*3600)` and `routes/companies/list.py:202-207` for the tier limits.
**Suggestion:** "`csv_export`: writes the filtered companies (capped at the org's tier export limit, uncapped for superadmins) to a temp file in pages, then uploads it to the exports bucket under one key per user. The download link (presigned URL) is valid for 7 days. The object itself is not expired, and the next export overwrites it."
**Status:** fixed: verified `csv_export.py` (row_limit, temp file, same key, presigned 7 days). New wording in a details list under the table

### F3 · major · accuracy · §"HTTP API surface" table, row `companies.search`
**Problem:** The row says "Semantic (pgvector) search". `GET /companies/semantic-search` does no vector search. It proxies to `ML_WORKER_INTERNAL_URL`. When that variable is unset (as on the ml-worker itself) or the call fails, it falls back to token-overlap fuzzy matching over taxonomy labels (clusters, categories, keywords, NOGA codes). The pgvector company search lives in a different router, `routes.search` (`GET /search/semantic` → `services.ml.company_embedding_pipeline.search_companies_semantic`). That route returns an empty result, not a fallback, when the ML worker can't be reached. An operator can't tell from the doc that two search features depend on the ml-worker being up.
**Evidence:** `app/api/routes/companies/search.py:55-96`, `app/api/routes/search.py:39-72`. `ML_WORKER_INTERNAL_URL` is set in `infra/charts/helvex/templates/deployment.yaml:46` and `api-worker-deployment.yaml:48`, and not in `ml-worker-deployment.yaml`.
**Suggestion:** Replace the cell with "Taxonomy search (clusters, categories, keywords, NOGA): proxied to the ml-worker, with fuzzy token matching as the fallback. Keyword and cluster autocomplete, public demo company". Add a row: "`routes.search` | Company semantic search over purpose embeddings (pgvector), proxied to the ml-worker via `ML_WORKER_INTERNAL_URL`. Returns empty results if the ml-worker is down. Also global search ([§5.3](05a-register-data.md))".
**Status:** fixed: verified both proxies (`companies/search.py:63`, `search.py:49`). The `companies.search` cell is rewritten and a `routes.search` row added

### F4 · major · accuracy · line 5 "Routes stay thin and delegate to `services/*` and `crud/*`"
**Problem:** This is written as fact, but several large routers bypass both layers and query ORM models or SQL directly. A reviewer applying the REVIEW_GUIDE §5 rule ("Thin routes that delegate to services") will take this sentence as the baseline and miss the existing exceptions. Neither this doc nor REVIEW_GUIDE §4 lists them as accepted debt.
**Evidence:** Imports: `routes/persons.py` (1007 lines) imports only `app.auth`, `app.database` and `app.models.user`, and has 24 `db.query`/`db.execute`/`text(` sites. `routes/simap.py` (259 lines) imports `Company`, `SimapAward`, `SimapAwardVendor` and builds queries inline. `routes/orgs.py` imports 5 models and no crud. `routes/search.py` and `routes/map.py` build SQL with `func`. `routes/jobs.py` is 2389 lines.
**Suggestion:** "Routes are meant to stay thin and delegate to `services/*` and `crud/*`. Exceptions today: `routes.persons`, `routes.simap`, `routes.orgs`, `routes.search` and `routes.map` query models directly, and `routes.jobs` (2.4k lines) holds enqueue validation. Don't copy that pattern into new routes." Also consider adding the exceptions to REVIEW_GUIDE §4 with a decision.
**Status:** fixed: the layering exceptions are named in the doc and added to REVIEW_GUIDE §4 as accepted debt ("fix incrementally")

### F5 · major · diagrams · `05f-platform-api-1`
**Problem:** The diagram's main claim is the edge split: "companies, map, registry and account routers → crud" and "jobs, admin, ops, billing → services". The code doesn't follow that split. `companies.detail` and `companies.list` import services (9 and 5 imports). `persons`, `simap` and `orgs` use neither crud nor services. `ops_settings` uses crud 46 times and services once. `jobs` and `admin` use crud heavily. Because it doesn't say which question it answers, the reader will take the arrows as the dependency rule. At 1107×1037 px for 10 boxes, it is also much larger than its content needs.
**Evidence:** `grep -c` of `app.services` and `crud.` per route file (see F4). `docs/arc42/img/05f-platform-api-1.svg` viewBox `0 -1 1106 1037`.
**Suggestion:** Pick one question. Either (a) "which router serves which domain chapter": group the routers by §5.3/§5.7/§5.8 and drop the crud/svc arrows, or (b) "what does each router depend on": draw the real edges, including the routes→models bypass from F4. Lay it out `TB` with fewer line breaks to shrink it.
**Status:** fixed: option (a). The diagram now answers "which chapter documents each router", and the misleading crud/services edges are gone

### F6 · major · completeness / consistency · whole doc (missing: what runs where)
**Problem:** A platform chapter for operators should say that every pod runs the same app. Web, api-worker, ml-worker and crawler-http all start `uvicorn app.main:app` (Dockerfile `CMD`, and no chart template overrides `command`). So every pod mounts all routers, runs migrations, runs the recovery sweep and the startup prune, and starts both nightly scheduler threads. No pod-role check exists in the scheduler code. Duplicate enqueues are stopped only by the "already ran today" checks and `dedup_key`. The doc's only hint is "schedulers" inside the `main.py` box. §5 (`05-building-blocks.md:17,51`) says the schedulers run on the web pod, which contradicts the code. Scaling crawler-http replicas therefore also multiplies scheduler threads and startup prunes.
**Evidence:** `Dockerfile:75`, `Dockerfile.ml:25`. `infra/charts/helvex/templates/*-deployment.yaml` has no `command:`/`args:`. `app/main.py:537-545` lifespan calls `_start_nightly_shab_scheduler` and `_start_nightly_billing_scheduler` without checking the role. `_maybe_enqueue_billing_renewal` (`main.py:229-268`) and `_maybe_enqueue_shab_daily` (`:306`) guard on hour and "ran today" only.
**Suggestion:** Add a short "What every pod runs" section: "All four Deployments run the same FastAPI app (`app/main.py`). Every pod serves the full API, runs migrations under an advisory lock, runs the job recovery sweep and starts the nightly schedulers ([§6.4](06-runtime.md)). Pods differ only in which job types their worker claims (`JOB_TYPE_WHITELIST`/`BLACKLIST`/`DISABLE_JOB_WORKER`). Schedulers rely on `dedup_key` and 'ran today' checks to avoid duplicates." Fix §5 to match, or gate the schedulers in code and say so.
**Status:** fixed: new section "What every pod runs". §5 (05-building-blocks) corrected. The code risk is recorded as R13

### F7 · major · completeness / accuracy · §"Job runtime", row `job_handlers/maintenance.py`
**Problem:** The row presents `cleanup_job_runs` as job-history retention. There is a second, undocumented mechanism. Every pod startup calls `delete_old_finished_jobs(keep_days=30)`, which deletes all terminal rows older than 30 days in one unchunked statement and keeps no per-type floor. That undoes the guarantee `cleanup_job_runs` was written for ("always keep this many most-recent terminal runs per job type", default 20). It can also hit the 30 s `statement_timeout` that made `cleanup_job_runs` chunk deletes into batches of 1000. The handler's own docstring says "nothing ever pruned it", which is out of date. The doc also doesn't say `cleanup_job_runs` runs only when a superadmin triggers it, via `POST /maintenance/cleanup-job-runs`.
**Evidence:** `app/main.py:497` `pruned = delete_old_finished_jobs(db, keep_days=30)` inside `_recover_jobs_and_start_worker`. `app/crud/job_run.py:653-672` (single `.delete()`, no floor). `app/services/jobs/job_handlers/maintenance.py:1-8,25-35`. `app/api/routes/jobs.py:2145` (superadmin trigger).
**Suggestion:** "`cleanup_job_runs`: superadmin-triggered (`POST /maintenance/cleanup-job-runs`) pruning of terminal `job_runs` older than 30 days, keeping the latest 20 per type, in chunks of 1000. Note: every pod startup also runs `crud.delete_old_finished_jobs(keep_days=30)` without the per-type floor." Raise the clash with the code owner too (out of scope for the doc fix).
**Status:** fixed (doc) + deferred (code): verified `main.py:503` and `job_run.py:653`. The doc describes both pruners. Choosing one pruner is a code decision, recorded as R12

### F8 · major · completeness · §"Storage and infrastructure adapters", row `metrics`
**Problem:** "Prometheus metrics behind `/metrics`" doesn't say who can read it. `/metrics` is not in `_PUBLIC_PREFIXES`/`_PUBLIC_EXACT`, so `auth_gate` should refuse an unauthenticated scrape (redirect to `/login`, because the path isn't under `/api/`). The chart's ServiceMonitor scrapes `/metrics` with no credentials. Monitoring being disabled is accepted debt (R8), but this hidden auth blocker for re-enabling it isn't listed anywhere. An operator who turns monitoring back on will see empty targets. Not run, read from the code only.
**Evidence:** `app/main.py:65-73` (public lists), `:778` gate, `:618` `Instrumentator().expose(app, endpoint="/metrics")`, and `infra/charts/helvex/templates/servicemonitor.yaml:17` `path: /metrics`.
**Suggestion:** "`metrics` | Prometheus metric definitions (`app/metrics.py`). Exposed at `/metrics` by `prometheus_fastapi_instrumentator` in `main.py`. `/metrics` is not a public path, so the ServiceMonitor scrape needs an auth exemption before monitoring is re-enabled (R8)." Then confirm by running it and add the item to R8.
**Status:** fixed (doc) + deferred (code): verified that `/metrics` isn't in the public lists and that `auth_gate` redirects (`main.py:65-73,778`). Not run. Recorded as R11; the code change is deferred

### F9 · minor · accuracy · §"HTTP API surface" table, rows `routes.jobs` and `companies.detail`
**Problem:**
- `routes.jobs`: "Start, cancel, pause and resume every job type" is too broad. Jobs are also started from `routes.admin` (`/admin/jobs/crawler/*`, `/admin/jobs/saved-view-alerts`), `companies.list` (`csv_export`) and `companies.detail` (`google-search`, `noga-v2-explain`). `routes.jobs` also has retry (`jobs.py:217`), which the row doesn't name.
- `companies.detail`: the SOGC panels are served by `routes.persons` (`/companies/{id}/persons`, `/auditors`, `/publications`, `/corporate-roles`, `persons.py:849-994`), not by `companies.detail`. The row also leaves out `serp-analysis`, `web-extracts` (promote/delete) and `noga-v2-explain`.

**Evidence:** route decorators as cited.
**Suggestion:** `routes.jobs`: "Trigger endpoints for most job types, plus cancel, pause, resume, retry, job list, events and SSE `stream_active_jobs`. Some triggers live in `routes.admin` and `companies.*`". `companies.detail`: "Company CRUD, Google search, SERP analysis, website selection and web-extract promotion, SIMAP panel, NOGA v2 explain (SOGC panels: `routes.persons`)".
**Status:** fixed: `routes.jobs` and `companies.detail` rows rewritten (retry, the other trigger homes, SERP analysis, web-extract promotion, SOGC panels → persons)

### F10 · minor · completeness · §"HTTP API surface" table
**Problem:** The diagram names `companies.zefix`, `persons`, `simap`, `search`, `auth`, `orgs`, `invites`, `workspace`, `views`, `notes` and `billing.*`, but the table leaves them out and never says where they are documented. A new developer looking for `routes.persons` stops here.
**Evidence:** Routers mounted in `app/main.py:620-635` (16 routers). They are documented in `05a-register-data.md:90-93`, `05e-accounts-billing.md:62-91` and `05g-frontend.md`.
**Suggestion:** Add one line under the table: "Domain routers are listed in their chapters: `persons`, `simap`, `search`, `companies.zefix` in [§5.3](05a-register-data.md). `auth`, `orgs`, `invites`, `workspace.*`, `views`, `notes`, `billing.*` in [§5.7](05e-accounts-billing.md)." Add a `companies.zefix` row (Zefix live search, detail and single import), because no other chapter covers it.
**Status:** fixed: pointer list to §5.3 and §5.7 under the table, and a `companies.zefix` row

### F11 · minor · accuracy · line 5 "All routers are mounted under `/api/v1` in `app/main.py`"
**Problem:** `simap_router` is mounted without a prefix (`main.py:633`) and carries `prefix="/api/v1/simap"` itself (`simap.py:31`). The resulting URLs are the same, but a developer copying `simap.py` as a template and mounting it like the others would get `/api/v1/api/v1/...`.
**Evidence:** as cited.
**Suggestion:** "All routers are served under `/api/v1`. `app/main.py` adds the prefix, except for `routes.simap`, which declares it itself."
**Status:** fixed: lead now says "served under `/api/v1`, prefix added by main.py except simap"

### F12 · minor · structure / readability · whole doc
**Problem:** The doc has no lead saying what it covers or for which reader. Three sections open straight into a table (lint `no-lead` ×3). "Data quality and operations" mixes frontend pages with a `schemas/*` row, which belongs with the HTTP API. The title promises "storage", but that section is a list of adapters, with no storage overview (Postgres, three S3 buckets). "DTOs" is undefined (lint).
**Evidence:** `doc_lint.py`: no-lead at lines 53, 64, 77. undefined-term at 84.
**Suggestion:** Add a 2-line lead: "Cross-cutting runtime pieces that every domain uses: the HTTP router layout, the job runtime, the infrastructure adapters and the operator pages. For operators and new developers. Flows are in §6, deployment in §7." Give each section a one-line lead. Move the `schemas/*` row under HTTP API and write "Pydantic request/response models (DTOs)". Rename the section to "Infrastructure adapters".
**Status:** fixed: two-line lead, a lead per section, `schemas/*` moved to the HTTP table with "(DTOs)" spelled out, section renamed to "Infrastructure adapters". Lint 4 → 0

### F13 · minor · readability · §"Storage and infrastructure adapters", rows `s3_client` and shims
**Problem:**
- `s3_client` is the only bare name in the table that isn't under `app/`. It is `app/services/platform/s3_client.py`, while `database`, `config`, `logging_setup` and `metrics` are top-level `app/*.py`. The doc also doesn't say the crawl bucket falls back to the models bucket when unset (`s3_client.py:143-144`), which an operator debugging missing HTML would want.
- The shim row is a 280-character cell (lint `long-cell`) that repeats REVIEW_GUIDE §4 item by item.

**Evidence:** file paths as listed. `doc_lint.py` long-cell at line 75.
**Suggestion:** Use full paths in this table (`app/services/platform/s3_client.py`, `app/database.py`, …). Add "crawl bucket falls back to the models bucket if unset". Cut the shim cell to "Backward-compat shims for `app/clients/*`, to be removed (accepted debt, [REVIEW_GUIDE §4](../REVIEW_GUIDE.md), R10)".
**Status:** fixed: full paths, the crawl-bucket fallback (verified `s3_client.py:143`), and the shim cell shortened to point at REVIEW_GUIDE and R10

### F14 · nit · consistency · §"Data quality and operations"
**Problem:** The error centre path is `/app/admin/errors` here and `/admin/errors` in `08-crosscutting.md:69`.
**Evidence:** the frontend page is `frontend/src/app/[locale]/app/admin/errors`.
**Suggestion:** Use `/app/admin/errors` in both places (or fix §8).
**Status:** fixed: §8 changed to `/app/admin/errors`

### F15 · nit · accuracy · §"HTTP API surface", rows `routes.ops_settings`, `admin.api_keys`, `routes.map`
**Problem:** The rows are incomplete. `ops_settings` also manages Google stopwords, TF-IDF stopwords and settings seed-defaults. `admin.api_keys` covers search-provider keys and per-function overrides as well as LLM keys. `routes.map` also has `/map/geocode`.
**Evidence:** `ops_settings.py:268-369`, `admin/api_keys.py:175-321`, `map.py:415`.
**Suggestion:** "App settings, boilerplate patterns, Google/TF-IDF stopwords, directory domains". "Platform and per-org LLM and search-provider API keys, per-function overrides". "Clustered map points, weighted-average aggregation in SQL, address geocode".
**Status:** fixed: ops_settings, api_keys and map rows completed

## Checked and correct

- All 16 routers are mounted with `/api/v1` (`app/main.py:620-635`). `simap` is the exception noted in F11.
- `routes.jobs` is 2389 lines, matching "2.4k lines" in the diagram.
- `companies` package has `list`, `detail`, `search`, `analytics`, `bulk`, `zefix`, `_shared`. `_shared` defines `_overlay` and `_bulk_scores` (`_shared.py:35,83`).
- `companies.analytics`: stats, cantons, taxonomy, noga-hierarchy, market-segments exist (`analytics.py:27-97`).
- `companies.bulk`: `/bulk-update`, `/bulk-tag`.
- `stream_active_jobs` exists (`jobs.py:286`). Cancel, pause and resume endpoints exist (`jobs.py:160-190`), and so does the events endpoint (`:151`).
- `admin` router covers users, orgs, crawler ops, errors, credits. `admin.api_keys` exists and is superadmin-only.
- `routes.clusters` is superadmin-only (`clusters.py:34,59`). `routes.map` does weighted averages in SQL (`map.py:257-264`).
- `job_worker` has `_preflight_job`, `_apply_credit_deduction_if_needed`, `_refund_job_credits_if_needed`, `_HEARTBEAT_INTERVAL = 30`, `_run_recovery_sweep`, `request_shutdown`, `_llm_poll_loop`/`poll_llm_batches`, `_compute_dedup_key`.
- `JobContext` and `JOB_HANDLERS` are in `job_handlers/__init__.py:26,100`. `cleanup_job_runs` is registered (`:166`).
- `crud.job_run.claim_next_job` exists. Tables `job_runs`, `job_run_events` exist.
- `alerts.py`, `billing.py` and `export.py` handlers exist with the job types named.
- `app/database.py` imports `app.models` (line 46). `app/config.py` has strict validation for prod/production/staging.
- `s3_client` has crawl, exports and models buckets. `logging_setup` emits JSON logs. `app/metrics.py` defines Prometheus metrics.
- `alembic/versions` has 134 `.py` files, so "~130" holds. Migrations run under `pg_advisory_lock` (`alembic/env.py:31,48`).
- `app/create_admin.py` is a CLI (create, list, set-password).
- The four shims exist. `geocoding_client` has no importers. The other three are imported only by `test_zefix_client`, `test_google_search_client` and `test_shab_import_regressions`.
- `company_errors`, `crud.company_error` and `schemas.company_error` exist. The frontend pages `/app/admin/errors`, `/app/admin/crawler`, `/app/jobs`, `/app/pipeline` and `/app/collection` exist.
- `schemas/` contains `company`, `user`, `billing`, `note`, `company_error`.
- The `06-runtime.md#61-...` anchor resolves to "## 6.1 Background job: enqueue, claim, run, recover".

## Gates (doc-fix, all three docs)

`render_diagrams.py` ok (17 diagrams, idempotent) · `gen_arch_docs.py` ok · `tests/test_architecture_guards.py` 3 passed
(coverage briefly failed: `clients.geocoding_client` lost its only mention with the 05b `geo` node, now named in §5.3).
Lint: 06-runtime 0 → 0, 05f 4 → 0, 05b 4 → 0.

## Also fixed (shared across the three docs)

- `05-building-blocks.md` §5.1 (web pod "schedulers") and decision 13: schedulers run on every pod.
- `12-glossary.md`: identity category / website verdict, heartbeat, recovery sweep, preempt, waiting_external.
- `11-risks.md`: R10 extended (dead `classify_search_results`), new R11 (`/metrics` auth), R12 (two pruners), R13 (schedulers on every pod).
- `REVIEW_GUIDE.md`: I3 nuance (re-trigger resumes a user pause), §4 row for routes that query models directly.
- `05d-scoring-tenancy.md`, `08-crosscutting.md`: terminology and the error-centre path.
- Tooling: `render_diagrams.py` now reports failing diagrams and continues (a `;` inside a Mermaid label broke one).
  `doc_lint.py` treats glossary enum values as defined, and slash names (`PaymentPage/Initialize`) as names, not paths.

## Tooling notes

- `doc_lint.py` gives no warning that the diagram arrows don't match the code (F5). That can't be linted, but `data.json` → `edges` could check route→crud/services edges.
