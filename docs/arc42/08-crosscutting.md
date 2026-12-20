# 8. Cross-cutting concepts

## 8.1 Multi-tenancy: global facts, scoped opinions

<!-- diagram: 08-crosscutting-1 -->
![8.1 Multi-tenancy: global facts, scoped opinions](img/08-crosscutting-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart LR
  subgraph global["Global (shared by all orgs)"]
    c["companies<br/>register facts"]
    w["company_web_extract,<br/>company_web_pages, crawl state"]
    s["sogc_*, simap_*"]
  end
  subgraph org["Per org"]
    ocs["org_company_state<br/>review status, tags, contacts"]
    ai["org_company_ai<br/>AI score + data"]
  end
  subgraph scope["Per scope (org, or org + user)"]
    cs["company_score<br/>flex / web / combined"]
  end
  c --> ocs & ai & cs
  w --> cs
```

</details>
<!-- /diagram -->

- Add no **new** workflow-state or score columns to `companies`. Use an overlay keyed by `(org_id[, user_id], company_id)`.
  The legacy `companies.*_score` columns stay dual-written until the rework finishes (see the status line below).
- Scoring config resolves as AppSetting → OrgSetting → UserOrgSetting (`services/scoring/config_resolution.py`), and
  `rescore_scope` materialises it.
- **Status:** phases 1–4 are done. Legacy score columns on `companies` are still dual-written, and map and CSV export
  still filter on them ([§11](11-risks.md)).

## 8.2 Batch processing at 700k rows

- Keyset pagination in chunks, a commit per chunk, `ctx.progress()` per chunk, `ctx.assert_not_cancelled()` between companies.
- Resumable: handlers read `ctx.resume_from` (cursor), so a pause or pod restart continues where it stopped.
- Concurrency multiplies: `JOB_WORKER_CONCURRENCY × job fan-out (crawl_concurrency)`. Size pod memory for the product.

## 8.3 Authentication and authorisation

- Session cookie (itsdangerous, 8 h sliding) **or** JWT bearer, resolved in `app/auth.py` and `app/api/deps.py`.
- An `auth_gate` middleware protects everything except `/health`, `/static`, `/login`, `/api/v1/auth/*`, billing webhooks
  and the demo endpoint.
- Roles: org member/admin, plus superadmin for platform operations (imports, crawls, settings).
- IP-based rate limits on auth routes. The real client IP comes via PROXY protocol from the Hetzner LB.

## 8.4 Cost and credit metering

- Credits: integer units (1 credit = 0.0001 CHF). Tier bonus credits are granted on top-up.
- Jobs that consume paid APIs are charged at enqueue (`_apply_credit_deduction_if_needed`) and refunded on failure or
  cancel. Superadmin orgs have `credits_unlimited`.
- External APIs have daily quotas and circuit breakers with backoff (Serper, ScrapingDog).

## 8.5 Crawler safety

SSRF guard on every tier (httpx, curl_cffi, Playwright), bounded decompression (only gzip/deflate is accepted), capped
page and blob sizes, robots/sitemap discovery, per-company page budgets, and raw HTML in S3, never rendered to users.

## 8.6 Observability

- Job progress and events live in `job_runs` / `job_run_events` and stream to the UI via SSE.
- `/metrics` exposes Prometheus counters such as `crawl_result_total{tier,status}`. The monitoring stack is currently
  disabled in prod.
- `activity_log`, `audit_log` and `security_events` record user actions and the security trail.
- `company_errors` plus `/app/admin/errors` form the data-quality error centre.

## 8.7 Internationalisation

UI in DE/FR/IT/EN. Company purpose language is detected (lingua) and matched against NOGA descriptions in the same
language.
