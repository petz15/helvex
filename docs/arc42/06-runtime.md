# 6. Runtime view

This chapter covers four runtime scenarios.

- the job lifecycle and what happens on a pod restart (6.1, for all readers)
- the enrichment pipeline (6.2, for new developers)
- credit top-up (6.3, for reviewers)
- scheduled work (6.4, for operators)

Component details are in §5.x, and where each pod runs is in §7.

## 6.1 Background job: enqueue, claim, run, recover

Every long-running operation is a row in `job_runs`. This is the most important runtime mechanism in Helvex.

<!-- diagram: 06-runtime-1 -->
![6.1 Job enqueue, claim and run (sequence)](img/06-runtime-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
sequenceDiagram
  autonumber
  actor U as User / scheduler
  participant R as api.routes
  participant Q as _enqueue_job_in_session
  participant DB as Postgres (job_runs)
  participant W as Worker pod<br/>_job_worker_loop
  participant H as JOB_HANDLERS[type]

  U->>R: POST /api/v1/... (start job)
  R->>Q: enqueue_job(type, params, org)
  Q->>DB: find_active_by_dedup_key
  alt active job with the same dedup_key
    Q-->>R: return it (paused → re-queued, over the restart cap → failed, then a new row)
  else new
    Q->>Q: _preflight_job + _apply_credit_deduction_if_needed
    Q->>DB: INSERT status=queued
    Q-->>R: job id
  end
  loop every poll (5 s)
    W->>W: _run_recovery_sweep (every 180 s)
    W->>DB: claim_next_job (one UPDATE … SKIP LOCKED)
    DB-->>W: job id (only this pod gets it)
  end
  W->>H: _run_job → handler(JobContext)
  par while running
    Note over W,DB: heartbeat thread stamps last_heartbeat_at every 30 s
  and
    H->>DB: ctx.progress(done, total, stats) per chunk
    H->>DB: get_job_flags (≤ every 2 s) for cancel / pause
  end
  alt success
    H-->>W: (stats, message)
    W->>DB: mark_completed (+ optional email)
  else failed / cancelled
    W->>DB: status failed/cancelled + _refund_job_credits_if_needed
  end
  Note over R,DB: The UI follows progress via SSE (stream_active_jobs), which polls job_runs.
```

</details>
<!-- /diagram -->

In prod the web pod runs no job worker (`DISABLE_JOB_WORKER`). A worker pod claims the new row within 5 s
(`JOB_POLL_INTERVAL`) if one of its slots (`JOB_WORKER_CONCURRENCY`) is free, otherwise when a slot frees up.
`kick_job_worker` skips the poll wait only on a pod that runs its own loop.

<!-- diagram: 06-runtime-2 -->
![6.1 Job states and transitions](img/06-runtime-2.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
stateDiagram-v2
  [*] --> queued: enqueue (dedup + credits)
  queued --> running: claim_next_job (SKIP LOCKED)
  queued --> cancelled: cancel, or zombie sweep at startup
  running --> completed
  running --> failed: exception → refund
  running --> failed: more than 5 restarts (MAX_RESTART_COUNT)
  running --> cancelled: cancel_requested → refund
  running --> paused: pause_requested (user) / SIGTERM (shutdown)
  running --> queued: preempt (re-queued at once)
  running --> queued: heartbeat older than 300 s (pod died)
  paused --> queued: resume or re-trigger (any reason), or recovery sweep (not user)
  paused --> cancelled: cancel
  running --> waiting_external: JobWaitingExternalSignal (LLM Batch API)
  waiting_external --> completed: _llm_poll_loop sees batch done
  waiting_external --> failed: batch error
  completed --> [*]
  failed --> [*]
  cancelled --> [*]
```

</details>
<!-- /diagram -->

**Preempt:** on the ml-worker only, a crawl job yields to a queued ML job and is re-queued at once (see §5.4, "Where
crawls run").

**Invariants (don't break them):**
- Claiming is a single statement.
- `_HEARTBEAT_INTERVAL` (30 s) must stay well below both stale thresholds: 300 s for requeue and 120 s for resuming
  auto-paused jobs. Change them together.
- The recovery sweep never resumes a `pause_reason='user'` job. A new trigger of the same job type does.
- Every job type must be on some worker's whitelist (`tests/test_job_whitelists.py`, and the viewer's Jobs tab).

### 6.1.1 Pod restart: what happens to running jobs

Deploys, rollout restarts and out-of-memory (OOM) kills are the most common operator events. On **shutdown** (SIGTERM):
1. The lifespan calls `request_shutdown`, which wakes the poller and waits for in-flight jobs.
2. Each job reaches its next checkpoint and saves itself as `paused` with `pause_reason='shutdown'`.
3. `request_shutdown` waits up to 30 s (`JOB_SHUTDOWN_JOIN_TIMEOUT` 25 s + one poll), inside every pod's 60 s grace
   period (`terminationGracePeriodSeconds`). A job that doesn't reach a checkpoint in time stays `running`. The stale
   sweep re-queues it about 5 min later.

On **startup**, `_recover_jobs_and_start_worker` (`app/main.py`) runs these steps in order:
1. `requeue_interrupted_jobs`: `running` jobs with a heartbeat older than 300 s go back to `queued`, or to `failed`
   after more than 5 restarts.
2. `cancel_zombie_queued_jobs`: queued jobs that already had `cancel_requested` become `cancelled`.
3. `resume_all_paused_jobs(min_heartbeat_age_seconds=120)`: shutdown and preempt pauses are re-queued. The 120 s
   guard stops a new pod from stealing a job that an old pod is still draining during a rolling deploy.
4. `delete_old_finished_jobs(keep_days=30)`: terminal jobs older than 30 days are deleted (see §11 R12).
5. `kick_job_worker` starts the loop (unless `DISABLE_JOB_WORKER`).

A stale execution also stops itself. `_assert_not_cancelled` compares the row's `started_at` with its own. If another
pod re-claimed the job, the old execution raises a shutdown pause. Because `mark_paused` doesn't check ownership, this
also pauses the new execution. The job resumes on the next recovery sweep, within about 3–5 min (§11 R15).

## 6.2 Company enrichment pipeline

This section shows how a register entry becomes a scored, website-verified company. Rectangles are job types and
cylinders are stores. `website_status` is the website verdict that `web_extract` writes.

Auto-enqueues:
- `shab_daily` starts `sogc_preprocess` and `extract_sogc_persons`, but only if it imported something. It also
  starts `detail` jobs for new UIDs.
- `web_crawl_http` starts `web_crawl_playwright` on JS or bot blocks (in phase B: `web_crawl_content_playwright`),
  and `web_extract`.
- `web_extract` starts `web_crawl_content` once identity is confirmed, and goes back to `web_crawl_http` for a
  fallback candidate.

Everything else is started by an operator or a schedule.

<!-- diagram: 06-runtime-3 -->
![6.2 Company enrichment pipeline](img/06-runtime-3.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart TB
  subgraph reg["Register (api-worker)"]
    direction LR
    bulk["bulk<br/>Zefix canton scan"] --> detail["detail / initial<br/>purpose, address,<br/>offline geocode"]
    uid["uid_import<br/>gap fill"] --> uiddet["uid_detail"]
    shab["shab_daily"] --> pre["sogc_preprocess"]
    shab --> persons["extract_sogc_persons"]
    shab -->|new UIDs| detail
    simap["simap_daily"]
  end

  subgraph find["Find website (api-worker / crawler-http)"]
    direction LR
    search["web_search_batch<br/>Serper or ScrapingDog (setting)"] --> cand[("company_url_candidates")]
    cand --> select["web_select_url<br/>(manual switch)"]
  end

  subgraph crawlb["Crawl (crawler-http, ml-worker)"]
    direction LR
    http["web_crawl_http<br/>httpx → curl_cffi"] -->|js / bot block| pw["web_crawl_playwright"]
    pw -->|bot block, manual| ext["web_crawl_external<br/>ScrapingDog (paid)"]
    http --> s3[("S3 raw HTML")]
    pw --> s3
    ext --> s3
  end

  subgraph extract["Extract + verify (crawler-http, ml-worker)"]
    direction LR
    wx["web_extract<br/>UID, address, contacts,<br/>team, services, evidence"] --> verdict[("website_status<br/>website verdict")]
    wx -->|identity confirmed| content["web_crawl_content<br/>phase B: whole site"]
    content -->|js / bot block| cpw["web_crawl_content_playwright"]
    wx -->|fallback candidate| http
  end

  subgraph classify["Classify + score (ml-worker / api-worker)"]
    direction LR
    lang["detect_language_bulk"] --> noga["reclassify_noga<br/>pgvector + tokens"]
    llm["claude_classify<br/>Batch API"]
    rescore["rescore_scope<br/>per org / user"]
  end

  detail --> search
  cand --> http
  select --> http
  s3 --> wx
  verdict --> rescore
  noga --> rescore
  llm --> rescore
  detail --> lang
```

</details>
<!-- /diagram -->

Escalation keeps costs down: httpx → curl_cffi (Chrome TLS) → Playwright → ScrapingDog. Only identity-phase Playwright
bot blocks reach the paid tier, and only when a ScrapingDog key is configured. An operator starts that tier, never
the pipeline. Search uses one provider, set by `google_search_provider`. A failing provider backs off; it doesn't
fall back to the other one.

## 6.3 Credit top-up

This is Flow B from [payment-flows.md](../payment-flows.md), shortened. It's for reviewers of the most complex
function in the codebase, `worldline_return` (see Hotspots).

<!-- diagram: 06-runtime-4 -->
![6.3 Credit top-up](img/06-runtime-4.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
sequenceDiagram
  autonumber
  actor U as User
  participant FE as frontend
  participant API as routes.billing.checkout
  participant SP as Saferpay (Worldline)
  participant RET as routes.billing.webhooks.worldline_return
  participant DB as Postgres

  U->>FE: Buy credits
  FE->>API: POST /billing/checkout/topup
  API->>SP: Transaction/Initialize (amount, signed return + notify URLs)
  SP-->>API: Token, RedirectUrl
  API->>DB: payment_transactions (pending, external_id=Token)
  API-->>FE: checkout_url
  FE->>SP: redirect, user pays on hosted form
  SP->>RET: GET …/worldline/return?ctx=signed (browser)
  SP->>RET: GET …/worldline/return?ctx=signed&source=notify (server to server)
  Note over RET: idempotent per Token: an already authorized/captured payment is skipped
  RET->>SP: Transaction/Authorize (+ RegisterAlias if saving card)
  Note over RET: authorized amount re-checked (CHF, 1 % tolerance)
  RET->>SP: Transaction/Capture
  RET->>DB: credits + tier bonus → org_credit_transactions (on authorized or captured)
  RET-->>U: redirect to billing page
```

</details>
<!-- /diagram -->

The server-to-server notify grants the credits even if the user closes the tab. A failed capture still grants
credits, because credits apply on `authorized` too. With the Payment Page interface (`use_payment_page`), the flow
uses PaymentPage Initialize and Assert instead of the Transaction calls.

## 6.4 Scheduled work

This table tells operators when each scheduled job runs and why it might not have.

**Every pod** (web and workers) starts the same scheduler threads from the app lifespan. They only enqueue; the
workers do the work. Each thread wakes every 10 minutes. Inside its hour window (Europe/Zurich), it checks whether
the job already ran today, then enqueues through the dedup-aware `_enqueue_job_in_session`. The dedup key only blocks
a second *active* row, so the "ran today" check does the real work, and two jobs use a weak version of it (below).
**A new scheduler must use a real `has_*_run_today` check plus the dedup key** (see §11 R13).

| Thread | Window (Europe/Zurich) | Enqueues | Run-once guard |
|---|---|---|---|
| `_start_nightly_billing_scheduler` | 01:00–01:59 | `billing_renewal` | in the last 20 jobs today + dedup key (**weak**, R13) |
| `_start_nightly_shab_scheduler` | 02:00–02:59 | `shab_daily` for yesterday (→ `sogc_preprocess`, `extract_sogc_persons`, `detail`) | `has_shab_daily_run_today` + dedup key |
| `_start_nightly_shab_scheduler` | 03:00–03:59 | `reclassify_noga` (missing and stale classifications) | `has_noga_nightly_run_today` + dedup key |
| `_start_nightly_shab_scheduler` | 04:00–04:59 | `simap_daily`, `discover_directory_domains` | `has_simap_daily_run_today`; directory discovery: in the last 50 jobs today (**weak**). Both + dedup key |
| `_llm_poll_loop` (every pod with a job worker) | every 5 min | completes or fails `waiting_external` batch jobs | — |
| lifespan startup | once | `re_geocode`, if building-level geocoding hasn't run yet | setting `geocoding_building_level_done` + active job in the last 50. No dedup key (R13) |
| **none** | — | `saved_view_alerts`: only `POST /admin/jobs/saved-view-alerts` enqueues it ([§11](11-risks.md) R5) | — |

The `has_*_run_today` checks ignore failed and cancelled runs, so a failed nightly job is retried on each 10-minute
wake until its hour ends.
