# 5.8 Platform: HTTP API, job runtime, infrastructure, operations

This chapter covers the runtime pieces every domain uses: what each pod runs, the HTTP router layout, the job runtime,
the infrastructure adapters and the operator pages. It's for operators and new developers. Flows are in
[§6](06-runtime.md), deployment in [§7](07-deployment.md).

## What every pod runs

The four backend Deployments (web, api-worker, ml-worker, crawler-http) run the same FastAPI app, `app/main.py`. The
frontend Deployment runs Next.js ([§5.9](05g-frontend.md)). Every backend pod:
- serves the full API
- runs migrations under an advisory lock
- runs the job recovery steps at startup
- starts the nightly scheduler threads ([§6.4](06-runtime.md#64-scheduled-work))

Pods differ in which job types their worker claims (`JOB_TYPE_WHITELIST`, `JOB_TYPE_BLACKLIST`, or none with
`DISABLE_JOB_WORKER`). The ml-worker also uses the ML image, and it's the target of `ML_WORKER_INTERNAL_URL` rather than
a caller. The schedulers rely on "ran today" checks and `dedup_key` to avoid duplicates (§11 R13).

Startup runs in the background. Until migrations, settings seed and job recovery finish, every path except `/health`
and `/static` returns 503. `/health` returns 503 while starting, 500 if startup failed, and 200 once ready, and the
startup and readiness probes use it. A failed startup stays failed until the pod restarts. Find the cause in the pod
log under `boot.startup_error`.

## HTTP API surface

This section maps each router to the chapter that documents it. Every router is served under `/api/v1`. `app/main.py`
adds the prefix to all of them except `routes.simap`, which declares it itself.

Routes are meant to stay thin and delegate to `services/*` and `crud/*`. Today's exceptions:
- `routes.persons`, `routes.simap`, `routes.orgs`, `routes.search` and `routes.map` query models directly.
- `routes.jobs` (2.4k lines) holds the enqueue validation.

Don't copy that pattern into new routes ([REVIEW_GUIDE §4](../REVIEW_GUIDE.md)).

<!-- diagram: 05f-platform-api-1 -->
![HTTP API surface](img/05f-platform-api-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart TB
  main["app/main.py mounts 16 routers (all served under /api/v1)"]
  main --> c53 & c57 & c58
  subgraph c53["§5.3 Register data"]
    r53["persons · simap · search · companies.zefix"]
  end
  subgraph c57["§5.7 Accounts and billing"]
    r57["auth · orgs · invites · workspace.* · views · notes · billing.*"]
  end
  subgraph c58["§5.8 Platform (this chapter)"]
    r58["companies.* (not zefix) · jobs · admin · ops_settings · map · clusters"]
  end
```

</details>
<!-- /diagram -->

| Router | Responsibility |
|---|---|
| `companies.list` | Filtered, sorted, paginated list (`crud.company._apply_filters`). Exports go through `POST /jobs/enqueue/csv-export`, see Job runtime |
| `companies.detail` | Company CRUD, Google search, search-result (SERP) analysis, website selection and web-extract promotion, SIMAP panel, NOGA v2 explain. The SOGC panels are served by `routes.persons` |
| `companies.search` | Taxonomy search (clusters, categories, keywords, NOGA), proxied to the ml-worker, with fuzzy token matching as the fallback. Keyword and cluster autocomplete, public demo company |
| `companies.analytics` | Stats, cantons, taxonomy, NOGA hierarchy, market segments |
| `companies.bulk` | Bulk update and tagging |
| `companies._shared` | Shared filter parsing and the score overlay (`_overlay`, `_bulk_scores`) |
| `routes.jobs` | Triggers for most job types (incl. `POST /jobs/enqueue/csv-export`), plus cancel, pause, resume, retry, job list, events and SSE `stream_active_jobs`. Others live in `routes.admin`, `companies.*` |
| `routes.admin`, `admin.api_keys` | Superadmin: users, orgs, crawler ops, error centre, credits. API keys: platform and per-org LLM and search-provider keys, per-function overrides |
| `routes.ops_settings` | App settings, boilerplate patterns, Google and TF-IDF stopwords, directory domains |
| `routes.map` | Clustered map points, weighted-average aggregation in SQL, address geocode |
| `routes.clusters` | Cluster registry (superadmin) |
| `schemas/*` (`schemas.company`, `schemas.user`, `schemas.billing`, `schemas.note`, `schemas.company_error`) | Pydantic request and response models (DTOs) |


## Job runtime

This section lists the modules that run jobs. The flow is in [§6.1](06-runtime.md#61-background-job-enqueue-claim-run-recover).

| Module | Role |
|---|---|
| `job_worker` | Loop, claim, dedup key, preflight, credit charge and refund, heartbeat, recovery, shutdown drain, LLM batch poller |
| `job_handlers/__init__.py` | `JobContext` and the `JOB_HANDLERS` registry |
| `crud.job_run` | `claim_next_job`, progress, flags, events and recovery queries on `job_runs` / `job_run_events` |
| `job_handlers/maintenance.py` | `cleanup_job_runs`: superadmin-triggered job-history pruning (more below) |
| `job_handlers/alerts.py`, `job_handlers/billing.py` | Entry points for `saved_view_alerts` and `billing_renewal` into `services/notifications` and `services/billing` |
| `job_handlers/export.py` → `platform.csv_export` | `csv_export`: paged export to a temp file, uploaded to S3 under one key per user (more below) |

Details:

- **`cleanup_job_runs`** (`POST /maintenance/cleanup-job-runs`) prunes terminal `job_runs` older than 30 days. It
  keeps the latest 20 per type and deletes in chunks of 1000. Every pod startup also runs
  `crud.delete_old_finished_jobs(keep_days=30)` without the per-type floor (§11 R12).
- **`csv_export`** is started by `POST /jobs/enqueue/csv-export` (tier-aware rate limit), the only export entry
  point. It accepts every company-list filter, and `export_filter_kwargs` maps them to `_apply_filters`
  (`tests/test_csv_export.py` keeps the three in step). `GET /jobs/csv-export/status`
  returns the download link. The route caps the export at the org's tier limit and charges credits at enqueue, per
  10 000 rows of the tier cap, not of the rows written. `job_worker` refunds the charge if the job fails or is
  cancelled (I8). Superadmins are uncapped and not charged. The download link is valid for 7 days. The object itself
  isn't expired, and the next export overwrites it.

## Infrastructure adapters

The shared adapters to Postgres, S3, logging and metrics.

| Module | Role |
|---|---|
| `app/database.py` | Engine, `SessionLocal`, `Base`. Imports `app.models` to register mappers |
| `app/config.py` | Pydantic settings from env. Strict validation in prod and staging |
| `app/services/platform/s3_client.py` | boto3 wrapper for the crawl, exports and models buckets. The crawl bucket falls back to the models bucket if unset |
| `app/logging_setup.py` | Structured JSON logging |
| `app/metrics.py` | Prometheus metric definitions, exposed at `/metrics` in `main.py`. Not a public path: see §11 R11 before re-enabling monitoring |
| `alembic/` | ~130 migrations, run in the lifespan under a DB advisory lock |
| `app/create_admin.py` | CLI to create or manage admin users |
| `app/api/zefix_client.py`, `app/api/geocoding_client.py`, `app/api/google_search_client.py`, `app/api/shab_client.py` | Backward-compat shims for `app/clients/*`, to be removed ([REVIEW_GUIDE §4](../REVIEW_GUIDE.md), §11 R10) |

## Data quality and operations

The operator pages for errors, the crawler and jobs.

| Piece | Role |
|---|---|
| `company_errors` + `crud.company_error` | Error centre for pipeline failures per company, with inline correction at `/app/admin/errors` |
| `/app/admin/crawler` | Crawler operations dashboard (tiers, failures, resets) |
| `/app/jobs`, `/app/pipeline`, `/app/collection` | Job monitor, pipeline status, import and enrichment triggers |
