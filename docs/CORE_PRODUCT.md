# Helvex — Core Product (Phase 0 draft)

> Draft for Peter to edit. Status: **DRAFT — not decided**.
> Rule: anything not under KEEP is FROZEN (code stays, no fixes, no new work, hidden from nav, its jobs stopped)
> or DELETED (removed in Phase 1).

## The product in one sentence

Find Swiss companies that fit my target profile, see why they fit, keep the list fresh, and export it, paid with credits.

Each feature below is tested against that sentence. If it doesn't help *find → qualify → track → export → pay*, it is not core.

## 1. Customer features — KEEP

| Feature | Page(s) | Why |
|---|---|---|
| Sign-up, login, password reset, email verify, invites | `/login` `/register` `/forgot-password` `/reset-password` `/verify-email` `/accept-invite` | Required to use anything |
| Legal pages | `/agb` `/impressum` `/datenschutz` | Legally required |
| Landing + public demo | `/` `/demo` `/demo/company` | Acquisition |
| **Company list with filters** (status, canton, legal form, score, purpose text) | `/app/companies` | The core screen |
| **Company detail** (register data, SHAB history, scores, website) | `/app/companies/[id]` | The core screen |
| **Saved targets** (collection / review status / tags / notes) | `/app/collection` | "Track" |
| **CSV export** | from list/collection | "Export"; what customers pay for |
| AI fit score (Claude) on demand / in batch | from list | Main differentiator |
| Billing: pricing, top-up, credit balance | `/app/pricing` `/app/billing` `/app/payment` | **Must be fixed**, not frozen |
| Account + org members | `/app/account` `/app/org` | Minimum multi-user |

**Open decision: one discovery screen, not five.** `/app/search`, `/app/explorer`, `/app/categories`, `/app/noga` and `/app/companies` overlap.
Recommendation: keep **Companies** (put the NOGA/category filter inside it) and freeze the others.

## 2. Customer features — FREEZE (decide later, with customer evidence)

| Feature | Page | Reason to freeze |
|---|---|---|
| Map | `/app/map` | Nice demo, rarely decisive. Keep it if demo calls show people use it. |
| People / SOGC persons | `/app/people` | Heavy pipeline (SOGC extraction, linking); a separate product |
| SIMAP procurement awards | `/app/simap` | Separate data source, separate product |
| Explorer / Categories / NOGA browser | `/app/explorer` `/app/categories` `/app/noga` | Duplicates the Companies filter |
| Pipeline / Dashboard | `/app/pipeline` `/app/dashboard` | Keep only if it is the collection view under another name |
| Addresses | `/app/addresses` | Unclear customer value |
| Saved-view digest emails | (jobs: `saved_view_alerts`) | Promised on landing page. Keep only if a user has one active |
| BYO LLM keys / public API keys | `/app/admin/api-keys` | No API customers yet |

## 3. Admin tools — KEEP only what you actually open

Suggested KEEP: **Jobs** (`/app/jobs`), **Users**, **Orgs**, **Credits** (manual top-ups while payment is broken), **Errors** (`/app/admin/errors`).
Suggested FREEZE: Analytics, Activity, Clusters, Crawler dashboard, Settings (scoring weights, prompts; freeze with current values).
DELETE: `/app/dev/billing`.

## 4. Jobs that must keep running

| Job | Why |
|---|---|
| `shab_daily` | Keeps the register live; this is the "fresh data" promise |
| `detail` / `uid_detail` / `initial` | Fill in new or changed companies |
| `claude_classify` | AI score |
| `recalculate_scores` / `rescore_scope` | Combined score after changes |
| `csv_export` | Export |
| `billing_renewal` | Only once payment works |
| `cleanup_job_runs` | Housekeeping |
| Web enrichment: **one path only**: `web_search_batch` → `web_select_url` → `web_crawl_http` → `web_extract` | Website + web signal. Freeze the other crawler variants |

**Freeze (stop scheduling, keep the data already computed):**
`web_crawl_playwright`, `web_crawl_content_playwright`, `web_crawl_external`, `web_crawl_content`, `web_crawl_single`, `web_url_populate`,
`directory_crawl`, `discover_directory_domains`, `enrich_web_purpose_sim`,
`cluster_analysis`, `tfidf_kmeans_cluster`, `embed_purpose_clean`, `embed_purpose_full`, `discover_stopwords`, `analyze_boilerplate`,
`build_noga_embeddings`, `reclassify_noga`, `reclassify_low_conf_noga`, `detect_language_bulk`,
`extract_sogc_persons`, `link_sogc_stubs`, `sogc_preprocess`, `simap_daily`, `saved_view_alerts` (unless used).

**Delete (one-time backfills/repairs already run; move to a script if ever needed again):**
`shab_archive`, `shab_backfill`, `simap_archive`, `simap_backfill`, `backfill_shab_old_uid_extraction`, `resolve_shab_old_uids`,
`resolve_bisher_links`, `repair_is_current`, `reextract_keywords`, `reextract_purpose`, `reextract_zefix_raw`, `reopen_identity`,
`re_geocode`, `strip_purpose_semantic`, `recompute_keywords`, `recompute_website_status`, `recalculate_google_scores`, `uid_import`, `bulk`*.

\* `bulk` (full Zefix import): keep it as a CLI command, not a UI job.

## 5. Evidence: run before deciding

```sql
-- Which jobs actually ran in the last 90 days, and who started them
SELECT job_type, count(*) AS runs, count(DISTINCT org_id) AS orgs, max(created_at) AS last_run
FROM job_runs WHERE created_at > now() - interval '90 days'
GROUP BY job_type ORDER BY runs DESC;

-- Which company fields users edited (review status, tags, contact info...)
SELECT field, count(*), count(DISTINCT user_id) AS users, max(changed_at)
FROM audit_log WHERE changed_at > now() - interval '90 days'
GROUP BY field ORDER BY 2 DESC;
```

A job type with zero runs, or runs only by you, goes to FREEZE or DELETE without further debate.

## 6. Questions only you can answer

1. Who is the customer: sales teams buying leads, or analysts doing market research? (Sales → keep collection + export + digest. Research → keep map + categories.)
2. What did your existing users actually do? (Check the queries above, or ask two of them.)
3. Is People/SOGC or SIMAP something you plan to sell **in the next 3 months**? If not, freeze.
4. Fixing payment: is it in the Phase 0 scope? Recommendation: yes, it is the top KEEP item.
