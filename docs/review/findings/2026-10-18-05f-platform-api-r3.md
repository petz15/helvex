# Review: docs/arc42/05f-platform-api.md (round 3, 2026-10-18)

| Accuracy | Readability | Structure | Completeness | Consistency | Diagrams | Overall |
|---|---|---|---|---|---|---|
| 3 | 4 | 4 | 4 | 3 | 5 | 3 |

6 findings (1 blocker, 1 major, 3 minor, 1 nit). None dropped. Lint: 0 issues.

## Round 2 fixes: verification

| R2 | Verdict | Notes |
|---|---|---|
| F1 (doc) | confirmed | The doc names `POST /jobs/enqueue/csv-export` as the export path, and the code agrees (see below) |
| F1 (code, was deferred) | confirmed, now fixed in code | `GET /companies/export.csv` is gone: `list.py` is 154 lines and holds only `list_companies`. Its docstring points to `routes.jobs`. No frontend reference is left (`grep -rn export.csv frontend/src` only finds the SIMAP export and a `download=` attribute). `tests/test_csv_export.py::test_broken_get_export_route_is_gone` guards it. `CSVExportBody` now carries every list filter (`jobs.py:1720-1765`), and `export_filter_kwargs` (`csv_export.py:99`) maps them, both test-guarded. The POST still passes `params["row_limit"]` (`jobs.py:1850`). The doc's "only export entry point" agrees with the code. The change is uncommitted and undeployed, which §11 R14 covers ("Open: deploy") |
| F2 | **wanting** | The paragraph holds for the web Deployment only. The api-worker, ml-worker and crawler-http Deployments have no probes, so the "probes use it" and "stays failed until the pod restarts" sentences mislead an operator about the workers. See F2 below |
| F3 | confirmed | Lines 9-18 match the five Deployments and the ml-worker image |
| F4 | confirmed | `05e:77` says "billing scheduler on every pod". `09:21` says "(the ml-worker on the ML image)" |
| F5 | confirmed | The SVG contains "all served under /api/v1" and "not zefix". The bullet list is gone |
| F6 | confirmed | The route-side charge is `units = max(1, ceil(cap / 10_000))` (`jobs.py:1823-1824`), `source: "route"`, and superadmins are skipped (`:1803-1804,1822`). The refund sentence it added is wrong for two cancel paths (F1 below) |
| F7 | confirmed | `05a:93` holds the semantic-search sentence. The `routes.search` and `companies.zefix` rows are gone here |

**6 confirmed, 1 wanting (F2).** The deferred code part of round-2 F1 is now resolved in code.

## Findings

### F1 · blocker · accuracy · §"Job runtime" details, `csv_export`, line 97-98
**Problem:** "`job_worker` refunds the charge if the job fails or is cancelled (I8)" is false for the two most common export cancels:
1. **Cancelled while queued.** `POST /jobs/{id}/cancel` on a queued or paused job calls `crud.mark_cancelled` directly (`jobs.py:166-168`). Nothing refunds. `_refund_job_credits_if_needed` has exactly two call sites, both in the running path of `_run_job` (`job_worker.py:590` `JobCancelledError`, `:603` exception). `tests/test_credit_refund.py:31` calls the refund function with `reason="cancelled_before_start"`, but no production code does (`grep -rn cancelled_before_start app` is empty). So the test passes while the path doesn't exist.
2. **Superseded by a new export.** `enqueue_csv_export` charges and then calls `crud.cancel_active_csv_exports` (`jobs.py:1847`). That sets `status='cancelled'` on queued, running and paused exports with no refund (`job_run.py:633-650`). A user who clicks "export" twice pays twice.
3. **Worse for a running export (code reading, needs a test).** `cancel_active_csv_exports` sets `status`, not `cancel_requested`. Within `_FLAG_POLL_INTERVAL`, the running execution's `_assert_not_cancelled` sees `status != "running"` and raises `JobPausedError(reason="shutdown")` (`job_worker.py:521-525`). `mark_paused` then overwrites `cancelled` with `paused` / `shutdown` (`job_run.py:481-503`, no status guard, same class as §11 R15). The stale-job sweep re-queues `shutdown` pauses once the heartbeat is older than 120 s (`job_worker.py:706`, `AUTO_RESUMABLE_PAUSE_REASONS`). So the superseded export runs again, with the old filters, and writes to the same `{user_id}/export.csv` key (`s3_client.py:109`). The user's new download link can end up serving the old export's rows.

A support person reading this line will tell a customer the credits came back automatically. A developer will believe I8 covers cancels.
**Evidence:** Lines as cited. `grep -rn "_refund_job_credits_if_needed" app` → definition plus `job_worker.py:590,603` only. `06-runtime.md:78` (`queued --> cancelled` with no refund) is right, and this doc contradicts it.
**Suggestion:** Doc: "`job_worker` refunds the charge when a *running* export fails or is cancelled (I8). A cancel before the job starts, or a new export that supersedes it, doesn't refund today (§11 R17)." Add R17 to `11-risks.md`: "Pre-charged jobs cancelled before they run aren't refunded (`cancel_job` queued branch, `cancel_active_csv_exports`). A superseded running `csv_export` is resurrected by the sweep and can overwrite the new file." Code owner, out of scope for doc-fix: refund in `cancel_job`'s queued branch and in `cancel_active_csv_exports`. Have `cancel_active_csv_exports` set `cancel_requested` on running jobs instead of `status`. Guard `mark_paused` with `status = 'running'`. Add a test for each cancel path that asserts a refund row exists. Also check I8 in `REVIEW_GUIDE.md:48`, which makes the same claim.
**Status:** open

### F2 · major · accuracy · §"What every pod runs", lines 20-23 (round-2 F2 fix)
**Problem:** "the startup and readiness probes use it. A failed startup stays failed until the pod restarts." Only the web Deployment has probes (`deployment.yaml:79-100`: startup, liveness and readiness, all on `/health`). `api-worker-deployment.yaml`, `ml-worker-deployment.yaml` and `crawler-http-deployment.yaml` have none (`grep -c Probe` → 0). The consequences differ, and an on-call operator needs both:
- **Web pod:** a failed startup makes `/health` return 500. The startup probe (`failureThreshold: 90`, `periodSeconds: 10`) gives up after at most 15 minutes, and the kubelet restarts the container. So it restarts by itself, slowly. Repeated failures show up as restarts or CrashLoopBackOff, not as a pod that stays stuck.
- **Worker pods:** nothing restarts them. `_recover_jobs_and_start_worker` runs only after migrations and seed succeed (`main.py:532-542`). A worker whose startup raised shows `Running` and `Ready`, claims no jobs, and stays that way until someone restarts it by hand. On the ml-worker, the proxied search calls also get 503 from `startup_gate`, and `routes.search` turns that into empty results.
- Minor: startup also covers the geocode enqueue and the scheduler start (`main.py:543-545`), not only "migrations, settings seed and job recovery".

**Suggestion:** Replace the last two sentences with: "Only the web Deployment probes `/health` (startup, liveness, readiness). If its startup fails, the startup probe restarts the container after at most 15 minutes. The worker Deployments have no probes. A worker whose startup failed looks `Running` and `Ready` but claims no jobs, so restart it by hand. In both cases, find the cause in the pod log under `boot.startup_error`." Consider adding a §11 risk or a chart change (probes on the workers).
**Status:** open

### F3 · minor · consistency · `ARCHITECTURE.md` vs §"Job runtime" `csv_export`
**Problem:** `ARCHITECTURE.md` still contradicts this doc and the code in three places:
- `:1770`: "The two export routes (`companies/list.py::export_companies_csv`, `jobs.py::enqueue_csv_export`)". The first was deleted. `:810` in the same file already says it was removed.
- `:254`: "Enqueue **unlimited** async CSV export". It's tier-capped (`jobs.py:1802-1811`).
- `:794`: `POST /jobs/enqueue/csv-export` "5 calls / 10 min". It's tier-aware: free 1/15 min, simple 3/10 min, explorer and paid 5/10 min (`rate_limit.py:24,30,36,43`).

**Suggestion:** `:1770` → "The export route (`jobs.py::enqueue_csv_export`) charges …". `:254` → "Enqueue a tier-capped async CSV export (max 1 active per user)". `:794` → "1 / 15 min (free), 3 / 10 min (simple), 5 / 10 min (explorer and above)".
**Status:** open

### F4 · minor · completeness · §"Job runtime" details, `csv_export`
**Problem:** Three things that support staff and operators ask about are missing:
- The R14 pointer was dropped when the GET route went away. R14 still has open work for operators: deploy, then decide refunds with `scripts/sql/csv_export_lost_credits.sql`.
- If the exports bucket isn't configured, the route returns 503 "S3 export storage is not configured" before it charges (`jobs.py:1798-1800`).
- Users without an org get the 100-row free cap and aren't charged (`jobs.py:1809-1811,1822`). The doc names only superadmins.

**Suggestion:** Append: "Without S3 export config the route returns 503 before charging. Users without an org get the free 100-row cap and no charge. Past exports lost credits through the removed `GET /companies/export.csv` (§11 R14)."
**Status:** open

### F5 · minor · readability · §"Job runtime" details, `csv_export` bullet (lines 93-99)
**Problem:** One bullet carries nine facts: entry point, rate limit, filter mapping, its test, the status endpoint, the cap, the charge, the refund, superadmins, link expiry and overwrite. "keeps the three in step" has no clear antecedent. The reader has to work out that it means the list route's query parameters, `CSVExportBody` and `_apply_filters`.
**Suggestion:** Split it into a short table or sub-bullets: *Start* (`POST /jobs/enqueue/csv-export`, tier-aware rate limit) · *Filters* ("`CSVExportBody` accepts every `GET /companies/` filter, and `export_filter_kwargs` maps them to `_apply_filters`. `tests/test_csv_export.py` fails if either drifts.") · *Cost* (charge, refund per F1) · *Result* (`GET /jobs/csv-export/status`, 7-day link, one object per user, overwritten by the next export).
**Status:** open

### F6 · nit · accuracy · §"Job runtime" details, line 93
**Problem:** "the only export entry point" reads as global. `GET /simap/export.csv` (`simap.py:195`) is a second CSV export. It's synchronous, capped at 10 000 rows, uncharged and not rate-limited, and it includes company names and UIDs. That's arguably fine, but a reviewer checking "all exports are metered" would be misled.
**Suggestion:** "the only *company-list* export entry point (SIMAP awards have their own synchronous, uncharged `GET /simap/export.csv`, §5.3)."
**Status:** open

## Checked and correct (round 3, new or changed claims)

- `GET /companies/export.csv` no longer exists. `list.py` (154 lines) holds only `list_companies`, with its own 200 per 5 min rate limit. No frontend link to it is left.
- `POST /jobs/enqueue/csv-export` (`jobs.py:1779`) uses tier-aware `check_job_rate_limit` (`:1815`), caps with `get_export_limit` (`:1808`), passes `row_limit` (`:1850`) and charges `bulk_export_basic` per 10k of the cap with `source: "route"` (`:1821-1845`). Superadmins are uncapped and uncharged.
- `GET /jobs/csv-export/status` (`jobs.py:1876`) returns the presigned link when the job is completed and not expired.
- `CSVExportBody` has every list filter. `export_filter_kwargs` is derived from `_apply_filters`' signature (`csv_export.py:90-110`). `tests/test_csv_export.py` checks list → body and body → `_apply_filters`, and that the GET route stays gone.
- Worker: `row_limit` `None` means unlimited (`csv_export.py:128`), with a temp file and paged `list_companies` calls.
- `routes.jobs` is 2417 lines ("2.4k").
- `crud.company._apply_filters` exists (`company.py:84`) and backs the list.
- Diagram SVG `viewBox 0 0 1121 340`. Labels match the source and the table.
- Startup: `asyncio.create_task(_startup())` (`main.py:552`). `/health` returns 500 on error, 503 while starting, 200 when ready (`:1002-1010`). `boot.startup_error` is logged at `:550`.
- `05e:77`, `09:21` and `05a:93` match this doc (round-2 F4 and F7).
- `11-risks.md` R14 describes the fix and the open deploy and refund steps.

## Tooling notes

- The codegraph index is stale for `list.py`: `codegraph explore` still lists `export_companies_csv → _enqueue_or_http_error`. Re-index before the next round, or confirm deletions with grep.
- `doc_lint.py` 0 issues. F1 and F2 are semantic and can't be linted. A chart guard ("every backend Deployment declares a probe, or the doc says it doesn't") would catch F2-type drift.
