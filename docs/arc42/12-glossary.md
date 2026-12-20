# 12. Glossary

| Term | Meaning |
|---|---|
| **Zefix** | Central index of the Swiss commercial register. Source of company master data |
| **UID** | Swiss business identification number (`CHE-123.456.789`), checksum-validated. Primary company key across sources |
| **SHAB / SOGC** | Swiss Official Gazette of Commerce: publications of register changes, people and auditors |
| **SIMAP** | Swiss public procurement platform. Tender awards are linked to companies |
| **NOGA** | Swiss industry classification (NOGA 2025, ~2000 level-5 codes) |
| **Zweigniederlassung** | Branch office. Skipped for crawling, and inherits the head office website at read time |
| **flex score** | Score from Zefix data alone (no API cost), used to prioritise expensive enrichment |
| **web score** | Quality of the website match (being replaced by the website verdict) |
| **AI score** | LLM classification score, stored per org in `org_company_ai` |
| **combined score** | Weighted mix of the scores, with weights configurable per org or user |
| **scope** | `(org)` or `(org, user)` for which scores are materialised in `company_score` |
| **identity category** | Per-candidate website category in `company_web_extract.identity_category`: MATCH_UID / MATCH_STRONG / MATCH_WEAK / MISMATCH / UNKNOWN. Stored for display and audit |
| **website verdict** | Per-company result in `companies.website_status`: verified / confirmed / likely / none / unreachable, or NULL while the identity phase runs. Computed from crawl extracts only |
| **phase A / phase B crawl** | A: identity pages (impressum, contact, about). B: the whole site, after identity is confirmed |
| **job type** | Key in `JOB_HANDLERS`. One handler, one row type in `job_runs` |
| **dedup_key** | Ensures at most one active job of a type per org (or globally) |
| **heartbeat** | `last_heartbeat_at` on a running job, stamped every 30 s. A stale heartbeat means the pod died |
| **recovery sweep** | `_run_recovery_sweep`, every 180 s on every worker loop: requeues jobs with a stale heartbeat and resumes shutdown/preempt pauses |
| **preempt** | A crawl job yields its pod to a queued ML job and is re-queued at once (`pause_reason='preempt'`) |
| **waiting_external** | Job state while an LLM Batch API job runs at the provider. `_llm_poll_loop` completes or fails it |
| **pause_reason** | `user`, `shutdown` or `preempt`. Only non-user pauses auto-resume |
| **whitelist / blacklist** | `JOB_TYPE_WHITELIST` / `JOB_TYPE_BLACKLIST` env vars that decide which pod runs which job types |
| **credit** | 0.0001 CHF. Prepaid unit deducted for metered operations |
