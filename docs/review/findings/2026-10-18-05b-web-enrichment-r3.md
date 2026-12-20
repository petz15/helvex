# Review: docs/arc42/05b-web-enrichment.md (round 3, 2026-10-18)

| Accuracy | Readability | Structure | Completeness | Consistency | Diagrams | Overall |
|---|---|---|---|---|---|---|
| 3 | 4 | 5 | 4 | 4 | 4 | 3 |

Lint: 0 hits.

## Round-2 fixes: verification

10 of 11 confirmed, 1 found wanting (F2). Both deferrals are reasonable.

| R2 | Verdict | Note |
|---|---|---|
| F1 | confirmed | `_preempt_watch_for` (web_crawl.py:47-73) and the sets (29-44) match both bullets. `web_crawl_external` also yields, because it goes through `_run_crawl_batch` (preempt check at line 526). R16 exists (11-risks.md:24). Deferring the code question to R16 is fine |
| F2 | **wanting** | 40 / 2 defaults (web_crawl.py:865, 984), `CRAWL_PAGE_WORKERS` default 12 (crawler_common.py:41) and the stale 32 (values.yaml:83) all hold. But the last sentence, "each Playwright job starts `crawl_concurrency` Chromium processes", is wrong. It came from the round-2 suggestion and the stale Helm comment. See new F1 |
| F3 | confirmed | ARCHITECTURE.md "Website verdict" now has the `get_identity_outcome` branch, `sync_terminal_website_status`, dead `classify_search_results` (R10) and `unreachable` in the ladder. Leaving the code comment at website_status.py:331-334 to R10 is fine: deleting the function removes the comment's subject |
| F4 | confirmed | SVG is 702 × 1601 px. At page width it renders at about 1:1, so labels are 16 px. The diagram is now very tall, and the `direction LR` lines did nothing (new F6) |
| F5 | confirmed | `company_id` is the PK (company_search_result.py:30). Small nit on "raw" (F8) |
| F6 | confirmed | Inner JOIN and `web_score`/`combined_score` writes (web_crawl.py:1488-1525). One effect is missing (F3) |
| F7 | confirmed | Invariant 3 names both writers. The glossary wasn't updated to match (F5) |
| F8 | confirmed | `load_thresholds` (website_status.py:111-113), UID-mismatch discard (`_extract_tier`, line 213). But see F2: the phase-B gate does not use these settings |
| F9 | confirmed | Jobs lead defines phase A/B |
| F10 | confirmed | Links and labels as suggested |
| F11 | confirmed | Intro reworded |

## Findings

### F1 · major · accuracy · §"Where crawls run", last sentence
**Problem:** "The ml-worker stays at concurrency 1, because each Playwright job starts `crawl_concurrency` Chromium processes" is wrong. A Playwright batch launches **one** Chromium (`BrowserSession`) and opens `crawl_concurrency` browser contexts in it, one per company. The per-company browser launch is the old behaviour that `BrowserSession` replaced. The doc contradicts itself here: its Modules table says "Batch-scoped Chromium". An operator who sizes ml-worker memory as N × ~150 MB processes, or who decides not to raise `crawl_concurrency` for that reason, is working from the wrong model. The sentence also gives only one default, while `web_crawl_playwright` defaults to 4, not 2.
**Evidence:** `crawler_playwright.py:343-358` (`BrowserSession` docstring: "One Chromium, reused across every company in a crawl batch … The crawler used to launch one browser PER COMPANY"). `browser_session()` lines 421-450 launches once per batch. Both Playwright handlers pass `session_factory=_pw.browser_session` (web_crawl.py:949, 986). Defaults: `web_crawl_playwright` 4 (web_crawl.py:948), `web_crawl_content_playwright` 2 (984). The source of the error is the stale comment at `ml-worker-deployment.yaml:53-55` ("forks `crawl_concurrency` (default 2) Chromium processes per job").
**Suggestion:** "The ml-worker stays at concurrency 1. Each Playwright batch runs one shared Chromium with `crawl_concurrency` browser contexts (default 4 for `web_crawl_playwright`, 2 for `web_crawl_content_playwright`), and the ML models next to it need a lot of memory." Also fix the Helm template comment (it isn't generated).
**Status:** open

### F2 · major · accuracy · §Jobs `web_crawl_content`, `web_extract`; §"Website verdict"
**Problem:** The doc says phase B starts "once identity is confirmed". It then defines `confirmed` as a verdict tier whose threshold is the setting `website_confirmed_confidence`. A reader will conclude that a company enters phase B when its verdict is `confirmed` or `verified`, and that changing the setting changes who gets content-crawled. Neither is true. `web_extract` uses its own hard-coded gate on the single best extract: `uid_matches_zefix is True`, or no UID and `confidence >= 0.65`. It ignores the setting, the `purpose_sim` boost and `name_address_verified`. Two consequences follow:
1. A company that is `verified` by name and address, with no UID and confidence under 0.65, never reaches phase B. It is also sent down the fallback chain to the next candidate, although its verdict is `verified`.
2. Lowering `website_confirmed_confidence` changes verdicts and `web_score`, but not the phase-B queue.

**Evidence:** `handle_web_extract`, web_crawl.py:1294 (`get_best_web_extract`), 1332-1334 (`confirmed = best.uid_matches_zefix is True or (best.uid_matches_zefix is None and (best.confidence or 0) >= 0.65)`), 1362-1364 (advance), 1368-1375 (fallback when `not confirmed`). Compare `_extract_tier` (website_status.py:205-221): `name_address_verified` → VERIFIED, and the threshold comes from `thr.confirmed_conf`.
**Suggestion:** Add to §"Website verdict", after the verdict list: "Phase B uses its own gate, not the verdict. `web_extract` advances a company when its best extract has a matching UID, or no UID and confidence ≥ 0.65 (hard-coded). Otherwise it tries the next candidate. Changing `website_confirmed_confidence` doesn't change who gets content-crawled, and a `verified` company without a UID can still fall back." Change the `web_crawl_content` row to "once phase A's gate passes (see Website verdict)". Raise the mismatch with the owner (Code notes). It may need an R entry in §11.
**Status:** open

### F3 · minor · completeness · §Jobs `recompute_website_status`, `recalculate_google_scores`; §"Website verdict" last paragraph
**Problem:** There are two gaps around the bulk verdict writers.
1. `recalculate_google_scores` is described only as "Re-scores search results". It also rewrites `website_status`, `website_url`, `website_count` and `web_score` for every searched company, through `compute_verdict`. That makes it a second bulk verdict writer, and an operator running it after a stopword change won't expect verdicts to move.
2. "It also updates `web_score` and `combined_score`" understates what `recompute_website_status` does. For companies whose verdict is still NULL (identity phase running) or `unreachable`, `Verdict.web_score` is `None`, and the job writes that, so those companies **lose** their `web_score`. `web_extract` guards against this (`if verdict.web_score is not None`). The recompute job doesn't.

**Evidence:** `rescore_from_stored_results` / the batch loop in web_enrichment.py:510-519 call `_search_verdict_fields` (lines 177-197 → `compute_verdict`) and assign `company.web_score`, `company.website_status` and the other fields. The handler is `zefix_jobs.handle_recalculate_google_scores` → `collection.recalculate_google_scores`. Recompute: web_crawl.py:1520-1524 (no `None` guard). web_extract: 1304 (guard). `compute_verdict` returns `web_score=None` for unknown and unreachable (website_status.py:322, 330).
**Suggestion:** `recalculate_google_scores` row: "Re-scores stored search results against company profiles, then recomputes the website verdict and `web_score` (same as `recompute_website_status`). No API cost." Verdict section: "… It also rewrites `web_score` and `combined_score`. Companies without a verdict yet, or `unreachable`, get `web_score = NULL`, so lead rankings can shift."
**Status:** open

### F4 · minor · completeness · §Jobs `web_crawl_content`, `web_crawl_content_playwright`
**Problem:** The `web_crawl_http` row says it escalates to `web_crawl_playwright`. Nothing says who starts `web_crawl_content_playwright`: `web_crawl_content` does, on JS or bot blocks in phase B. "Crawls the whole site" also overstates the scope. By default the job crawls up to 60 pages per site, depth 3. 06-runtime.md:139 states the escalation, so this chapter is the one missing it.
**Evidence:** web_crawl.py:744-756 (`"web_crawl_content_playwright" if phase == "content"`). `handle_web_crawl_content` lines 906, 916 (`max_pages` 60, `max_depth` 3).
**Suggestion:** "Phase B over HTTP: crawls the site breadth-first (default 60 pages, depth 3). Escalates JS or bot blocks to `web_crawl_content_playwright`."
**Status:** open

### F5 · minor · consistency · glossary rows 17 and 23 vs §Invariants and §"Where crawls run"
**Problem:** Round 2 widened two statements in this chapter, but the glossary kept the old ones.
- Row 17 ("website verdict"): "Computed from crawl extracts only". Invariant 3 now says, correctly, that `none`/`unreachable` also come from the crawl state.
- Row 23 ("preempt"): "yields its pod to a queued ML job". The chapter says non-browser crawls also yield to queued browser crawls. 06-runtime.md:99 says the same as the glossary.

**Evidence:** 12-glossary.md:17, 23. 06-runtime.md:99. This doc lines 86-88 and 108-110.
**Suggestion:** Row 17: "Computed from crawl results only: extracts, or the crawl state when the identity phase ended without one." Row 23: "A crawl job on the ml-worker yields to a queued ML job (non-browser crawls also yield to queued browser crawls) and is re-queued at once (`pause_reason='preempt'`). See §5.4." Apply the same parenthesis at 06-runtime.md:99.
**Status:** open

### F6 · minor · diagrams · diagram 1
**Problem:** The width fix worked (702 px, labels at native 16 px). The diagram is now 1601 px tall for 12 nodes, which takes about two laptop screens to scroll through. The three `direction LR` lines in the source have no effect. Mermaid ignores a subgraph's direction when the subgraph's nodes link to nodes outside it, so `prov`/`gsf` sit above `wen` and `cx → t_wx → ws` runs vertically. The wordy `prov` and `tiers` labels wrap into 150 px boxes. A future editor will think `direction LR` does something.
**Evidence:** `img/05b-web-enrichment-1.svg` viewBox `0 -1 702.1 1601.4`. Node translates: `prov` and `gsf` at y=108, `wen` at y=272; `cx` 1058, `t_wx` 1237, `ws` 1368. `prov` and `tiers` rects are 260 × 150.
**Suggestion:** Drop the `direction LR` lines. Shorten `prov` to "search client<br/>(Serper or ScrapingDog)". Shorten `tiers` to "crawler_http → crawler_playwright<br/>→ crawler_external (paid)", and leave the shared modules to the Modules table. Aim for under about 1100 px tall. If you need horizontal stages, use real nodes with no cross-subgraph edges, or a `flowchart LR` with only three stage nodes plus the stores.
**Status:** open

### F7 · nit · readability · §"Where crawls run", paragraph 3
**Problem:** "(default 12 in code; the `values.yaml` comment saying 32 is stale)" makes an architecture doc track a stale config comment. It will rot either way. The comment is not generated, so fix it at the source.
**Suggestion:** Fix `values.yaml:83` to "default 12" (and the ml-worker template comment, see F1). Then shorten the doc to "`CRAWL_PAGE_WORKERS` (default 12)".
**Status:** open

### F8 · nit · accuracy · §Key tables `company_search_results`
**Problem:** "The latest raw search response (`results_raw`, …)". `results_raw` holds the **scored** hits. `recalculate_google_scores` overwrites it with the rescored list. Only `full_raw` is the untouched provider response.
**Evidence:** web_enrichment.py:520 (`search_result.results_raw = rescored`). Model comments at company_search_result.py:35-39.
**Suggestion:** "One row per company: the latest search, as scored hits (`results_raw`) and the full provider response (`full_raw`), plus provider and query params."
**Status:** open

### F9 · nit · completeness · §"Where crawls run", "Preemption is off on every other pod"
**Problem:** The doc doesn't say how the code decides what counts as "the ml-worker". `_self_preempt_if_ml_queued` turns preemption on whenever the pod's `JOB_TYPE_WHITELIST` contains any ML **or browser** type. If someone adds `web_crawl_playwright` to the crawler-http whitelist, preemption silently turns on there. This is the allow-list drift pattern.
**Evidence:** web_crawl.py:165-179 (`whitelist.intersection(_ML_JOB_TYPES)`, which includes `_PLAYWRIGHT_JOB_TYPES`).
**Suggestion:** "Preemption is on only where the pod's whitelist includes an ML or browser crawl type (today only the ml-worker)."
**Status:** open

## Code notes (not doc findings, for the owner)

- Phase-B gate (web_crawl.py:1332-1334) hard-codes 0.65 and ignores `name_address_verified`, `purpose_sim` and the `website_confirmed_confidence` setting. A `verified` (name+address, no UID, low confidence) company is sent to fallback crawls. It probably should reuse `_extract_tier(...) in (VERIFIED, CONFIRMED)`.
- `handle_recompute_website_status` and `rescore_from_stored_results` write `web_score = None` for unknown and unreachable verdicts. `handle_web_extract` skips `None`. Pick one behaviour.
- Stale comments: `ml-worker-deployment.yaml:53-55` ("forks … Chromium processes", "default 2") and `values.yaml:83` ("default 32").
- ARCHITECTURE.md "Website verdict", end of the ladder bullet: "All six named statuses now imply an actual crawl happened". The ladder lists five current values, and `none` from `no_candidates` doesn't imply a crawl.

## Tooling notes

- None. Lint is clean. A diagram check that warns when the SVG height is over about 1200 px, or when `direction` is set inside a subgraph that has external edges, would have caught F6.

## Checked and correct (round 3, new or changed claims)

- `_ML_ONLY_JOB_TYPES`, `_PLAYWRIGHT_JOB_TYPES`, `_ML_JOB_TYPES` and `_preempt_watch_for` (web_crawl.py:29-73) match both bullets and invariant 6. All six crawl handlers and `web_extract` run the preempt check (via `_run_crawl_batch` line 526 and `handle_web_extract` line 1166).
- `enrich_web_purpose_sim` and `strip_purpose_semantic` are on the ml-worker whitelist (ml-worker-deployment.yaml:52) and not in `_ML_ONLY_JOB_TYPES`. R16 records this.
- `CRAWL_PAGE_WORKERS` default 12, a module-level pool for parse plus S3 work (crawler_common.py:30-44). No Helm env sets it.
- `crawl_concurrency` defaults: http 40, content 20, playwright 4, content_playwright 2, external 5.
- Pod whitelists re-checked for `web_crawl_content_playwright` (ml-worker), `directory_crawl` (crawler-http), `discover_directory_domains`, `recompute_website_status`, `re_geocode`, `recalculate_google_scores` (api-worker).
- `directory_crawl` writes no S3 and feeds `claude_classify` (claude_classify.py:201). `discover_directory_domains` inserts `pending_review` rows.
- `compute_verdict` (website_status.py:252-335): tiers, best tier wins, `identity_category` not read, rows-but-no-tier → `none`, no rows → `get_identity_outcome` (crawler.py:1023-1046) → `none` / `unreachable` / NULL.
- `web_extract` advances to phase B and falls back to the next candidate (web_crawl.py:1360-1375). It auto-enqueues `web_crawl_content` (1422).
- `categorize_identity` exists (website_status.py:64).
- ARCHITECTURE.md "Website verdict" matches this chapter (except the stale "six" noted above).
- §4 accepted debt not re-reported. Round 1 and round 2 "Checked and correct" items were not re-checked.
