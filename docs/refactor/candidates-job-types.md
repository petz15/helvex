# Deletion candidates — job types (Phase 1)

57 job types are registered in `app/services/jobs/job_handlers/__init__.py`. Almost all have a
button in the UI, so the code can't tell us what's unused — prod usage decides.

## Step 1 — get prod usage

Run against prod (read-only) and paste the result into the "last run" column:

```sql
SELECT job_type,
       max(started_at)::date                               AS last_run,
       count(*)                                            AS runs_kept,
       count(*) FILTER (WHERE status = 'completed')        AS completed
FROM job_runs
GROUP BY job_type
ORDER BY last_run DESC NULLS LAST;
```

`cleanup_job_runs` keeps the most recent runs per type, so `last_run` stays reliable.
Types missing from the result have never run.

## Step 2 — mark each row

Fill **Decision** with `keep`, `delete`, or `later` (= decide in Phase 3/4 rework).
"Suggest" is my default based on what the job does; prod usage overrides it.

### A. One-off backfills / repairs — likely done, strongest delete candidates

| Job type | What it does | Suggest | Risk | Last run | Decision |
|---|---|---|---|---|---|
| `reextract_purpose` | Re-parse purpose from stored Zefix data | delete | low | | keep — reusable after parser changes |
| `reextract_zefix_raw` | Re-parse fields from stored raw Zefix JSON | delete | low | | keep — reusable after parser changes |
| `re_geocode` | One-time re-geocode; **also auto-enqueued at startup** (`app/main.py:187`) | delete | low | | keep — step after every `uid_import` |
| `backfill_shab_old_uid_extraction` | Backfill old-UID extraction on SHAB pubs | delete | low | | **deleted** (2026-11-08) |
| `resolve_shab_old_uids` | Map old UIDs in SHAB pubs to companies | delete | low | | keep — resumable, rerun as data arrives |
| `link_sogc_stubs` | Link SOGC stub rows to companies | delete | low | | **deleted** (2026-11-08) |
| `repair_is_current` | Repair `is_current` flags on SOGC roles | delete | low | | **deleted** (2026-11-08) |
| `resolve_bisher_links` | Resolve "bisher" (previous) links in SOGC | delete | med | | |
| `reopen_identity` | Reopen crawler identity verdicts for re-check | delete | low | | **deleted** (2026-11-08) |

### B. Historical imports — needed only if you re-import from scratch

| Job type | What it does | Suggest | Risk | Last run | Decision |
|---|---|---|---|---|---|
| `shab_archive` | Import SHAB archive (historical) | later | med | | |
| `simap_archive` | Import SIMAP archive (historical) | later | med | | |
| `shab_backfill` | Fill date gaps in SHAB (same handler as daily) | keep route? merge into `shab_daily` with a date param | low | | |
| `simap_backfill` | Same for SIMAP | merge into `simap_daily` | low | | |
| `sogc_preprocess` | Preprocess SOGC publications | later | med | | |
| `extract_sogc_persons` | Extract persons from SOGC | later | med | | |

### C. NOGA / embedding experiments

| Job type | What it does | Suggest | Risk | Last run | Decision |
|---|---|---|---|---|---|
| `reclassify_noga` | Main NOGA classifier | keep | – | | |
| `detect_language_bulk` | Purpose language detection | keep | – | | |
| `build_noga_embeddings` | One-time NOGA vector setup | keep | – | | |
| `noga_v2_explain` | Per-company NOGA explanation (company detail page) | keep if used | low | | |
| `reclassify_low_conf_noga` | Re-run classifier below threshold — same as `reclassify_noga` with a filter | merge into `reclassify_noga` | low | | |
| `embed_purpose_full` | Embed full purpose text | delete if not used by classifier | med | | |
| `embed_purpose_clean` | Embed cleaned purpose text | delete if not used by classifier | med | | |
| `strip_purpose_semantic` | Strip boilerplate from purpose via embeddings | delete | med | | |
| `enrich_web_purpose_sim` | Purpose↔website similarity | later (web identity rework) | med | | |

### D. Clustering / keyword / stopword pipeline

| Job type | What it does | Suggest | Risk | Last run | Decision |
|---|---|---|---|---|---|
| `tfidf_kmeans_cluster` | TF-IDF K-Means clustering (Clusters page) | keep if Clusters page is used, else delete whole group | med | | |
| `cluster_analysis` | Cluster analysis | ↑ same group | med | | |
| `recompute_keywords` | Recompute keywords | ↑ same group | med | | |
| `reextract_keywords` | Re-extract keywords | ↑ same group | med | | |
| `discover_stopwords` | Discover TF-IDF stopwords | ↑ same group | med | | |
| `analyze_boilerplate` | Detect boilerplate phrases | ↑ same group | med | | |

### E. Web search / crawler variants

| Job type | What it does | Suggest | Risk | Last run | Decision |
|---|---|---|---|---|---|
| `web_search_batch` | Serper Google search enrichment | later (web identity rework retires `web_score`) | high | | |
| `recalculate_google_scores` | Recompute `web_score` | later (same) | med | | |
| `web_url_populate` | Seed candidate URLs | keep | – | | |
| `web_crawl_http` | Main HTTP crawler | keep | – | | |
| `web_crawl_content` | Crawl content pages | keep | – | | |
| `web_extract` | Extract from crawled HTML | keep | – | | |
| `web_select_url` | Pick best URL per company | keep | – | | |
| `recompute_website_status` | Recompute website verdict | keep | – | | |
| `web_crawl_playwright` | Browser-based crawl fallback | keep only if it finds sites HTTP misses | med | | |
| `web_crawl_content_playwright` | Browser-based content crawl | ↑ same | med | | |
| `web_crawl_external` | Crawl external sources | delete if unused | med | | |
| `web_crawl_single` | Crawl one company (detail page button?) | keep if used | low | | |
| `directory_crawl` | Crawl directory sites | delete if unused | med | | |
| `discover_directory_domains` | Find directory domains | ↑ same group | med | | |

### F. Core — keep (listed for completeness)

`bulk`, `initial`, `detail`, `uid_import`, `uid_detail`, `shab_daily`, `simap_daily`,
`recalculate_scores`, `claude_classify`, `rescore_scope`, `csv_export`, `billing_renewal`,
`saved_view_alerts`, `cleanup_job_runs`.

## Other findings (not job deletions)

- **Duplicate crawler trigger routes.** These exist twice, and both are called from the UI:
  `/admin/jobs/crawler/{populate-urls,extract,reextract,recompute-website-status,enrich-purpose-sim}`
  (`app/api/routes/admin/__init__.py:326-410`, called from `frontend/src/lib/api.ts:2337-2423`) and
  `/crawler/...` (`app/api/routes/jobs.py:1982-2380`, called from the Collection page). Keep one. → Phase 3.
- `shab_backfill`/`simap_backfill` already share the handler with the daily job; only routes and type names differ.
