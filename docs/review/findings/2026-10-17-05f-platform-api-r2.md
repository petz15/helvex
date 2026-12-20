# Review: docs/arc42/05f-platform-api.md (round 2, 2026-10-17)

| Accuracy | Readability | Structure | Completeness | Consistency | Diagrams | Overall |
|---|---|---|---|---|---|---|
| 3 | 4 | 4 | 3 | 3 | 4 | 3 |

7 findings. None dropped. Lint: 0 issues.

## Round 1 fixes: verification

| R1 | Verdict | Notes |
|---|---|---|
| F1 | **wanting** | The row now says `GET /companies/export.csv` enqueues `csv_export`. That route is broken at runtime and isn't the export path the app's own API client uses. See F1 below |
| F2 | confirmed | The worker honours `row_limit`, writes to a temp file, uses one key per user and presigns for 7 days (`csv_export.py:103,138,190`, `s3_client.py`). The "capped" part holds only when the enqueuing route passes `row_limit` (see F1) |
| F3 | confirmed | `companies/search.py:55`, `routes/search.py:38-66` (it returns empty results when the ml-worker is unreachable) |
| F4 | confirmed | Exceptions named. The REVIEW_GUIDE §4 row exists |
| F5 | confirmed | Diagram is now a router→chapter map. SVG `0 0 1121 316`, matching its source. Small leftovers in F5 below |
| F6 | confirmed (in this doc) | New section matches `main.py:537-545`, `Dockerfile:75` and `Dockerfile.ml:25`. One contradiction remains in `05e-accounts-billing.md:77` (F4 below) |
| F7 | confirmed | `main.py:503`, `job_run.py:653-672`, `maintenance.py:25-35`, `jobs.py:2145-2150` (`require_superadmin`) |
| F8 | confirmed | `main.py:65-73,618,778`. R11 is present in `11-risks.md` |
| F9 | confirmed | `detail.py:299,390,497,525,554,623,785,827,862` |
| F10 | confirmed | Pointer list matches `05a:90-93` and `05e:62-91` |
| F11 | confirmed (prose) | Lines 20-21 are correct. The new diagram label repeats the old claim (F5) |
| F12 | confirmed | Every section has a lead, and lint is 0 |
| F13 | confirmed | `s3_client.py:143-146` fallback |
| F14 | confirmed | `08-crosscutting.md:70` now says `/app/admin/errors` |
| F15 | confirmed | — |

**14 confirmed, 1 wanting (F1).**

## Findings

### F1 · blocker · accuracy · §"HTTP API surface", row `companies.list`, and §"Job runtime" details for `csv_export`
**Problem:** The doc names `GET /companies/export.csv` as the way to start a `csv_export`, and says the export is "capped at the org's tier export limit". For that route, both claims are false:
1. **It crashes after charging.** `list.py:265` does `from app.schemas.job import JobOut`, and `app/schemas/job.py` doesn't exist (`JobOut` is defined in `routes/jobs.py:61`). The import runs after `credits_service.check_and_deduct` has committed the deduction (`credits.py:126`) and after `crud.cancel_active_csv_exports` has committed (`job_run.py:650`). So every non-superadmin call returns a 500, loses the credits and cancels the user's earlier export, and no job exists to refund them.
2. **It isn't capped.** It computes `row_limit` (`list.py:201-207`) but never puts it in `params` (`list.py:238-263`). The worker reads `params.get("row_limit")`, where `None` means unlimited (`csv_export.py:103`). So the export would be uncapped even with the import fixed.
3. Its rate limit is a fixed 5 per 10 min (`list.py:199`), not tier-aware.

The working path is `POST /jobs/enqueue/csv-export` (`routes/jobs.py:1758`). It is tier-capped (`params["row_limit"]`, `:1829`), uses the tier-aware `check_job_rate_limit` (`:1794`), and is what `frontend/src/lib/api.ts:1680` calls. The frontend still links the broken GET as a plain `href` in `dashboard-client.tsx:24`, `explorer-client.tsx:44` and `categories-client.tsx:88`. A developer who follows the doc will extend or copy the broken duplicate.
**Evidence:** `python -c "import app.schemas.job"` → `ModuleNotFoundError: No module named 'app.schemas.job'`. `git ls-files app/schemas` lists no `job.py`. No test calls `export.csv` (`grep -rn export.csv tests` is empty). Line numbers as cited.
**Suggestion:** Doc: "`routes.jobs` … `POST /jobs/enqueue/csv-export` enqueues `csv_export` (tier-capped, tier-aware rate limit, credit-charged), and `GET /jobs/csv-export/status` returns the download link." In the `companies.list` row: "`GET /companies/export.csv` is a second, older entry point. It's broken today (see §11 R14)." Add R14 to `11-risks.md`. Code owner, out of scope for doc-fix: delete the GET route and point the three frontend links at the POST flow, or fix the import and pass `row_limit`. Add a test that calls each export entry point.
**Status:** fixed (doc) + deferred (code): verified (`python -c "import app.schemas.job"` → ModuleNotFoundError; `list.py:213` deducts, `:236` cancels, `:265` imports; `row_limit` never goes into `params`). The doc now names `POST /jobs/enqueue/csv-export` as the export path and marks the GET as broken. The bug is recorded as §11 R14 (customer-facing credit loss; the code fix needs an owner decision)

### F2 · major · completeness · §"What every pod runs"
**Problem:** An operator needs to know how a pod fails at startup, and the doc doesn't say. No other arc42 chapter does either (`grep health` in 06/07/08 finds only the auth-gate list). Startup runs as a background task (`main.py:552` `asyncio.create_task(_startup())`), so uvicorn is up before migrations finish. Until it's ready, `startup_gate` returns 503 with a loading page on every path except `/health` and `/static`. After any startup exception it returns 500 ("Service failed to start") for good, until the pod restarts (`main.py:747-764`). `/health` returns 503 while starting and 500 after an error (`:1001-1010`). The chart's startup and readiness probes hit `/health` (`deployment.yaml:79-100`). The cause is logged only as `boot.startup_error` (`:550`).
**Suggestion:** Add after the bullet list: "Startup runs in the background. Until migrations, settings seed and job recovery finish, every path except `/health` and `/static` returns 503. `/health` returns 503 while starting, 500 if startup failed, and 200 once ready, and the startup and readiness probes use it. A failed startup stays failed until the pod restarts. Find the cause in the pod log under `boot.startup_error`."
**Status:** fixed: startup-gate paragraph added (verified `main.py:552` create_task, `startup_gate` 503/500 at `:748-757`)

### F3 · minor · accuracy · §"What every pod runs", lines 9 and 15
**Problem:**
- "All four Deployments" is wrong: the chart has five. `frontend-deployment.yaml` runs Next.js (`frontend/Dockerfile:29`).
- "Pods differ only in which job types their worker claims" overstates it. The ml-worker runs a different image (`mlImage`, `Dockerfile.ml`). `ML_WORKER_INTERNAL_URL` is set on web and api-worker but not on the ml-worker, so both search routes proxy on some pods and run locally on the ml-worker. And `DISABLE_JOB_WORKER` means no worker at all, not a different set of job types.

**Evidence:** `infra/charts/helvex/templates/*deployment.yaml` (5 `kind: Deployment`). `ml-worker-deployment.yaml:48`. Round 1 F3 evidence for `ML_WORKER_INTERNAL_URL`.
**Suggestion:** "The four backend Deployments (web, api-worker, ml-worker, crawler-http) run the same FastAPI app … The frontend Deployment runs Next.js ([§5.9](05g-frontend.md))." And: "Pods differ in which job types their worker claims (`JOB_TYPE_WHITELIST`, `JOB_TYPE_BLACKLIST`, or none with `DISABLE_JOB_WORKER`). The ml-worker also uses the ML image, and it's the target of `ML_WORKER_INTERNAL_URL` rather than a caller."
**Status:** fixed: "four backend Deployments … frontend runs Next.js". Pods differ also by image and `ML_WORKER_INTERNAL_URL`

### F4 · minor · consistency · neighbours of §"What every pod runs"
**Problem:** Two other chapters still contradict the new section:
- `05e-accounts-billing.md:77`: "enqueued by the web-pod scheduler". It runs on every pod.
- `09-decisions.md:21` (decision 13): "workers run the same image". The ml-worker doesn't (F3).
**Suggestion:** 05e: "enqueued by the nightly billing scheduler (every pod, guarded by 'ran today' + `dedup_key`, §6.4)". 09: "workers run the same app (the ml-worker on the ML image)".
**Status:** fixed: 05e renewal row → "billing scheduler on every pod". Decision 13 → "same app (the ml-worker on the ML image)"

### F5 · minor · diagrams · `05f-platform-api-1`
**Problem:**
- The top label "app/main.py mounts 16 routers under /api/v1" repeats the claim that round 1 F11 fixed in the prose: `simap` is mounted without a prefix (`main.py:633`).
- `companies.zefix` is in the §5.3 box while the §5.8 box says `companies.*`, so it appears in both.
- The diagram says the same thing as the bullet list at lines 69-71, so one of them is redundant.

**Suggestion:** Label: "app/main.py mounts 16 routers (all served under /api/v1)". In the §5.8 box: "companies.* (not zefix)". Then drop the bullet list and keep the links in a single sentence under the diagram, or drop the diagram.
**Status:** fixed: label "(all served under /api/v1)", "companies.* (not zefix)". The redundant bullet list is dropped and the diagram kept

### F6 · minor · completeness · §"Job runtime" details, `csv_export`
**Problem:** "charged in credits" hides two details that support staff and reviewers need:
- The charge is taken in the route, not by `job_worker`, and it's per 10k rows of the **tier cap**, not of the rows written (`jobs.py:1802-1803` `units = ceil(cap / 10_000)`, `"source": "route"`). A 5-row export on a 100k tier costs the same as a 100k-row one.
- Superadmins are neither charged nor capped.

The `job_worker` row ("credit charge and refund") suggests the worker does all the charging.
**Suggestion:** "`csv_export` is charged at enqueue in the route, per 10 000 rows of the tier cap (not of the rows written). `job_worker` refunds it if the job fails or is cancelled (I8). Superadmins are uncapped and not charged."
**Status:** fixed: verified `units = ceil(cap/10_000)` (`jobs.py:1803`). The csv_export detail names the route-side charge per tier cap, the refund via `job_worker` (I8), superadmins and the status endpoint

### F7 · nit · consistency · §"HTTP API surface" table rows `routes.search`, `companies.zefix`
**Problem:** The pointer list says `search` and `companies.zefix` are documented in §5.3, but both also have rows here, with different wording (`05a:93` "Global search across companies, persons and auditors" vs here "semantic search … also global search"). That gives two homes for the same router.
**Suggestion:** Keep one home. Either move the semantic-search sentence into `05a:93` and drop both rows here, or drop them from the §5.3 pointer list.
**Status:** fixed: one home per router. The semantic-search sentence moved into §5.3 (`05a` routes.search row), and the `routes.search` and `companies.zefix` rows were dropped here

## Checked and correct (round 2, new or changed claims)

- 16 `include_router` calls (`main.py:620-635`), and the diagram's router names add up to 16. `simap` has no prefix (`:633`).
- Lifespan order: migrations → seed → `_recover_jobs_and_start_worker` (requeue, zombie cancel, resume, prune) → geocode enqueue → both schedulers (`main.py:537-545`). No role gate.
- All backend Dockerfiles start `uvicorn app.main:app` (`Dockerfile:75`, `Dockerfile.ml:25`). No chart template overrides `command`/`args`.
- `§6.4` anchor `#64-scheduled-work` resolves. R10–R13 exist in `11-risks.md`.
- `05a` is §5.3 and `05e` is §5.7 (their headings).
- `companies.search` proxies `/semantic-search` with a fuzzy fallback. `/keywords/search`, `/clusters/search` and `/demo` exist (`companies/search.py:55-119`).
- `routes.search` `/search/semantic` and `/search/global` exist (`search.py:38,120`). Empty results on proxy failure (`:63-65`).
- `companies.detail`: google-search, serp-analysis, noga-v2-explain, website, simap-awards, web-extracts promote/delete (decorator lines in the F9 table).
- `cleanup_job_runs`: defaults are 30 days, 20 per type and chunks of 1000. Superadmin-only trigger at `POST /maintenance/cleanup-job-runs` (`jobs.py:2145-2150`). The startup prune has no floor and no chunking (`job_run.py:653-672`).
- `csv_export` worker: honours `row_limit`, 7-day presigned URL, one key per user.
- `/metrics` is exposed by `Instrumentator` (`main.py:618`) and isn't public (`:65-73`).
- `s3_client` crawl-bucket fallback (`s3_client.py:143-146`).
- `app/schemas/` holds exactly `billing`, `company`, `company_error`, `note`, `user` (`git ls-files`).
- Four `app/api/*_client.py` shims exist. `routes/jobs.py` is 2389 lines.
- The error-centre path `/app/admin/errors` agrees across 05f, 05g and 08.

## Gates (doc-fix round 2, all three docs)

`render_diagrams.py` ok (17 diagrams, idempotent, alt texts kept) · `gen_arch_docs.py` ok ·
`tests/test_architecture_guards.py` 3 passed · lint 06-runtime 0, 05f 0, 05b 0, 11-risks 0.

## Also fixed (shared)

- `05a-register-data.md`: `routes.search` row now holds the semantic-search detail (single home).
- `05e-accounts-billing.md`, `09-decisions.md`: "every pod" and "same app" wording.
- `ARCHITECTURE.md` "Website verdict": no-extract branch, dead `classify_search_results`, ladder with `unreachable`.
- `11-risks.md`: R13 extended, new R14 (CSV export loses credits), R15 (`mark_paused` ownership), R16 (`_ML_ONLY_JOB_TYPES`).
- Tooling: `render_diagrams.py` preserves alt text. `doc_lint.py` knows HTTP methods.

## Tooling notes

- `doc_lint.py` reports 0 issues. It can't catch F1: a route that names a module that doesn't exist. A guard test that imports every `app.api.routes.*` module and AST-checks local `from app.… import` statements inside function bodies would catch it. Those imports are lazy, so normal import-time tests miss them.
