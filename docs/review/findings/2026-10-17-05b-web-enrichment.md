# Review: docs/arc42/05b-web-enrichment.md (round 1, 2026-10-17)

| Accuracy | Readability | Structure | Completeness | Consistency | Diagrams | Overall |
|---|---|---|---|---|---|---|
| 2 | 4 | 4 | 3 | 3 | 3 | 2 |

Lint: 4 hits (3 `no-lead`, 1 `undefined-term` that is a false positive, see Tooling notes).

## Findings

### F1 · blocker · accuracy · §"Website verdict", sentence 2 and the "combines" claim
**Problem:** The doc says "Search-snippet scores are used only for companies that were never crawled." The code does the opposite: no snippet score ever produces a verdict. A company that hasn't been crawled gets `NULL` (unknown). The doc also says `website_status` "combines per-candidate identity categories". In fact `compute_verdict` never reads `identity_category`. It assigns tiers from `uid_matches_zefix`, `name_address_verified`, `confidence` and `purpose_sim` (`_extract_tier`). A reviewer who trusts this section could restore a snippet fallback that phase 3 of the identity rework deliberately removed.
**Evidence:** `app/services/enrichment/website_status.py` module docstring lines 1-9 ("until a company has actually been crawled … its verdict stays unknown (NULL)"). `compute_verdict` lines 252-330 ("No search-snippet fallback", line 326-330). `_extract_tier` lines 190-221. `categorize_identity` is called only at `job_handlers/web_crawl.py:1253`, where it writes `identity_category` per extract. `classify_search_results` has no callers anywhere in `app/` or `tests/` (grep). `handle_recompute_website_status` docstring (web_crawl.py:1460-1467) says the same. ARCHITECTURE.md line 2674: "No search-snippet fallback exists anymore."
**Suggestion:** Replace the section body with:
> `website_status.compute_verdict` turns a company's crawl extracts (`company_web_extract`) into one company-level verdict. Each extract gets a tier from its UID match, name+address match and confidence (plus a small `purpose_sim` boost). The best tier wins. Search snippets never set a verdict. They only decide which candidate gets crawled first. A company with no extract stays unknown (`NULL`) until its identity phase ends. The per-candidate `identity_category` is stored for display and audit, and the verdict does not read it. Branch offices (Zweigniederlassung) show the head office's website at read time (`companies/detail.py`). Nothing is written for them.
**Status:** fixed: verified the `website_status.py` docstring and `compute_verdict` ("No search-snippet fallback"), and that `classify_search_results` has no callers. The section is rewritten. The dead function is recorded in R10

### F2 · major · accuracy · §"Website verdict", verdict list
**Problem:** The doc lists the verdicts as "verified, confirmed, likely, social_only, directory_only or none". The current write paths produce `verified`, `confirmed`, `likely`, `none`, `unreachable` or `NULL`. `social_only` and `directory_only` come only from the dead `classify_search_results`, so they can survive only as legacy rows. The doc leaves out `unreachable`, the verdict operators most need, because it is the retryable one.
**Evidence:** `compute_verdict` returns only VERIFIED/CONFIRMED/LIKELY/NONE/UNREACHABLE/None (website_status.py:280-330). `crud.crawler.sync_terminal_website_status` (crawler.py:864-900) writes only `unreachable` and `none`. SOCIAL_ONLY/DIRECTORY_ONLY are returned only at website_status.py:182-184, inside `classify_search_results`, which has no callers.
**Suggestion:** "Verdicts, most to least certain: `verified` (UID or name+address match), `confirmed`, `likely`, `none` (searched or crawled to a conclusion, no website), `unreachable` (every candidate blocked or errored, so worth retrying), `NULL` (identity phase still running). `social_only` and `directory_only` are legacy values from the retired snippet path. `recompute_website_status` clears them."
**Status:** fixed: verdict list is now verified/confirmed/likely/none/unreachable/NULL, with the legacy values explained

### F3 · major · accuracy · §Jobs `web_search_batch`, §Modules `web_enrichment`, diagram "1 · Search"
**Problem:** "Quota-aware" and "provider fallback" are both wrong. There is no search quota, and a run never falls back from one provider to the other. The `google_search_provider` setting picks Serper or ScrapingDog, and the run uses only that one. What does exist is a circuit breaker plus a per-provider backoff window. An operator who reads "fallback" will expect search to keep running when Serper runs out of credits, and it won't. The diagram, with both clients feeding `web_enrichment`, gives the same impression. So does `06-runtime.md` line 109 ("Serper → ScrapingDog").
**Evidence:** `web_enrichment._active_provider` (lines 36-38) reads one setting. Dispatch at lines 308-328 is an if/else on `provider`. Comment at lines 669-670: "No daily Google search quota — enrichment volume is bounded only by the requested `limit` and per-action credits." `_google_search_ready` (lines 79-94) skips the run while `_provider_backoff_until` is in the future. Circuit breaker at lines 908-987.
**Suggestion:** Jobs row: "Search for each company with the provider set in `google_search_provider` (Serper or ScrapingDog), store raw results, upsert URL candidates. A circuit breaker stops the run after a burst of provider failures, and that provider then backs off (details in /admin/errors, source `web_enrichment`)." Modules row: "Search pipeline: `run_batch_collect`, provider selection, circuit breaker and backoff, candidate upsert." In the diagram, label the two client edges "either (setting)". Fix `06-runtime.md` line 109 the same way.
**Status:** fixed: verified `_active_provider` and the "No daily Google search quota" comment (`web_enrichment.py:669`). Jobs row, modules row and diagram edges ("either, per setting") fixed. 06-runtime fixed too

### F4 · major · accuracy · §Jobs `web_crawl_content`, `web_crawl_content_playwright`
**Problem:** The two job types share one row, which says "crawler-http, ml-worker". `web_crawl_content_playwright` runs only on the ml-worker. An operator who sees it queued will look for it on the wrong pod.
**Evidence:** `infra/charts/helvex/templates/crawler-http-deployment.yaml:50` whitelist has `web_crawl_content` but not `_playwright`. The `ml-worker-deployment.yaml:51` whitelist has both. `docs/architecture/data.json` jobs: `web_crawl_content_playwright` → `['ml-worker']`.
**Suggestion:** Split into two rows: `web_crawl_content` | crawler-http, ml-worker | "Phase B over HTTP: crawl the whole site breadth-first once identity is confirmed". `web_crawl_content_playwright` | ml-worker | "Phase B in a real browser for JS or bot-blocked sites".
**Status:** fixed: split into two rows (verified the whitelists)

### F5 · major · completeness · §Jobs (operator)
**Problem:** The doc says crawl jobs also run on the ml-worker, but never says they run there only as idle-fill. They yield to any queued ML job by pausing with `pause_reason='preempt'`, and the recovery sweep resumes them later. An on-call operator who sees crawl jobs flipping between paused and running on that pod has nothing to explain it. No arc42 chapter mentions idle-fill. The doc also leaves out that the in-job `crawl_concurrency` multiplies with `JOB_WORKER_CONCURRENCY`, and that the ml-worker stays at 1 because each Playwright job starts `crawl_concurrency` Chromium processes.
**Evidence:** `job_handlers/web_crawl.py` lines 27-60 (`_ML_ONLY_JOB_TYPES`, "every crawl job yields to these … idle-fill on that pod", `_preempt_watch_for`). Comments in `crawler-http-deployment.yaml` lines 52-53 and `ml-worker-deployment.yaml` lines 53-54. grep for "idle-fill|preempt" in docs/arc42 finds only the generic state diagram and the glossary.
**Suggestion:** Add a short "Where crawls run" paragraph under §Jobs: "crawler-http is the main crawl pod. The ml-worker runs crawl jobs only as idle-fill. Each crawl job pauses (`preempt`) as soon as an ML job is queued, and the recovery sweep resumes it later. Browser crawls also yield to each other's tier only, not to their own (see `_preempt_watch_for`). Real parallelism is `JOB_WORKER_CONCURRENCY` × the job's `crawl_concurrency` param, so raise them together. The ml-worker stays at concurrency 1 because each Playwright job starts `crawl_concurrency` Chromium processes."
**Status:** fixed: new subsection "Where crawls run" (idle-fill, preempt, concurrency product, ml-worker at 1)

### F6 · major · completeness · whole doc (new developer, operator)
**Problem:** The doc lists jobs but never says how the pipeline moves. Nothing tells the reader which job starts which, what a human has to trigger, or where to read further. Specifically:
- `web_enrichment._sync_url_candidates` creates the candidates and crawl state inline.
- `web_crawl_http` auto-enqueues `web_crawl_playwright` or `web_crawl_content_playwright` on `js_required`.
- `web_extract` kicks off phase B.
- `web_crawl_external` runs only after a manual trigger (`POST …/crawler/crawl-external`). It needs a ScrapingDog key and is capped at 100 companies by default, 500 at most.

The doc has no links at all. It doesn't point to `06-runtime.md` (which has the flow), the ARCHITECTURE.md "Website verdict" section, ADR 7 in `09-decisions.md`, or `docs/code-review/web-identity-rework.md`. The external row is also confusing: "Only reached from a Playwright bot-block and never auto-enqueued" mixes up row escalation with job enqueueing.
**Evidence:** `web_crawl.py` lines 744-798 (auto-enqueues), 1420 (phase B kick), 1074-1105 (`_EXTERNAL_MAX_PER_RUN = 500`, default `limit` 100, no-op without a key). `web_crawl.py:608` is the only caller of `escalate_to_external`, inside a Playwright, bot-blocked, identity-phase branch. The only enqueue of `web_crawl_external` is `app/api/routes/jobs.py:2102`. `handle_web_url_populate` docstring mentions `_sync_url_candidates`.
**Suggestion:** Add one sentence under the lead: "For the order in which these jobs run, see [6. Runtime](06-runtime.md) (pipeline flow). For the verdict rules, see ARCHITECTURE.md 'Website verdict'. For the reasoning, see ADR 7 and [web-identity-rework](../code-review/web-identity-rework.md)." Reword the external row: "Paid ScrapingDog tier, identity phase only. Claims only companies that Playwright escalated after a bot block. Never auto-enqueued: trigger it from the crawler admin (`POST …/crawler/crawl-external`). Up to 100 companies per run by default, never more than 500, and 2 pages per company. Does nothing without a ScrapingDog key."
**Status:** fixed: link paragraph under the lead, external row reworded (details moved to a list under the table)

### F7 · major · completeness · whole doc (reviewer)
**Problem:** The chapter states none of the invariants that past bugs taught. A reviewer can't tell what must not change:
1. Crawl jobs are NO_DEDUP, and that is only safe because `claim_crawl_batch` uses `SKIP LOCKED`.
2. `web_extract` is deduplicated per shard (`web_extract:{org}:{shard}/{count}`), not NO_DEDUP. Running it unsharded in parallel caused 14,277 spurious empties on 2026-08-20.
3. After a real crawl, the verdict never falls back to the snippet score.
4. The paid tier is reachable only from a Playwright bot block in the identity phase.
5. `recompute_website_status` is keyset-chunked for 700k rows.
**Evidence:** `job_worker._compute_dedup_key` lines 156-204. `web_crawl.py:596-608`. website_status.py:305-310. web_crawl.py:1460-1467.
**Suggestion:** Add a "## Invariants" section with these five bullets, one line each, each naming the function that enforces it.
**Status:** fixed: new "Invariants" section with five rules. Each names its enforcing function, and all are verified to exist (`claim_crawl_batch`, `_compute_dedup_key` shard key, `compute_verdict`, `escalate_to_external`, keyset recompute)

### F8 · major · consistency · diagram node `ws`, §"Website verdict", glossary
**Problem:** The glossary defines **identity verdict** as the per-candidate category (MATCH_UID … UNKNOWN). This doc labels `website_status` "identity verdict" in its diagram, then uses "verdict" for the company-level status (verified … none). `06-runtime.md` line 124 does the same. So the same term means two different levels, and F1 shows how easily they get mixed up.
**Evidence:** `docs/arc42/12-glossary.md:16`. Doc line 31 (`ws["website_status<br/>identity verdict"]`) and lines 92-95. ADR 7 in `09-decisions.md` uses "categorical verdict per candidate".
**Suggestion:** Use two terms. **Identity category** is per candidate (`company_web_extract.identity_category`). **Website verdict** is per company (`companies.website_status`). Rename the diagram node to "website_status<br/>website verdict (per company)". Add "website verdict" to the glossary and change the glossary's "identity verdict" entry to "identity category". Apply the same rename to `06-runtime.md` line 124.
**Status:** fixed: glossary now has "identity category" (per candidate) and "website verdict" (per company). Doc, diagram, 06-runtime and 05d use them

### F9 · minor · accuracy · §Jobs `web_select_url`
**Problem:** "Choose the candidate to crawl, respecting manual selections" makes it sound like the job selects automatically. It is the manual action: it switches to the candidate a user picked and resets the crawl state. The automatic selection happens inline during search (`_sync_url_candidates`).
**Evidence:** `handle_web_select_url` docstring (web_crawl.py:1557) and `crawler_crud.switch_selected_candidate`, which requires `company_id` and `url_candidate_id` params.
**Suggestion:** "Switch a company's selected URL candidate to the one a user picked, and reset its crawl state."
**Status:** fixed: `web_select_url` is described as the manual switch

### F10 · minor · accuracy · §Jobs `web_search_batch`
**Problem:** "One global instance" is wrong. The dedup key is the default `web_search_batch:{org_id}`, so each org can have one active instance.
**Evidence:** `job_worker._compute_dedup_key`: `web_search_batch` is not in NO_DEDUP and has no special case, so it gets the default `"{type}:{org_id}"` key (docstring line 159).
**Suggestion:** "One active instance per org (default dedup key). It doesn't claim rows, so parallel runs would overlap."
**Status:** fixed: one active instance per org

### F11 · minor · accuracy · §Jobs `directory_crawl`, `discover_directory_domains`
**Problem:** The row says "crawler-http, api-worker", which reads as "both jobs on both pods". In fact `directory_crawl` runs only on crawler-http and `discover_directory_domains` only on api-worker. The row also leaves out two useful facts: `directory_crawl` stores text in the DB with no S3, and its output feeds `claude_classify`.
**Evidence:** Helm whitelists (crawler-http-deployment.yaml:50, api-worker-deployment.yaml:43) and data.json. `handle_directory_crawl` docstring (web_crawl.py:1802-1808).
**Suggestion:** Split into two rows: `directory_crawl` | crawler-http | "Fetch directory profile pages (moneyhouse, local.ch …) for candidates on known directory domains. Text goes to `company_directory_data` (no S3) and feeds `claude_classify`". `discover_directory_domains` | api-worker | "Flag high-frequency candidate domains as `pending_review` directory domains".
**Status:** fixed: split into two rows, with the S3/DB and `claude_classify` facts

### F12 · minor · accuracy · lead and §Key tables
**Problem:** Two numbers are off. "About 7k lines in `services/enrichment`" is really 5.7k. "`evidence` JSONB" is really `JSON`.
**Evidence:** `wc -l app/services/enrichment/*.py` gives 5,739. `alembic/versions/0120_web_extract_evidence_ledger.py:26` uses `sa.Column("evidence", sa.JSON())`, and the model uses `Mapped[list[dict] | None] = mapped_column(JSON)`. The other two counts hold: `web_crawl.py` has 2,082 lines and `crud/crawler.py` has 1,660.
**Suggestion:** "about 6k lines in `services/enrichment`". "`evidence` (JSON)". Or drop the line counts, which go stale quickly. The point (largest domain) survives without them.
**Status:** fixed: line counts dropped (they go stale), `evidence` (JSON)

### F13 · minor · diagrams · diagram 1
**Problem:** The diagram's question is "which modules and tables does a company pass through?" It only partly answers it:
- `geocoding_pipeline` has no edges. It belongs to ingestion's `detail` flow, so on this page it is noise.
- `directory_extract` has no input. It reads candidates on directory domains.
- `website_status` has no output. It writes `companies.website_status` and `website_url`.
- No job names appear, while the text is organised by job. A reader can't map table rows to boxes.
- The SVG is 1509 × 1671 px. At normal page width the 16 px labels shrink to about 8-9 px.
**Evidence:** Mermaid source lines 35, 45-55. `docs/arc42/img/05b-web-enrichment-1.svg` viewBox `0 -1 1508.9 1670.6`. `geocoding_pipeline` is imported from `ingestion/collection.py:195` and `ingestion/zefix_import.py:804`.
**Suggestion:** Drop the `geo` node and mention geocoding in one sentence, linking to §5.3. Add `t_uc --> de` and `ws --> companies[("companies.website_status / website_url")]`. Label the stage edges with job names (`web_search_batch`, `web_crawl_*`, `web_extract`, `directory_crawl`). Switch to `flowchart LR` or merge the table nodes to cut the height.
**Status:** fixed: diagram redrawn LR with job names on the stage subgraphs. `geo` node dropped (geocoding now in §5.3 with `clients.geocoding_client`), directory input and the website_status → companies output added, tables merged to cut the height

### F14 · minor · completeness · §"Website verdict"
**Problem:** The verdict depends on a job from another domain. `enrich_web_purpose_sim` (ml-worker, §5.5) writes `purpose_sim`, which raises extract confidence by up to +0.15 and can lift `likely` to `confirmed`. Nothing here says so, so a developer changing that job won't know it shifts website verdicts.
**Evidence:** `_extract_tier` docstring and lines 214-216 (website_status.py). `enrich_web_purpose_sim` is on the ml-worker whitelist and registered in `noga.handle_enrich_web_purpose_sim`.
**Suggestion:** Add to the verdict section: "`purpose_sim` from `enrich_web_purpose_sim` (§5.5) adds up to +0.15 confidence, so re-running it can change verdicts. Run `recompute_website_status` afterwards."
**Status:** fixed: `purpose_sim` effect and the recompute advice added

### F15 · nit · structure · §Jobs, §Key tables, §Modules
**Problem:** All three sections open straight into a table (lint `no-lead`). A one-line lead would tell the reader which reader the table serves.
**Evidence:** doc_lint lines 61, 80, 99.
**Suggestion:** §Jobs: "Which job does what, and which pod runs it (from the Helm whitelists)." §Key tables: "Tables this domain owns, in pipeline order." §Modules: "Where the code lives, all in `app/services/enrichment` unless prefixed `crud.`."
**Status:** fixed: one-line leads for Jobs, Key tables and Modules. Lint 4 → 0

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

- `undefined-term UNKNOWN` (line 94) is a false positive. UNKNOWN is defined in the glossary as part of the slash-separated list in the "identity verdict" row (`12-glossary.md:16`). The lint seems to match only whole glossary terms.

## Checked and correct

- Job types listed match `JOB_HANDLERS` (`job_handlers/__init__.py:100-173`). Every web, directory, geocode and google job type is listed. The one omission, `enrich_web_purpose_sim`, is owned by §5.5 (see F14).
- These pod assignments match the Helm whitelists and `data.json`: `web_search_batch`, `web_url_populate`, `web_select_url`, `web_crawl_http`, `web_crawl_playwright`, `web_crawl_external`, `web_extract`, `web_crawl_content`, `web_crawl_single`, `reopen_identity`, `recompute_website_status`, `re_geocode`, `recalculate_google_scores`.
- `web_crawl_http` auto-enqueues `web_extract` (web_crawl.py:783-798).
- `web_crawl_http` uses a `SKIP LOCKED` claim (job_worker.py:174-176), escalates on bot or JS blocks, and stores HTML in S3 (`s3_key_html`, crawler_common.py:472-493).
- `web_crawl_external` is reached only from a Playwright bot block (web_crawl.py:596-608) and never auto-enqueued (its only enqueue is the API route at jobs.py:2102). It is capped per run (500) and per company (`max_pages=2`, crawler_external.py:79).
- `web_extract` validates the UID checksum and uses phonenumbers, trafilatura, schema.org and spaCy NER (crawler_extract.py:3, 34, 227-243, 338-362, 433-436).
- `web_url_populate` is a backfill for companies searched before `_sync_url_candidates` existed.
- `reopen_identity` re-opens companies that were retired after extractor fixes.
- `web_crawl_single` is the interactive single-company crawl.
- `crawler_common`: SSRF guard (`ssrf_request_guard`) and `read_bounded_body` exist. URL classification is present.
- `crawler_http`: httpx with `http2=True`, and the curl_cffi Chrome-TLS fallback (`_fetch_curl_impersonate`).
- `crawler_playwright`: resource blocking (`_guard_and_filter_resources`) and a batch-shared browser.
- `crawler_sitemap` exists (robots and sitemap).
- `geocoding_pipeline` recomputes flex_score.
- The 6 tables in §Key tables exist with these names, plus `google_directory_domains` and `google_stopwords`.
- Columns exist: `tier`, `crawl_phase`, `crawl_status`, `next_crawl_at`, `page_type`, `needs_extraction`, `evidence`, `identity_category`, per-candidate `url_candidate_id`.
- Modules exist: `crud.crawler` (1,660 lines), `crud.directory_crawl_domain`, `crud.company_search_result`, `crud.google_scoring_filter`, and the `clients.google_search_client`, `scrapingdog_search_client`, `scrapingdog_scrape_client` and `geocoding_client` named in the diagram.
- `job_handlers/web_crawl.py` is about 2k lines (2,082).
- The per-candidate identity categories MATCH_UID / MATCH_STRONG / MATCH_WEAK / MISMATCH / UNKNOWN exist (website_status.py:57-61).
- Branch offices inherit the head office website at read time only (`companies/detail.py` `inherited_website_url`, nothing persisted).
- The chapter number 5.4 matches `docs/arc42/README.md:17`.
- §4 accepted debt was not re-reported. That includes the `run_batch_collect` hotspot and the `ingestion.collection` facade.
