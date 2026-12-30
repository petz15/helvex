# CLAUDE.md

**Helvex**: B2B lead intelligence for Swiss SMEs. Imports ~700k companies from the Zefix register, enriches them (web crawl, Serper search, Claude Haiku scoring, NOGA classification, offline geocoding) and sells access via prepaid credits with per-org multi-tenancy. FastAPI + SQLAlchemy + PostgreSQL/pgvector backend, Next.js frontend, K3s on Hetzner.

More specific rules live next to the code: [app/services/jobs/CLAUDE.md](app/services/jobs/CLAUDE.md), [alembic/CLAUDE.md](alembic/CLAUDE.md), [frontend/CLAUDE.md](frontend/CLAUDE.md).

## Hard rules

- **Never load all companies at once.** The `companies` table has ~700k rows; a full load OOMs the pod. Every job, query or transformation uses keyset/chunked batches, like the existing enrichment jobs.
- **Per-org state goes in overlay tables** (`org_company_state` etc.), never on `companies`: the same company has different workflow state per org.
- **Never change without being asked:** DB schema/migrations, the job claim statement, heartbeat/recovery timing, billing/credit logic, auth, API shapes used by the frontend. These break production silently or cost money.
- **Never write `[deploy-*]` tags** in commits, PR titles or branch names. A tag deploys; deploys are the user's call.
- **Ask when uncertain** about requirements, UI/UX, job triggering, data model, billing or multi-tenancy. Guessing there is more expensive than asking. In autonomous runs: open a draft PR with the question instead.
- **New background jobs are wired to the frontend:** trigger endpoint, status indicator, progress display. Use `/new-job-type`.
- **Use as few tokens as possible.** Prefer CodeGraph (`codegraph_explore`) over grep/read when it is available.

## Git

- **Interactive sessions:** never create git commits.
- **Autonomous runs** (cloud sessions, scheduled tasks, headless `claude -p`, agent worktrees): branch `agent/<short-task>` from `origin/prod_init` (the trunk; `main` is stale), commit there, push and open a PR into `prod_init` with the template, self-review with `/code-review`, then enable auto-merge (`gh pr merge --auto --squash`) unless the PR is a draft or touches protected paths. Merging does not deploy. Never push to `main` or `prod_init`, never merge directly or with `--admin`, never force-push. Use `/agent-task`.

## Every task

- **One goal per session.** Other problems go under "Noticed, not touched", unfixed.
- **Max ~500 changed lines per task, docs included** (CI enforces this on agent PRs). Bigger → stop and propose a split.
- **Tests are the spec.** A test failing after your change means the change is wrong; don't edit the test unless the task says so.
- **Targets for new and changed code:** file ≤ 800 lines, function ≤ 60, route handler ≤ 40. Routes parse input → call one service → return (no queries, loops or business rules in `app/api/routes/`). CRUD = DB access only, services = logic, no layer skipping.
- **Security and privacy problems stay out of public text.** The repo is public: never describe an unfixed one in issues, PRs, commits, comments or docs. Unattended agents report it as in `/agent-task`; interactive sessions tell the user.

## Features and bug fixes

- **Build what the issue says, nothing extra.** Open product decision (who, what it costs, what users see) → ask, don't guess.
- **Every acceptance criterion gets a test** that fails without the change. Bug fix: write the failing test first.
- **Every change users can see** gets a browser check with a picture in `e2e/test_pages.py` ([e2e/README.md](e2e/README.md)). It runs on GitHub, in a temporary copy of the app (check `test-copy`).
- **New dependency, table, column, setting, env var or job type** only if the issue names it. Reuse what exists first.
- **`prod_init` stays deployable after every merge.** Users see a feature only when it is complete; until then nothing links to it.
- **User-visible text** goes in all four files in `frontend/messages/`.

## Refactor tasks (kind "Refactor", or when the user asks for clean-up)

Goal: smaller and simpler code. Success = lines and concepts removed. Prompt templates: [docs/refactor/PROMPTS.md](docs/refactor/PROMPTS.md).

- **No behavior change:** same inputs → same outputs, API responses, DB writes, job_runs progress.
- **Delete before you add.** No new abstractions (base classes, registries, factories, generic helpers) unless they remove more code than they add in the same change.
- **No new dependencies, job types, tables, settings or env vars.**
- **Deletions:** only code the task names or code with zero references in `app/`, `frontend/`, `tests/`, `infra/`, `.github/`, `scripts/`. Removing a job type removes handler, `JOB_HANDLERS` entry, route, frontend trigger/labels, `JOB_TYPE_WHITELIST`/`BLACKLIST` in infra values, dedup config and docs; then the type string must have zero hits (old migrations excepted).

## Definition of done

All must pass; quote the output in the PR (autonomous) or the final report (interactive):
- `python -m pytest` (≈540 tests, ~1 min, in-memory SQLite, no Postgres needed)
- `python -m ruff check app/`, and `python -m ruff format <file>` on every **new** Python file (never reformat existing files: it bloats the diff)
- `frontend/` changed → `cd frontend && npx tsc --noEmit && npm run lint && npm run build`

On `agent/*` branches a Stop hook ([.claude/hooks/stop-gate.sh](.claude/hooks/stop-gate.sh)) runs these and blocks finishing until they pass. If something cannot pass, open a **draft** PR that says exactly what fails and why.

## End-of-session report (always)

1. What changed (files, lines added/removed)
2. Test result before/after
3. Anything behavior-adjacent a reviewer should double-check
4. Noticed, not touched
5. Docs updated (ARCHITECTURE.md / arc42 §5.x), or "none needed"

## Where to look

- [docs/arc42/](docs/arc42/): start here to locate code. Domain chapters §5a–5g (register data, web enrichment, ML/NOGA, scoring & tenancy, accounts & billing, platform/API, frontend), runtime flows §6, deployment §7, decisions §9.
- [ARCHITECTURE.md](ARCHITECTURE.md): detailed reference for bug fixing (jobs §6, scoring §8, credits §9, crawler §17, bug-fix cheatsheet §21). **Update it** after a feature or structural change; keep the update to the facts that changed.
- [docs/REVIEW_GUIDE.md](docs/REVIEW_GUIDE.md): invariants, accepted debt, how to review.
- `docs/architecture/index.html`: generated viewer (`python scripts/gen_arch_docs.py`).
- New modules, job types, tables or pages must be named in the matching arc42 §5.x chapter, or `tests/test_architecture_guards.py` fails.
- Doc quality loop: `/doc-review <doc>` then `/doc-fix <findings>` (see [docs/review/](docs/review/)).

## Commands

```bash
# backend (Windows: .venv\Scripts\activate)
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.backend.txt
cp .env.example .env          # POSTGRES_* and SERPER_API_KEY at minimum
alembic upgrade head          # needs a real Postgres; ask first
uvicorn app.main:app --reload

pytest                        # all tests, SQLite
pytest tests/test_routes.py   # one file

cd frontend && npm install && npm run dev

docker compose up --build     # full stack at https://localhost/ui (run scripts/gen-certs.sh once)

python -m app.run_collector bulk|batch --limit 100|initial --name "Muster AG"   # jobs via CLI
```

Deploys, kubectl and helmfile are the user's job; see [RUNBOOK.md](RUNBOOK.md) and arc42 §7.
