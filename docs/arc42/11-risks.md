# 11. Risks and technical debt

Code-level findings (upward imports, cycles, broken routes, pod drift, hotspots) are **generated** on every run:
**[generated/risks.md](generated/risks.md)**, with the interactive version in the
[architecture viewer](../architecture/index.html). This page lists the risks that code analysis cannot see.

| # | Risk / debt | Impact | Mitigation / next step |
|---|---|---|---|
| R1 | **No HA for control plane or DB** (single K3s server, CNPG `instances: 1`) | Node replacement means downtime. DB loss means a restore from S3 | 2nd/3rd K3s server; CNPG `instances: 2` for switchover |
| R2 | **Full backups can fail**: about 1 in 4 did in December 2026, because the storage dropped connections | Restoring takes longer, since more WAL is replayed | More upload retries. The daily `backup-check.yml` workflow alerts by email. Folder names are fixed in `prod.yaml` and checked on every deploy |
| R3 | **Allow-list drift**: job types vs pod whitelists, and NetworkPolicy labels | Jobs sit `queued` forever with no error | Guarded by `tests/test_job_whitelists.py`. NetworkPolicy labels are still unchecked |
| R4 | **Scoring rework half-migrated**: legacy `companies.*_score` columns dual-written. Map and CSV export filter on them | Org-specific scoring isn't fully respected | Phases 5–6 of `docs/code-review/scoring-multitenancy-rework.md` |
| R5 | **`saved_view_alerts` is never scheduled.** Docs say nightly cron, but only an admin route enqueues it | Users who enable alerts get no emails | Add it to the nightly scheduler in `app/main.py` |
| R6 | **Documentation drift** in hand-written prose. Fixed on 2026-10-15: `web_extract` placement, Stripe, old product name, Helm table, node topology; incident narratives moved to `docs/history/` | Wrong mental model while debugging | Generated views are the source of truth for structure. CI checks arc42 coverage and links. Fix prose when touching a section |
| R7 | **Concentrated complexity**: `worldline_return` (cc 130), `claude_classify_batch` (122), `crud.company._apply_filters` (114), `run_batch_collect` (114) | Hard to change safely, and they change often | Split by concern, test each branch. Start with the Hotspots corner |
| R8 | **Monitoring stack disabled in prod** | Failures surface through users or job events only | Enable kube-prometheus-stack, or at least alert on stale `queued` jobs |
| R9 | **Container scanning is report-only** (Trivy `exit-code: 0`) | Known CVEs can ship | Make CRITICAL a hard gate |
| R11 | **`/metrics` is behind the auth gate.** It isn't in `_PUBLIC_PREFIXES`/`_PUBLIC_EXACT`, so an unauthenticated scrape is redirected to `/login` (read from code, not run) | Re-enabling monitoring (R8) yields empty targets | Exempt `/metrics` for in-cluster scrapes, or protect it with a scrape token, before enabling the ServiceMonitor |
| R12 | **Two job-history pruners disagree.** The startup prune `delete_old_finished_jobs` is unchunked with no per-type floor. `cleanup_job_runs` keeps 20 per type, in chunks | The startup prune undoes the per-type guarantee and can hit `statement_timeout` | Decide on one pruner: drop the startup prune, or make it call the chunked, floored logic |
| R13 | **Scheduler threads run on every pod**, and two of them use a weak "ran today" check (details below) | A second `billing_renewal` the same night once a busy queue pushes the first out of the window | Give both a real `has_*_run_today` query, or gate the schedulers to one pod |
| R14 | **CSV export lost credits** (fixed in code 2026-10-18, details below) | Customers paid for exports that never ran, from 2026-05-03 | Deploy, then decide refunds with `scripts/sql/csv_export_lost_credits.sql` |
| R15 | **`mark_paused` doesn't check job ownership.** A stale execution's shutdown pause also pauses the live one on another pod | Spurious paused/shutdown jobs without a deploy, delayed 3–5 min | Guard the update with `started_at = :own` |
| R16 | **`_ML_ONLY_JOB_TYPES` vs the ml-worker whitelist**: `enrich_web_purpose_sim` and `strip_purpose_semantic` are missing from the set. `tests/test_job_whitelists.py` now checks both directions, with these two as `KNOWN_EXCEPTIONS` | Crawls never yield to them, so they wait behind long crawls | Decide if intended, then add them to the set or document why not, and shrink `KNOWN_EXCEPTIONS` |
| R17 | **Accepted for now: agents can reach prod.** Only a prod environment exists. The in-cluster runner `helvex-prod` has `cluster-admin`, and a pushed branch can point a modified workflow at it before review; branch filters in `deploy-*.yml` and `agent-pr-guard` only act on unmodified workflows or at merge | An agent branch (or any push) could change the cluster without review | Done: unattended GitHub agents use the app `helvex-agent` without *Workflows: write*, on GitHub-hosted machines with restricted network access. GitHub environments `production` and `dev` have a required reviewer and deployment-branch rules, so environment-gated deploy jobs can't run from agent branches. Once test/int exist: an ARC job-started hook that only allows deploy workflows from `main`/`prod_init`, no agent runs with the owner's own login (local worktrees), and runner RBAC narrower than `cluster-admin` |
| R18 | **CSV export and bulk edits wrote org-private data into `companies`** (fixed in code 2026-12-29) | Other orgs could see an org's review status, contact data and tags for exported or bulk-edited companies. The status and tag filters still read `companies`, so they miss org edits | Deploy, run `scripts/sql/csv_export_leaked_org_data.sql`, then decide how to clean up |

Details:
- **R13:** the guards are "ran today" + `dedup_key`, and the dedup key blocks only a second *active* row.
  `billing_renewal` and `discover_directory_domains` check only the last 20 and 50 jobs. The startup `re_geocode` has
  no dedup key.
- **R14:** `GET /companies/export.csv` deducted credits and cancelled the user's earlier export, then crashed on a
  missing import (`app.schemas.job`). It was live from 2026-05-03 (commit 6744dc5). The working
  `POST /jobs/enqueue/csv-export` also silently dropped 19 list filters, so exports could be broader than the user's
  view. Fixed: the GET route is deleted, the dashboard, explorer and categories pages use `QueueExportButton`, the
  export body accepts every list filter, and the worker maps them through `export_filter_kwargs`.
  `tests/test_csv_export.py` and `tests/test_lazy_imports.py` guard it. Open: deploy, and the refund decision.