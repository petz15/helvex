# Review: docs/REVIEW_GUIDE.md (round 1, 2026-10-17)

| Accuracy | Readability | Structure | Completeness | Consistency | Diagrams | Overall |
|---|---|---|---|---|---|---|
| 4 | 4 | 4 | 3 | 3 | 5 | 3 |

Diagrams: the doc has none and needs none (lookup tables are the right form), so 5.

## Findings

### F1 · major · consistency · §3 I7
**Problem:** I7 says "Workflow state and scores never go on `companies`". Today they do: `companies` still carries `web_score`, `ai_score` and `combined_score`, and §4 row 3 and arc42 R4 say the legacy columns are dual-written and still drive map/CSV filters. A reviewer reading I7 alone will either flag every existing write to those columns or conclude that the invariant is fiction.
**Evidence:** `app/models/company.py:50,118,140` (`web_score`, `ai_score`, `combined_score`); `app/models/company_score.py:27-30` (scoped overlay `company_score`, unique on `org_id, user_id, company_id`); arc42 `11-risks.md` R4.
**Suggestion:** Replace the invariant text with: "No *new* workflow state or score columns on `companies`. Use an overlay keyed by `(org[, user], company)` (`org_company_state`, `company_score`). The legacy `companies.*_score` columns are dual-written until the scoring rework finishes (§4)."
**Status:** fixed: I7 now says no *new* columns, names `org_company_state`/`company_score`, and points to the dual-written legacy columns in §4. Same wording applied to arc42 §8.1

### F2 · major · completeness · §3 (missing invariant)
**Problem:** I5 covers only the job-whitelist half of the allow-list-drift risk. arc42 R3 says NetworkPolicy labels are "still unchecked", so a new pod/component label that misses a NetworkPolicy allow-list fails silently, and the guide gives the reviewer no prompt to check it by hand. Same silent-failure class as I5.
**Evidence:** `docs/arc42/11-risks.md` R3; no NetworkPolicy check in `tests/` (`grep -ri networkpolic tests` → nothing).
**Suggestion:** Add a row: "I13 | A new pod or component label is on every NetworkPolicy allow-list it needs (DB, egress, ingress) | `infra/charts/helvex/templates/*networkpolicy*` | Review only (R3)". Also add "NetworkPolicy labels (I13)" to the Jobs / Data model row in §5, or a new "Infra" row.
**Status:** fixed: added I13 (NetworkPolicy allow-lists, review only, arc42 R3) and a new "Infra" row in §5

### F3 · minor · accuracy · §3 I3 "Where"
**Problem:** I3 points to `job_worker._run_recovery_sweep`, but that function only calls into crud. The rule that keeps a user pause paused lives in `crud.job_run`: `AUTO_RESUMABLE_PAUSE_REASONS = ("shutdown", "preempt")`, used by `resume_all_paused_jobs`. A reviewer checking a change to the rule looks in the wrong file.
**Evidence:** `app/services/jobs/job_worker.py:693-710`; `app/crud/job_run.py:476-478`.
**Suggestion:** Where → "`crud.job_run.AUTO_RESUMABLE_PAUSE_REASONS` (used by `resume_all_paused_jobs`, called from `job_worker._run_recovery_sweep`)".
**Status:** fixed: verified `crud/job_run.py:478`. Where now names `crud.job_run.AUTO_RESUMABLE_PAUSE_REASONS` → `resume_all_paused_jobs` ← `_run_recovery_sweep`

### F4 · minor · accuracy · §3 I2
**Problem:** I2 names only one threshold coupled to the 30 s heartbeat. The sweep also calls `resume_all_paused_jobs(db, min_heartbeat_age_seconds=120)`, a second heartbeat-derived threshold. It too would break if the heartbeat were raised past it. The 300 s value is the default argument of `requeue_interrupted_jobs`, so "Where: `crud.job_run`" is right but vague.
**Evidence:** `app/services/jobs/job_worker.py:62` (`_HEARTBEAT_INTERVAL = 30`), `:706` (`min_heartbeat_age_seconds=120`); `app/crud/job_run.py:270-274` (`stale_after_seconds: int = 300`).
**Suggestion:** "`_HEARTBEAT_INTERVAL` (30 s) must stay well below both stale thresholds: `requeue_interrupted_jobs(stale_after_seconds=300)` and the sweep's `resume_all_paused_jobs(min_heartbeat_age_seconds=120)`. Change them together."
**Status:** fixed: verified `job_worker.py:62,706` and `crud/job_run.py:274`. I2 now names both thresholds

### F5 · minor · consistency · §3 I1
**Problem:** The SQL sketch omits `LIMIT 1`, which `CLAUDE.md` includes and the code uses. Without it the sketch reads as "claim every matching row".
**Evidence:** `app/crud/job_run.py` `claim_next_job` (`.limit(1).with_for_update(skip_locked=True)` … `.returning(JobRun.id)`); `CLAUDE.md` "Key invariants".
**Suggestion:** `UPDATE … WHERE id = (SELECT … FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING id`.
**Status:** fixed: added `LIMIT 1` (verified `crud/job_run.py:191` `.limit(1)`)

### F6 · minor · completeness · §3 (missing invariant)
**Problem:** There's no invariant for the auth gate's public-path allow-list. Adding a prefix to it exposes routes without login. That's the highest-impact one-line change in the app, and §5 "API" doesn't mention it.
**Evidence:** `app/main.py:65-73` (`_PUBLIC_PREFIXES`, `_PUBLIC_EXACT`), `:768-778` (`auth_gate`); `tests/test_security_dynamic.py` references it.
**Suggestion:** Add "I14 | Only deliberately public paths are in `_PUBLIC_PREFIXES` / `_PUBLIC_EXACT` | `app/main.py` `auth_gate` | `tests/test_security_dynamic.py`". In §5 API add "any change to the public-path list (I14)".
**Status:** fixed: added I14 (auth gate public paths, `app/main.py:65-73,778`, `tests/test_security_dynamic.py`) and a mention in §5 API

### F7 · minor · structure · §2, §3, §4, §5 (lint `no-lead`)
**Problem:** Four sections open straight into a table. The headings for §3 and §4 carry their purpose, but §2 and §5 don't say who the table is for or when to use it.
**Evidence:** `python scripts/doc_lint.py docs/REVIEW_GUIDE.md` → 4 × `no-lead` (lines 22, 33, 50, 66).
**Suggestion:** §2: "Commands a reviewer needs to check a change locally." §3: "Each row is a rule the code relies on, where it lives, and what catches a break." §4: "Debt the team already knows and has decided on. Report only if a change makes it worse or the decision should change." §5: "Area-specific checks, on top of §3."
**Status:** fixed: lead sentences added to §2–§5 (used the suggested text, slightly shortened). Lint for the doc 4 → 0

### F8 · minor · readability · §6
**Problem:** §6 sets one severity scale (critical/serious/warning/info) for code reviews. Docs reviews use a second scale in `docs/review/RUBRIC.md` (blocker/major/minor/nit). §1 and §6 never mention the doc-review loop, so a reviewer of docs changes doesn't know it exists or which scale applies.
**Evidence:** `docs/architecture/index.html:338` (`sevLabel` critical/serious/warning/info); `docs/review/RUBRIC.md` "Findings"; `CLAUDE.md` lists `docs/review/`.
**Suggestion:** Append to §6: "Documentation reviews use their own scale and format: see [docs/review/RUBRIC.md](review/RUBRIC.md) and the `/doc-review` skill."
**Status:** fixed: §6 now points to `docs/review/RUBRIC.md`, the `/doc-review` skill and the process README

### F9 · minor · completeness · §2 render_diagrams row
**Problem:** "(needs Playwright)" doesn't tell the reader the one-time setup, which includes a browser download.
**Evidence:** `scripts/render_diagrams.py:3` (`pip install playwright && playwright install chromium   # once, dev only`).
**Suggestion:** "`python scripts/render_diagrams.py` (once: `pip install playwright && playwright install chromium`)".
**Status:** fixed: one-time setup command added to the §2 row

### F10 · nit · consistency · §4 counts
**Problem:** "3 import cycles", "imported by 3 tests" and "imported by 10 modules" hold today, but they drift silently and the viewer already shows them live.
**Evidence:** `docs/architecture/data.json` `cycles` = 3. Shim imports in `tests/test_google_search_client.py`, `tests/test_zefix_client.py`, `tests/test_shab_import_regressions.py` = 3. `ingestion.collection` imported by 10 app modules (+ `tests/test_collection_batch.py`).
**Suggestion:** Either add "(as of 0888a15)" or drop the numbers and point at Viewer → Modules.
**Status:** fixed: dropped the counts and pointed at the viewer (live numbers), rather than an "as of" note that also goes stale

## Also fixed

- `LIMIT 1` added to the claim SQL in `docs/arc42/06-runtime.md` (sequence diagram, re-rendered) and `09-decisions.md` ADR 2.
- Both heartbeat thresholds named in `06-runtime.md` (invariants paragraph) and `09-decisions.md` ADR 3.
- "No *new* columns on `companies`" wording in `docs/arc42/08-crosscutting.md` §8.1.

## Gates (doc-fix)

`gen_arch_docs.py` ok · `tests/test_architecture_guards.py` 3 passed · lint `REVIEW_GUIDE.md` 4 → 0; `06-runtime.md` 0; `08`/`09` unchanged (2 and 4 pre-existing issues, left for their own rounds).

## Tooling notes

- `no-lead` fires on §3 and §4, where the heading already states the purpose. That's correct per rubric, low value here.

## Checked and correct

- All linked files exist: arc42 03/05/06/09/11, `arc42/generated/risks.md`, `docs/architecture/index.html`, `docs/history/architecture-changelog.md`, `docs/code-review/{README,company-filtering-deep-dive,scoring-multitenancy-rework,related-entity-identity}.md`, `ARCHITECTURE.md`.
- arc42 domain chapters are §5.3 (`05a`) to §5.9 (`05g`).
- Viewer tabs Layers, Modules, Hotspots, Jobs exist (`index.html:202-205`).
- Scripts exist: `scripts/gen_arch_docs.py`, `scripts/render_diagrams.py` (Playwright).
- All tests named in §2/§3 exist. CI runs `tests/test_architecture_guards.py tests/test_job_whitelists.py` (`.github/workflows/ci.yml:104`).
- `test_architecture_guards.py` covers frontend↔route matching (I10), arc42 coverage (I11) and relative links.
- `test_job_whitelists.py` reads Helm `api-worker`, `ml-worker`, `crawler-http` `-deployment.yaml` whitelists and the web-pod blacklists (I5).
- I1: `crud.job_run.claim_next_job` is a single UPDATE … SELECT … FOR UPDATE SKIP LOCKED … RETURNING.
- I2: `_HEARTBEAT_INTERVAL = 30`; `requeue_interrupted_jobs(stale_after_seconds=300)`.
- I3: only `shutdown`/`preempt` auto-resume (`AUTO_RESUMABLE_PAUSE_REASONS`).
- I4: `_compute_dedup_key` and `NO_DEDUP` in `job_worker.py:156,179`.
- I8: credits deducted at enqueue (`_apply_credit_deduction_if_needed` → `billing.credits.check_and_deduct`), refunded on cancel and fail (`job_worker.py:590,603`). `csv_export` is charged at the route but still passed into `enqueue_job`.
- I9: `app/services/enrichment/crawler_common.py` exists (`resolve_is_public`, `MAX_PAGE_BYTES`).
- I12: `--from-literal` lines exist in `deploy-prod.yml` (44) and `deploy-dev.yml` (29).
- `api.deps` exists (`app/api/deps.py`).
- §4 hotspots match `data.json` top-4 by cc: `worldline_return` 130, `claude_classify_batch` 122, `_apply_filters` 114, `run_batch_collect` 114.
- §4 shims: four `app/api/*_client.py` files; 3 tests import them.
- §4 monitoring disabled (`infra/helmfile.yaml:77`); prune suspended (`infra/environments/prod.yaml:130`); R1, R2, R4, R5, R8, R9 exist in `11-risks.md`.
- §6 severity scale matches the viewer's `sevLabel`.
- Glossary defines `dedup_key` and `pause_reason` consistently with I3/I4.
