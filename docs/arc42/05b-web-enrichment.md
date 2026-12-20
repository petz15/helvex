# 5.4 Web enrichment: search, crawl, extract, verify

This domain finds each company's website, proves that the site belongs to the company, and extracts facts from it. It's
the largest domain, spread over `services/enrichment`, `job_handlers/web_crawl.py` and `crud.crawler`.

For the order in which these jobs run, see [6. Runtime](06-runtime.md) (pipeline flow). For thresholds and scoring
details, see ARCHITECTURE.md "Website verdict". For the reasoning, see decision 7 in [§9](09-decisions.md) and
[web-identity-rework](../code-review/web-identity-rework.md) (phase 3 shipped). The wider, mostly unimplemented plan is
[web-pipeline-holistic-rework](../code-review/web-pipeline-holistic-rework.md). Geocoding belongs to the register
`detail` flow ([§5.3](05a-register-data.md)).

<!-- diagram: 05b-web-enrichment-1 -->
![5.4 Web enrichment: search, crawl, extract, verify](img/05b-web-enrichment-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart TB
  subgraph search["1 · Search (web_search_batch)"]
    direction LR
    prov["clients.google_search_client (Serper)<br/>or scrapingdog_search_client, per setting"] --> wen["web_enrichment<br/>run_batch_collect"]
    gsf["crud.google_scoring_filter"] --> wen
  end
  t_uc[("company_search_results → company_url_candidates → company_crawl_state")]

  subgraph crawl["2 · Crawl (web_crawl_*)"]
    direction LR
    tiers["crawler tiers: crawler_http → crawler_playwright → crawler_external (paid)<br/>shared: crawler_common, crawler_sitemap"]
  end
  t_wp[("company_web_pages + S3 raw HTML")]

  subgraph ext["3 · Extract + verify (web_extract, directory_crawl)"]
    direction LR
    cx["crawler_extract"] --> t_wx[("company_web_extract")] --> ws["website_status<br/>compute_verdict"]
    de["directory_extract"] --> t_dd[("company_directory_data")]
  end
  t_co[("companies.website_status / website_url")]

  wen --> t_uc --> tiers --> t_wp --> cx
  t_uc -->|directory domains| de
  ws --> t_co
  tiers -.->|identity phase ended without extract: none / unreachable| t_co
```

</details>
<!-- /diagram -->

## Jobs

This table shows which job does what, and which pod runs it (taken from the Helm whitelists). Phase A is the
identity phase, phase B the content phase (glossary).

| Job type | Pod(s) | What it does |
|---|---|---|
| `web_search_batch` | api-worker | Searches each company with the provider set in `google_search_provider` (Serper or ScrapingDog), stores raw results and upserts URL candidates (more below) |
| `web_url_populate` | crawler-http | Backfills URL candidates for companies searched before the search step created them inline (`_sync_url_candidates`) |
| `web_select_url` | crawler-http | Switches a company's selected URL candidate to the one a user picked, and resets its crawl state |
| `web_crawl_http` | crawler-http, ml-worker | Phase A: `SKIP LOCKED` claim, robots/sitemap, identity pages to S3. Escalates JS or bot blocks to `web_crawl_playwright`, and auto-enqueues `web_extract` |
| `web_crawl_playwright` | ml-worker | Phase A in a real browser, for JS or bot-blocked sites |
| `web_crawl_external` | crawler-http, ml-worker | Paid ScrapingDog tier, identity phase only. Never auto-enqueued (more below) |
| `web_extract` | crawler-http, ml-worker | Parses stored HTML into facts and an identity category. Starts phase B, or goes back to `web_crawl_http` for a fallback candidate (more below) |
| `web_crawl_content` | crawler-http, ml-worker | Phase B over HTTP: crawls the whole site breadth-first once identity is confirmed |
| `web_crawl_content_playwright` | ml-worker | Phase B in a real browser, for JS or bot-blocked sites |
| `web_crawl_single` | crawler-http | Interactive single-company crawl from the company page |
| `reopen_identity` | crawler-http | Re-opens retired companies for identity crawling after extractor fixes |
| `recompute_website_status` | api-worker | Recomputes the website verdict, `web_score` and `combined_score` for every searched company, keyset-chunked. No API cost |
| `directory_crawl` | crawler-http | Fetches directory profile pages (moneyhouse, local.ch …) for candidates on known directory domains. Text goes to `company_directory_data` (no S3) and feeds `claude_classify` |
| `discover_directory_domains` | api-worker | Flags high-frequency candidate domains as `pending_review` directory domains |
| `re_geocode` | api-worker | Re-geocodes all addresses at building level |
| `recalculate_google_scores` | api-worker | Re-scores search results against company profiles |

Details for the shortened rows:
- **`web_search_batch`:** a circuit breaker stops the run after a burst of provider failures, and that provider then
  backs off. There's one active instance per org. It doesn't claim rows, so parallel runs would overlap.
- **`web_crawl_external`:** claims only companies that Playwright escalated after a bot block. Trigger it from the
  crawler admin. It handles 100 companies per run by default (never more than 500), 2 pages each, and does nothing
  without a ScrapingDog key.
- **`web_extract`:** extracts the UID (checksum-checked), address match, phones and emails, socials, team, services,
  about text and the evidence ledger.

### Where crawls run

crawler-http is the main crawl pod. On the ml-worker, crawl jobs and `web_extract` run as **idle-fill**. They check
the queue between batches and pause (`pause_reason='preempt'`, re-queued at once) when a job they yield to is waiting:

- Browser crawls (`web_crawl_playwright`, `web_crawl_content_playwright`) yield only to the ML types in
  `_ML_ONLY_JOB_TYPES`, never to each other.
- Every other crawl type and `web_extract` yield to those ML types and to queued browser crawls.

`enrich_web_purpose_sim` and `strip_purpose_semantic` aren't in `_ML_ONLY_JOB_TYPES`, so crawls don't yield to them
(§11 R16). Preemption is off on every other pod.

In-flight work per pod is `JOB_WORKER_CONCURRENCY` × the job's `crawl_concurrency` parameter (default 40 for
`web_crawl_http`, 2 for `web_crawl_content_playwright`). The in-job parameter is the throughput lever. Raise the pod's
concurrency only to stop a long crawl from blocking short jobs, and re-check the memory limit whenever either number
changes. Page parsing and S3 upload share one per-pod pool, `CRAWL_PAGE_WORKERS` (default 12 in code; the `values.yaml`
comment saying 32 is stale). The ml-worker stays at concurrency 1, because each Playwright job starts `crawl_concurrency`
Chromium processes.

## Invariants

Each rule guards against a known failure: a past bug, or a design decision with a §9 record. A change that breaks one
needs a decision record.

- Crawl jobs are `NO_DEDUP`. That's only safe because `crud.crawler.claim_crawl_batch` claims rows with `SKIP LOCKED`.
- `web_extract` is deduplicated **per shard** (`web_extract:{org}:{shard}/{count}`), not `NO_DEDUP`. Unsharded
  parallel runs once produced thousands of spurious empty extracts (`job_worker._compute_dedup_key`).
- The website verdict comes only from crawl results, never from search snippets. It comes from extracts
  (`website_status.compute_verdict`), or from the crawl state when the identity phase ended without one
  (`get_identity_outcome`, and `crud.crawler.sync_terminal_website_status` after each crawl batch). Keep the two in step.
- The paid tier is reachable only from an identity-phase Playwright bot block (`escalate_to_external`).
- `recompute_website_status` is keyset-chunked for 700k rows.
- A job's preempt watch set never contains its own crawl tier (`_preempt_watch_for`). A peer in the set once caused a
  self-preempt loop.

## Key tables

The tables this domain owns, in pipeline order.

| Table | Holds |
|---|---|
| `company_search_results` | One row per company: the latest raw search response (`results_raw`, `full_raw`), provider and query params |
| `company_url_candidates` | Candidate domains with selection state |
| `company_crawl_state` | Per-company crawl phase, tier, status and retries (`next_crawl_at`) |
| `company_web_pages` | Page inventory (crawled and discovered), page type, `needs_extraction` |
| `company_web_extract` | Extracted facts per candidate, `evidence` (JSON), `identity_category` |
| `company_directory_data`, `directory_crawl_domains`, `google_directory_domains` | Directory profiles and managed domain lists |
| `google_stopwords` | Terms ignored when matching search results |

## Website verdict

This domain uses two terms (see the glossary):
- The **identity category** belongs to each candidate site.
- The **website verdict** belongs to each company.

`website_status.compute_verdict` turns a company's crawl extracts (`company_web_extract`) into one website verdict.
Each extract gets a tier from its UID match, its name and address match, and its confidence, plus a small
`purpose_sim` boost. The best tier wins.

Search snippets never set a verdict. They only decide which candidate gets crawled first. A company with no extract
stays unknown (`NULL`) until its identity phase ends. The per-candidate `identity_category` is stored for display and
audit, and the verdict doesn't read it.

Verdicts, from most to least certain.

- `verified`: UID or name and address match
- `confirmed`: extract confidence ≥ `website_confirmed_confidence` (default 0.65, a setting)
- `likely`: confidence ≥ `website_likely_confidence` (default 0.45)
- `none`: searched or crawled to a conclusion, with no website found
- `unreachable`: every candidate blocked or errored. Worth retrying.
- `NULL`: the identity phase is still running

An extract whose UID contradicts Zefix is discarded. `social_only` and `directory_only` are legacy values from the
retired snippet path, and `recompute_website_status` clears them. `purpose_sim` from `enrich_web_purpose_sim` ([§5.5](05c-ml-classification.md)) adds up to +0.15
confidence, so re-running that job can change verdicts. Run `recompute_website_status` afterwards. It also updates
`web_score` and `combined_score`, so lead rankings can shift.

Branch offices (Zweigniederlassung) show the head office's website at read time (`companies/detail.py`). Nothing is
written for them.

## Modules

Where the code lives: all modules are in `app/services/enrichment` unless they have a `crud.` prefix.

| Module | Role |
|---|---|
| `web_enrichment` | Search pipeline: `run_batch_collect`, provider selection (setting), circuit breaker and per-provider backoff, candidate upsert |
| `crawler_common` | Shared crawler safety and parsing: SSRF checks, `read_bounded_body`, URL classification |
| `crawler_sitemap` | robots.txt and sitemap.xml discovery |
| `crawler_http` | httpx/HTTP2 fetcher with a curl_cffi Chrome-TLS fallback |
| `crawler_playwright` | Batch-scoped Chromium with resource blocking and fail-fast |
| `crawler_external` | Paid tier via `scrapingdog_scrape_client`, capped per run and per company |
| `crawler_extract` | Deterministic extraction (trafilatura, schema.org, phonenumbers, spaCy NER for persons) |
| `directory_extract` | Text from directory profile pages |
| `website_status` | Verdict logic (`compute_verdict`, `categorize_identity`) |
| `geocoding_pipeline` | Geocoding and flex-score recalculation in batches. Called from the register `detail` flow ([§5.3](05a-register-data.md)) |
| `crud.crawler` | All crawler SQL, including claims, page inventory and extraction queues |
| `crud.directory_crawl_domain`, `crud.company_search_result` | Managed directory list, raw search rows |
| `crud.google_scoring_filter` | Stopword and directory filters for search scoring |
