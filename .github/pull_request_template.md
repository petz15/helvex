## What and why

<!-- One or two sentences: the problem and the change. Link the issue / ROADMAP item. -->

## Checklist

Tick what applies and delete the rest. CI enforces the items marked (CI).

**Jobs**
- [ ] New job type is registered in `JOB_HANDLERS` **and** on a pod's `JOB_TYPE_WHITELIST` (CI)
- [ ] Wired to the UI: trigger endpoint, status indicator, progress display
- [ ] Processes companies in keyset batches, reports `ctx.progress`, checks `ctx.assert_not_cancelled()`
- [ ] Dedup key and credit cost considered (`_compute_dedup_key`, `_resolve_credit_action_and_count`)

**Data**
- [ ] Alembic migration is safe on ~700k rows (no table rewrite or long lock, or a plan for one)
- [ ] Per-org or per-user state goes in an overlay table, never on `companies` (arc42 §8.1)

**Frontend ↔ API**
- [ ] New or changed endpoints match the frontend calls (CI)

**Docs**
- [ ] arc42 §5.x names every new module, job type, table and page (CI: `generated/coverage.md`)
- [ ] Non-obvious design choice → new row in `docs/arc42/09-decisions.md`
- [ ] Changed a Mermaid diagram → ran `python scripts/render_diagrams.py`
- [ ] New env var → GitHub secret **and** `--from-literal` line in `deploy-prod.yml` / `deploy-dev.yml`

## How it was tested

<!-- Tests added or run, manual checks, screenshots for UI changes. -->

## Agent report (agent/* branches only; delete otherwise)

- **Task:** Closes #
- **Behavior change:** no / yes: <!-- what exactly -->
- **Lines changed:** <!-- +x / -y (CI limit 500, docs included) -->
- **Definition of done:** <!-- paste the tail of pytest, ruff check, and frontend checks if touched -->
- **Reviewer, double-check:** <!-- anything behavior-adjacent -->
- **Noticed, not touched:**
- **Docs updated:** <!-- ARCHITECTURE.md / arc42 §5.x, or "none needed" -->
