# Review guide

For anyone reviewing Helvex code or architecture, human or AI. It tells you what to read, what must not break, and
what is already known, so the review time goes into judgement rather than rediscovery.

## 1. Orientation (about 30 minutes)

Read in this order:

1. [arc42 §3 Context](arc42/03-context.md): what Helvex talks to.
2. [arc42 §5 Building blocks](arc42/05-building-blocks.md): containers and intended layering. Then the domain chapter
   for the area under review (§5.3–5.9).
3. [arc42 §6 Runtime](arc42/06-runtime.md): the job lifecycle is the most important mechanism.
4. [arc42 §11 Risks](arc42/11-risks.md) and [generated findings](arc42/generated/risks.md): what is already known.
5. The architecture viewer, `docs/architecture/index.html` (open in a browser). Use the **Layers** and **Hotspots**
   tabs to see where the code deviates from the intended design.

[ARCHITECTURE.md](../ARCHITECTURE.md) is the detailed reference for a specific subsystem. History and incident
write-ups are in [docs/history/](history/architecture-changelog.md). Design deep dives and their real status are in
[docs/code-review/](code-review/README.md).

## 2. Running things

The commands a reviewer needs to check a change locally.

| Task | Command |
|---|---|
| All backend tests (in-memory SQLite, no Postgres) | `pytest` |
| Guards only (routes, docs coverage, job whitelists) | `pytest tests/test_architecture_guards.py tests/test_job_whitelists.py` |
| Line coverage | `pytest --cov=app` |
| Regenerate the viewer, generated docs and findings | `python scripts/gen_arch_docs.py` |
| Re-render diagram images after editing Mermaid | `python scripts/render_diagrams.py` (once: `pip install playwright && playwright install chromium`) |
| Local stack | see [CLAUDE.md → Commands](../CLAUDE.md) |

## 3. Invariants: flag any change that breaks these

Each row is a rule the code relies on, where it lives, and what catches a break.

| # | Invariant | Where | Protected by |
|---|---|---|---|
| I1 | Job claiming is **one statement** (`UPDATE … WHERE id = (SELECT … FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING id`). Never peek, then claim | `crud.job_run.claim_next_job` | `tests/test_job_dispatch.py`, `tests/test_job_recovery.py` |
| I2 | `_HEARTBEAT_INTERVAL` (30 s) stays well below both stale thresholds: 300 s (`requeue_interrupted_jobs`) and 120 s (`resume_all_paused_jobs`). Change all three together | `job_worker`, `crud.job_run` | `tests/test_job_recovery.py` |
| I3 | The recovery sweep never resumes a `pause_reason='user'` job. A new trigger of the same job type does | `crud.job_run.AUTO_RESUMABLE_PAUSE_REASONS` (used by `resume_all_paused_jobs`, called from `job_worker._run_recovery_sweep`) | `tests/test_job_recovery.py`, `tests/test_crawl_preemption.py` |
| I4 | At most one active job per `dedup_key`. Opting out goes through `_compute_dedup_key`'s `NO_DEDUP` | `job_worker._compute_dedup_key` | `tests/test_job_dispatch.py` |
| I5 | Every `JOB_HANDLERS` entry is on some pod's `JOB_TYPE_WHITELIST` | Helm `*-deployment.yaml` | `tests/test_job_whitelists.py` (CI) |
| I6 | Jobs over companies use keyset batches, never load all 700k rows, report progress per chunk and check cancel/pause between companies | every handler | Review only: check new handlers by hand |
| I7 | No **new** workflow-state or score columns on `companies`: use an overlay keyed by `(org[, user], company)`. Legacy `companies.*_score` columns stay dual-written until the rework ends (§4) | arc42 §8.1 | `tests/test_rescore_scope.py`, `tests/test_company_overlay_scores.py` |
| I8 | Credits are deducted at enqueue and refunded on failure or cancel | `job_worker`, `billing.credits` | `tests/test_credit_refund.py`, `tests/test_credits_service.py` |
| I9 | The crawler never fetches internal addresses and never decompresses unbounded | `crawler_common` | `tests/test_crawler_ssrf.py`, `tests/test_crawler_decompression_bomb.py`, `tests/test_crawler_memory_bounds.py` |
| I10 | Every frontend `/api/v1` call matches a backend route | `frontend/src/lib/api.ts` | `tests/test_architecture_guards.py` (CI) |
| I11 | The arc42 docs name every module, job type, table and frontend page | `docs/arc42/` | `tests/test_architecture_guards.py` (CI) |
| I12 | A new env var needs a GitHub secret **and** a `--from-literal` line in `deploy-prod.yml` / `deploy-dev.yml` | `.github/workflows/` | Review only |
| I13 | A new pod or component label is on every NetworkPolicy allow-list it needs (DB, ingress, egress) | `infra/charts/helvex/templates/networkpolicy.yaml`, `postgres-networkpolicy.yaml` | Review only (arc42 R3) |
| I14 | Only deliberately public paths are in the auth gate's `_PUBLIC_PREFIXES` / `_PUBLIC_EXACT`. Adding one exposes routes without login | `app/main.py` (`auth_gate`) | `tests/test_security_dynamic.py` |

## 4. Known and accepted debt: don't re-report, comment on the decision instead

Debt that is already known and has a decision.
Report it only if a change makes it worse, or if you think the decision should change.

| Item | Decision | Reference |
|---|---|---|
| Upward imports (crud/models → services) and import cycles (live counts: Viewer → Findings) | **Fix incrementally**, one per touching PR | Viewer → Layers, Modules |
| Hotspots: `worldline_return`, `claude_classify_batch`, `crud.company._apply_filters`, `run_batch_collect` | **Fix after characterization tests**. Don't refactor without tests | Viewer → Hotspots, [company-filtering-deep-dive](code-review/company-filtering-deep-dive.md) |
| Scoring rework phases 5–6 (map/CSV still filter on legacy columns) | **Planned** | [scoring-multitenancy-rework](code-review/scoring-multitenancy-rework.md), arc42 R4 |
| `saved_view_alerts` has no scheduler | **Open, needs a product decision** (send time, opt-in) | arc42 R5 |
| No HA for control plane and DB | **Accepted for now** (cost) | arc42 R1 |
| Backup prune CronJob disabled | **Accepted until rewritten** | arc42 R2, ARCHITECTURE.md §14 |
| `app/api/*_client.py` shims: no app importers, some still imported by tests (Viewer → Findings lists which) | **Remove** each once its tests are repointed to `app.clients`. The unused one is a ready cleanup (arc42 R10) | arc42 §5.8 |
| `ingestion.collection` facade, still widely imported (Viewer → Modules) | **Retire gradually** | arc42 §5.3 |
| Web-pod blacklist out of sync for single-worker modes | **Accepted** (prod runs both workers). Fix before using single-worker mode | Viewer → Jobs |
| Routes that query models directly (`routes.persons`, `simap`, `orgs`, `search`, `map`) and the 2.4k-line `routes.jobs` | **Fix incrementally**. Don't copy the pattern into new routes | arc42 §5.8 |
| Monitoring disabled, Trivy report-only | **Planned** | arc42 R8, R9 |
| `RELATED_ENTITY` identity category | **Rejected (measured)** | [related-entity-identity](code-review/related-entity-identity.md) |

## 5. What to look at, by area

Area-specific checks, on top of the invariants in §3.

| Area | Check |
|---|---|
| Jobs | Batching (I6), dedup and credits (I4, I8), whitelist (I5), UI wiring (trigger + status + progress) |
| Data model | Migration safety on 700k rows (no long locks, no full rewrites). Overlay vs global placement (I7). Indexes for new filter columns |
| Crawler | Bounded memory and bodies (I9), SSRF guard on any new fetch path, escalation-tier cost |
| Billing | Idempotency of provider callbacks, credit ledger before/after balances, no charge without a ledger row |
| API | Thin routes that delegate to services. Org scoping via `api.deps`. Superadmin-only where the operation is platform-wide. Any change to the public-path list (I14) |
| Infra | New pods or labels are on the NetworkPolicy allow-lists (I13). New env vars reach the pods (I12) |
| Docs | New code named in arc42 §5.x (CI), a §9 decision row for non-obvious choices, diagrams re-rendered |

## 6. Reporting findings

Use the viewer's severity scale:
- **critical:** likely bug or data loss
- **serious:** design violation that will cost later
- **warning:** smell or missing safeguard
- **info:** observation

Put code findings in the PR or issue. Put architecture risks in [arc42 §11](arc42/11-risks.md), and new decisions or
rejected options in [arc42 §9](arc42/09-decisions.md).

Documentation reviews use their own scale and format: see [docs/review/RUBRIC.md](review/RUBRIC.md) and the
`/doc-review` skill ([process](review/README.md)).
