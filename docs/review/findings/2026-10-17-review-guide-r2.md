# Review: docs/REVIEW_GUIDE.md (round 2, 2026-10-17)

| Accuracy | Readability | Structure | Completeness | Consistency | Diagrams | Overall |
|---|---|---|---|---|---|---|
| 4 | 5 | 5 | 5 | 5 | 5 | 4 |

Round 1 findings F1–F10 are all fixed, and each fix checks out against the code (see below). Lint shows 0 issues.

## Findings

### F1 · minor · accuracy · §4 row "`app/api/*_client.py` shims"
**Problem:** The row says the shims are "still imported by a few tests (Viewer → Modules lists them)". The viewer does not index `tests/`, so it shows every shim with fan-in 0 and lists each one as **"Unused shim"** under Findings. A reviewer who follows the pointer sees "unused" and may delete the shims, and that breaks 3 tests.
**Evidence:** `docs/architecture/data.json` `modules`: `app.api.{geocoding,google_search,shab,zefix}_client` all have `fan_in: 0`. `findings` include "Unused shim `app.api.*_client`" ×4, and no edge comes from `tests`. The importers are `tests/test_google_search_client.py:7`, `tests/test_zefix_client.py` and `tests/test_shab_import_regressions.py:6,82`.
**Suggestion:** "`app/api/*_client.py` shims. The viewer shows them as unused because it doesn't scan tests, but `test_google_search_client`, `test_zefix_client` and `test_shab_import_regressions` still import them | **Remove** once those tests are repointed to `app.clients` | arc42 §5.8"
**Status:** fixed (with a correction): the finding's premise is partly wrong. The viewer does index tests: `data.json` modules carry a `tests` list, and three shim findings already name their importing tests. What misled was the finding *title*, "Unused shim". Also, one shim (`geocoding_client`) really is unused: `tests: []`. Changes: the §4 row now separates `geocoding_client` (delete now) from the three test-imported ones, and the generator title is now "Shim `X` has no app importer" (`scripts/arch_data.py`)

### F2 · nit · structure · §4 lead sentence (line 58)
**Problem:** The new lead is one line of about 140 characters. The rest of the doc wraps prose at about 120.
**Evidence:** `docs/REVIEW_GUIDE.md:58`.
**Suggestion:** Wrap after "a decision.".
**Status:** fixed: wrapped after "a decision."

## Also fixed

- `docs/arc42/05f-platform-api.md` shim row: the same imprecision (implied all four shims are test-imported). Now separates `geocoding_client`.
- Generator: shim findings renamed from "Unused shim" to "Shim `X` has no app importer". The detail says "safe to delete" only when no test imports it.

## Gates (doc-fix)

`gen_arch_docs.py` ok · `tests/test_architecture_guards.py` 3 passed · lint `REVIEW_GUIDE.md` 0 → 0; `05f-platform-api.md` 4 (all pre-existing, none on the edited line).

## Checked and correct

Round 2 (new or changed claims):
- I1 now includes `LIMIT 1`, matching `.limit(1)` in `claim_next_job`.
- I2: `resume_all_paused_jobs(db, min_heartbeat_age_seconds=120)` is called at `job_worker.py:706`, and `stale_after_seconds: int = 300` is at `crud/job_run.py:274`.
- I3: `AUTO_RESUMABLE_PAUSE_REASONS = ("shutdown", "preempt")` is at `crud/job_run.py:478`, and `_run_recovery_sweep` calls `resume_all_paused_jobs`.
- I7: `org_company_state` (`app/models/org_company_state.py`) and `company_score` (unique on `org_id, user_id, company_id`) exist. Arc42 §8.1 line 32 uses the same "dual-written" wording.
- I13: `infra/charts/helvex/templates/networkpolicy.yaml` and `postgres-networkpolicy.yaml` exist. Arc42 R3 says the labels are unchecked.
- I14: `_PUBLIC_PREFIXES` and `_PUBLIC_EXACT` are at `app/main.py:65-73`, `auth_gate` is at `:768`, and `tests/test_security_dynamic.py` tests unauthenticated access through `auth_gate`.
- §4 "Viewer → Findings": the viewer has a Findings tab (`index.html:201`, `data-view="overview"`) that lists the 3 import cycles.
- §4 `ingestion.collection` "widely imported": fan-in is 9 in `data.json`.
- §2 Playwright setup command matches `scripts/render_diagrams.py:3`.
- §6 links `review/RUBRIC.md` and `review/README.md` resolve.

Carried from round 1 (unchanged, not re-checked): linked files, arc42 §5.3–5.9 numbering, test names, CI guard job, I4/I5/I8/I9/I10/I11/I12, hotspot cc values, risk IDs R1–R9, the viewer severity scale, and the glossary terms.
