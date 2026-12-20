# Review: docs/arc42/05b-web-enrichment.md (round 2, 2026-10-17)

| Accuracy | Readability | Structure | Completeness | Consistency | Diagrams | Overall |
|---|---|---|---|---|---|---|
| 3 | 4 | 5 | 4 | 3 | 3 | 3 |

Lint: 0 hits.

## Round-1 fixes: verification

13 of 15 confirmed, 2 found wanting (F5, F13).

| R1 | Verdict | Note |
|---|---|---|
| F1 | confirmed | `compute_verdict` (website_status.py:252-335) is crawl-only. The rewritten section matches it |
| F2 | confirmed | Verdict list matches `compute_verdict` and `sync_terminal_website_status` (crawler.py:862-905). But the linked ARCHITECTURE.md still has the old ladder (new F3) |
| F3 | confirmed | `_active_provider` reads one setting (web_enrichment.py:36-38). Diagram edges say "either, per setting" |
| F4 | confirmed | Two rows. Whitelists checked (crawler-http-deployment.yaml:51, ml-worker-deployment.yaml:52) |
| F5 | **wanting** | The new "Where crawls run" text has three errors: the preempt watch sets, "an ML job", and "raise them together". See new F1 and F2 |
| F6 | confirmed | Links and the external-row details hold (`handle_web_crawl_external`, web_crawl.py:1082-1131: default 100, cap 500, 2 pages, no-op without a key). The link goes to `web-pipeline-holistic-rework` rather than `web-identity-rework`, which is acceptable (see F10) |
| F7 | confirmed | All five invariants name functions that exist and enforce what is claimed (`_compute_dedup_key` NO_DEDUP set and shard key, job_worker.py:174-201; `claim_crawl_batch` SKIP LOCKED, crawler.py:400-477; `escalate_to_external` only caller web_crawl.py:608). Invariant 3 is slightly too narrow (F7). The section intro overstates the evidence (F11) |
| F8 | confirmed | Glossary rows 16-17 ("identity category", "website verdict"). Doc and 06-runtime use them |
| F9 | confirmed | `web_select_url` described as the manual switch |
| F10 | confirmed | One active instance per org |
| F11 | confirmed | Split rows match the whitelists |
| F12 | confirmed | Line counts dropped. `evidence` (JSON) |
| F13 | **wanting** | Redrawn LR with job names, `geo` dropped, inputs and outputs added. But the SVG is now 2614 × 713 px. At page width the labels are smaller than before (new F4) |
| F14 | confirmed | `_extract_tier` lines 214-216: linear boost up to +0.15 for `purpose_sim > 0.30` |
| F15 | confirmed | Leads present. Lint 0 |

## Findings

### F1 · major · accuracy · §"Where crawls run", paragraph 1
**Problem:** "Each crawl job there pauses as soon as an ML job is queued … Browser crawls yield only to the other tier, never to their own" is wrong on two counts.
1. Browser crawls never yield to the HTTP tier. They yield only to ML jobs. HTTP-tier crawls and `web_extract` on the ml-worker yield to ML jobs **and** to queued browser crawls. "The other tier" reads the wrong way round. "Tier" also already means crawl tier (http/playwright/external) and verdict tier in this doc.
2. "An ML job" is too broad. Only the types in `_ML_ONLY_JOB_TYPES` trigger preemption. Two job types on the ml-worker whitelist are not in it, `enrich_web_purpose_sim` and `strip_purpose_semantic`, so a crawl job never yields to them. An operator who sees `enrich_web_purpose_sim` sitting queued behind a long Playwright crawl will expect a preempt that never comes.

**Evidence:** `job_handlers/web_crawl.py:29-66`. `_preempt_watch_for` returns `_ML_ONLY_JOB_TYPES` for the Playwright types and `_ML_JOB_TYPES - {job_type}` (ML plus browser types) for everything else. `_self_preempt_if_ml_queued` (lines 165-179) runs only when the pod's `JOB_TYPE_WHITELIST` includes an ML type. Checked the ml-worker whitelist (ml-worker-deployment.yaml:52) against `_ML_ONLY_JOB_TYPES` and the crawl types: the remainder is `strip_purpose_semantic`, `enrich_web_purpose_sim`. Both are registered in `JOB_HANDLERS` (`__init__.py:121,124`). "Re-queued at once" is correct (`JobPausedError(..., requeue=True)`, job_worker.py:137-149).
**Suggestion:** Replace the paragraph with:
> crawler-http is the main crawl pod. On the ml-worker, crawl jobs and `web_extract` run as **idle-fill**. They check the queue between batches and pause (`pause_reason='preempt'`, re-queued at once) when a job they yield to is waiting:
> - browser crawls (`web_crawl_playwright`, `web_crawl_content_playwright`) yield only to the ML types in `_ML_ONLY_JOB_TYPES`, never to each other. A peer in the watch set once caused a self-preempt loop;
> - every other crawl type and `web_extract` yields to those ML types and to queued browser crawls.
>
> `enrich_web_purpose_sim` and `strip_purpose_semantic` are not in `_ML_ONLY_JOB_TYPES`, so crawls don't yield to them. Preemption is off on every other pod.

Also add a sixth invariant: "A job's preempt watch set never contains its own tier (`_preempt_watch_for`)." This is a documented past bug (docstring, web_crawl.py:48-62). Separately, the job owner should decide whether leaving the two types out of `_ML_ONLY_JOB_TYPES` is intended. This is the allow-list drift pattern (see Code notes).
**Status:** fixed (doc) + deferred (code): verified `_preempt_watch_for` (browser types → `_ML_ONLY_JOB_TYPES` only, others → ML + browser types). Paragraph rewritten, sixth invariant added. The two missing types are recorded as §11 R16

### F2 · major · accuracy · §"Where crawls run", paragraph 2
**Problem:** "Real parallelism is `JOB_WORKER_CONCURRENCY` × the job's `crawl_concurrency` parameter, so raise them together" contradicts the Helm chart, which is the operator's source. values.yaml says the worker `concurrency` is *not* the throughput lever. You raise it only to stop head-of-line blocking, and you re-check the memory limit when either number changes. The doc also leaves out the third limit: `CRAWL_PAGE_WORKERS` (default 32) is a per-pod page-processing pool that all crawl jobs on the pod share. An operator who follows "raise them together" on crawler-http doubles in-flight crawls against the same memory limit.
**Evidence:** `infra/charts/helvex/values.yaml:69-85` ("raising a worker's `concurrency` is not the lever for crawl throughput — the in-job `crawl_concurrency` param is … re-check the pod's memory limit"), lines 116-122 (crawler-http at 2 for head-of-line blocking). `infra/environments/prod.yaml:52,64,84` (2 / 1 / 2). The in-job defaults differ by type: 40 (`web_crawl_http`), 20 (`web_crawl_content`), 4 / 2 (Playwright types), 5 (external) (web_crawl.py:865, 915, 948, 984, 1126).
**Suggestion:**
> In-flight work per pod is `JOB_WORKER_CONCURRENCY` × the job's `crawl_concurrency` parameter (default 40 for `web_crawl_http`, 2 for `web_crawl_content_playwright`). The in-job parameter is the throughput lever. Raise the pod's concurrency only to stop a long crawl from blocking short jobs. Re-check the memory limit whenever either number changes. Page parsing and S3 upload share one per-pod pool, `CRAWL_PAGE_WORKERS` (default 32). The ml-worker stays at concurrency 1 because each Playwright job starts `crawl_concurrency` Chromium processes. See the comment block in `values.yaml`.
**Status:** fixed, with one correction: `CRAWL_PAGE_WORKERS` defaults to **12** in code (`crawler_common.py:41`) and no Helm env sets it. The "32" comes from a stale `values.yaml` comment, and the doc says so. The rest is applied as suggested

### F3 · major · consistency · lead ("For the verdict rules, see ARCHITECTURE.md 'Website verdict'")
**Problem:** The doc sends readers to ARCHITECTURE.md for the verdict rules, but that section contradicts this chapter and the code. Its "Verdict ladder" bullet lists `verified › confirmed › likely › social_only › directory_only › none` and leaves out `unreachable`. It says "no `company_web_extract` rows at all (never crawled) → unknown", which ignores the terminal `none`/`unreachable` outcomes. It also calls `classify_search_results` a "crawl-queue-ordering helper", while R10 records it as dead (no callers). A reader who follows the link gets the pre-fix model that round 1 removed from this chapter. The same stale "crawl-queue-ordering helper" wording appears in the code comment at website_status.py:331-334.
**Evidence:** ARCHITECTURE.md:2675-2700 ("no extract rows … → unknown", the `classify_search_results` bullet, "Verdict ladder"). `compute_verdict` lines 315-330 (`get_identity_outcome` → UNREACHABLE / NONE). grep: `classify_search_results` has no callers in `app/`.
**Suggestion:** In ARCHITECTURE.md, replace the ladder with: "`verified` › `confirmed` › `likely` › `none` › `unreachable` (retryable), NULL while the identity phase runs. `social_only`/`directory_only` are legacy values that `recompute_website_status` clears." Extend the "no extract rows" bullet with the `get_identity_outcome` branch, and mark `classify_search_results` as unused (R10). If ARCHITECTURE.md can't be changed in this pass, change the lead here to "verdict thresholds and scoring details: ARCHITECTURE.md 'Website verdict' (its verdict ladder predates `unreachable`; this chapter is current)".
**Status:** fixed: ARCHITECTURE.md "Website verdict" updated (the no-extract branch now has `get_identity_outcome` / `sync_terminal_website_status`, `classify_search_results` is marked dead, the ladder includes `unreachable`). The lead now says ARCHITECTURE.md holds thresholds and scoring details. The stale code comment at `website_status.py:331` is a code change, covered by R10

### F4 · minor · diagrams · diagram 1 (round-1 F13 follow-up)
**Problem:** The LR redraw made the diagram very wide: viewBox `0 -1 2613.8 713.0`. At a typical 800-900 px page width it scales by about 0.33, so the 16 px labels render at about 5 px. That is less readable than the round-1 version (about 8-9 px). The content is now right. Only the size fails.
**Evidence:** `docs/arc42/img/05b-web-enrichment-1.svg` line 1 viewBox. Labels checked as present in the SVG: `web_search_batch`, `web_crawl_`, `compute_verdict`, `website_url`, "either,".
**Suggestion:** Keep `flowchart LR` but stack the stages: put the three subgraphs in a `TB` outer flow with `direction LR` inside each, or move the five table nodes into a second row. Another option is to drop `crawler_common` and `crawler_sitemap` from the diagram (the Modules table covers them) and merge `crawler_http`/`crawler_playwright`/`crawler_external` into one "crawler tiers: http → playwright → external (paid)" node. Aim for at most about 1200 px wide.
**Status:** fixed: diagram redrawn as stacked stages with merged crawler tiers. The SVG went from 2614 to 702 px wide

### F5 · minor · accuracy · §Key tables, `company_search_results`
**Problem:** "Raw search hits per company and query" is wrong. The table has one row per company (`company_id` is the primary key). It stores the scored hits and the full provider response as JSON, plus the provider and the query params. "Per query" suggests that several searches per company accumulate, and they don't, because a re-search overwrites the row.
**Evidence:** `app/models/company_search_result.py:14,29-37` ("One row per company", `company_id … primary_key=True`, `results_raw`, `full_raw`, `params`, `provider`).
**Suggestion:** "One row per company: the latest raw search response (`results_raw`, `full_raw`), provider and query params".
**Status:** fixed: one row per company (verified the PK in `company_search_result.py:30`)

### F6 · minor · completeness · §Jobs `recompute_website_status`, §"Website verdict" last paragraph
**Problem:** The doc says `recompute_website_status` "recomputes the website verdict for all companies". It only processes companies that have a `company_search_results` row (inner JOIN). It also rewrites `web_score` and `combined_score` whenever the verdict's score changes. So the advice to "run `recompute_website_status` afterwards" (after `enrich_web_purpose_sim`) also re-ranks leads. The doc should say so, because combined score drives the dashboard ordering.
**Evidence:** `handle_recompute_website_status` (web_crawl.py:1459-1553): `JOIN company_search_results csr ON csr.company_id = c.id`, and `update_fields["web_score"]` / `["combined_score"]` when `verdict.web_score != row[1]`. `compute_verdict` returns `web_score = round(best_conf * 100)` (website_status.py:298).
**Suggestion:** Jobs row: "Recomputes the website verdict, `web_score` and `combined_score` for every searched company, keyset-chunked. No API cost." Verdict section: "… so re-running that job can change verdicts. Run `recompute_website_status` afterwards. It also updates `web_score` and `combined_score`, so lead rankings can shift."
**Status:** fixed: Jobs row and verdict section both name the `web_score`/`combined_score` updates and the searched-companies scope

### F7 · minor · completeness · §"Website verdict", §Invariants bullet 3, diagram
**Problem:** The reader isn't told who writes `companies.website_status`. There are four writers. `compute_verdict` is called from `web_extract`, from the search step and from `recompute_website_status`. The crawl batches also write `none`/`unreachable` directly through `crud.crawler.sync_terminal_website_status` when the identity phase ends without an extract. The diagram shows only `website_status → companies`. Invariant 3 ("comes only from crawl extracts") is too narrow: `none` and `unreachable` come from the crawl state, not from extracts. A developer adding a new verdict value has to change both paths and won't know about the second one.
**Evidence:** callers of `compute_verdict`: web_crawl.py:1297, web_enrichment.py:190, the recompute handler. `sync_terminal_website_status` callers: web_crawl.py:283, 629, 733. Its docstring (crawler.py:862-876) says it "mirrors compute_verdict's taxonomy".
**Suggestion:** Invariant 3: "The website verdict comes only from crawl results, never from search snippets: from extracts (`website_status.compute_verdict`), or from the crawl state when the identity phase ended without one (`get_identity_outcome`, and `crud.crawler.sync_terminal_website_status` after each crawl batch). Keep the two in step." Add a dashed edge from the crawl subgraph to `t_co` labelled "none / unreachable".
**Status:** fixed: invariant 3 names both writers. Dashed diagram edge "identity phase ended without extract: none / unreachable"

### F8 · minor · completeness · §"Website verdict", verdict list
**Problem:** `confirmed` and `likely` have no definition, although they are the two verdicts an operator tunes. Nothing says that a UID mismatch discards an extract. The thresholds are settings, so they can be changed without a deploy.
**Evidence:** `load_thresholds` (website_status.py:112-113): `website_confirmed_confidence` 0.65, `website_likely_confidence` 0.45. `_extract_tier` lines 190-221 (`uid_matches_zefix=False` → discarded).
**Suggestion:** "- `confirmed`: extract confidence ≥ `website_confirmed_confidence` (default 0.65) - `likely`: confidence ≥ `website_likely_confidence` (default 0.45)". Add: "An extract whose UID contradicts Zefix is discarded."
**Status:** fixed: thresholds as settings (verified `website_status.py:112-113`), plus the UID-mismatch discard

### F9 · nit · readability · §Jobs, §"Where crawls run"
**Problem:** "Phase A" (Jobs table) and "identity phase" (everywhere else) mean the same thing, and the doc never says so. "Tier" means both crawl tier and verdict tier (see F1).
**Suggestion:** In the Jobs lead, add "Phase A = identity phase, phase B = content phase (glossary)." Use "crawl tier" and "verdict tier" when the bare word is ambiguous.
**Status:** fixed: Jobs lead defines phase A/B. The new invariant uses "crawl tier"

### F10 · nit · consistency · lead, link to `web-pipeline-holistic-rework`
**Problem:** The linked design doc opens with "Status: approved scope, not yet implemented (2026-07-24)". The reasoning behind the shipped crawl-only verdict (phase 3) is in `web-identity-rework.md`. A reader who follows the link for "the reasoning" can't tell which parts are live.
**Suggestion:** "For the reasoning, see decision 7 in §9 and [web-identity-rework](../code-review/web-identity-rework.md) (phase 3 shipped). The wider, mostly unimplemented plan is [web-pipeline-holistic-rework](../code-review/web-pipeline-holistic-rework.md)."
**Status:** fixed: reasoning now links to web-identity-rework (phase 3 shipped), and the holistic plan is labelled "mostly unimplemented"

### F11 · nit · accuracy · §Invariants intro
**Problem:** "Each rule below exists because of a past bug" claims more than the evidence shows. Bullets 1, 2 and the proposed preempt bullet trace to bugs recorded in code comments. Bullet 3 is a design decision (identity rework phase 3), and bullet 5 is the general 700k-row rule.
**Suggestion:** "Each rule below guards against a known failure (a past bug, or a design decision with a §9 record). A change that breaks one needs a decision record."
**Status:** fixed: intro reworded as suggested

## Gates (doc-fix round 2, all three docs)

`render_diagrams.py` ok (17 diagrams, idempotent, alt texts kept) · `gen_arch_docs.py` ok ·
`tests/test_architecture_guards.py` 3 passed · lint 06-runtime 0, 05f 0, 05b 0, 11-risks 0.

## Also fixed (shared)

- `05a-register-data.md`: `routes.search` row now holds the semantic-search detail (single home).
- `05e-accounts-billing.md`, `09-decisions.md`: "every pod" and "same app" wording.
- `ARCHITECTURE.md` "Website verdict": no-extract branch, dead `classify_search_results`, ladder with `unreachable`.
- `11-risks.md`: R13 extended, new R14 (CSV export loses credits), R15 (`mark_paused` ownership), R16 (`_ML_ONLY_JOB_TYPES`).
- Tooling: `render_diagrams.py` preserves alt text. `doc_lint.py` knows HTTP methods.

## Code notes (not doc findings, for the owner)

- `_ML_ONLY_JOB_TYPES` (web_crawl.py:29-34) leaves out `enrich_web_purpose_sim` and `strip_purpose_semantic`, which are both on the ml-worker whitelist. This may be intended, since both are light jobs, but it fits the allow-list drift pattern. Nothing tests that the set matches the whitelist.
- `handle_recompute_website_status` takes its progress total from `COUNT(*) FROM company_search_results`. This is correct only because that table has one row per company.
- The comment at website_status.py:331-334 still calls `classify_search_results` a "crawl-queue-ordering helper" (see F3).

## Tooling notes

- None. Lint is clean, and the round-1 false positive no longer fires.

## Checked and correct (round 2, new or changed claims)

- Preempt pauses re-queue at once (`JobPausedError(requeue=True)`, job_worker.py:137-149). Glossary row 23 and 06-runtime lines 83/98 agree.
- `NO_DEDUP` contains all six crawl types plus `web_select_url`, `csv_export` (job_worker.py:174-176). `web_extract` key `web_extract:{org}:{shard}/{count}` (lines 196-199). The 14,277 incident comment exists.
- `crud.crawler.claim_crawl_batch` uses `FOR UPDATE OF cs SKIP LOCKED` (crawler.py:400-477). `escalate_to_external` exists (crawler.py:834), and its only caller is the identity-phase Playwright bot-block branch (web_crawl.py:596-608).
- `web_crawl_http` escalates hard bot blocks (cloudflare / js_challenge / captcha) and JS to `js_required`, then auto-enqueues `web_crawl_playwright`, or `web_crawl_content_playwright` in the content phase (web_crawl.py:580-593, 744-774). It also auto-enqueues `web_extract` (783-798).
- `web_extract` auto-enqueues `web_crawl_content` on phase-B advance and `web_crawl_http` for fallback candidates (web_crawl.py:1422-1438).
- `recompute_website_status` is keyset-chunked (`c.id > :last ORDER BY c.id LIMIT`) and overwrites `website_status` for every searched company, which clears the legacy values.
- `_sync_url_candidates` exists (web_enrichment.py:558) and selects the best candidate inline. The `google_search_provider` setting defaults to `serper`.
- ml-worker concurrency 1 and crawler-http 2 in values.yaml and prod.yaml. ml-worker template comment lines 53-55.
- `verified` = UID or name+address match. `none` / `unreachable` from `get_identity_outcome` (website_status.py:315-330).
- Links resolve: 06-runtime.md, 09-decisions.md (decision 7 is the identity row), both code-review docs, §5.3 = 05a-register-data.md (names `geocoding_pipeline` → `clients.geocoding_client`, line 64), §5.5 = 05c-ml-classification.md (lists `enrich_web_purpose_sim`).
- Glossary rows 16-18 (identity category, website verdict, phase A/B) match the doc.
- The diagram source matches the SVG. Job names on the subgraphs and the directory and `companies` edges are rendered.
- Everything under round 1's "Checked and correct" was unchanged and not re-checked. §4 accepted debt was not re-reported.
