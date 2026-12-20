# 4. Solution strategy

| Goal | Strategy |
|---|---|
| Data correctness | **Facts once, globally; opinions per scope.** Register data, crawl results and extracted facts are stored once. Scores and workflow state live in per-org (or per-user) overlay tables. Website identity is an evidence ledger with categorical verdicts, not a single number |
| Scale-safe batches | **Every job is a resumable batch over keyset pages.** Handlers report a cursor (`resume_from`), commit per chunk and check cancel/pause flags between companies |
| Operability | **Postgres is the only stateful dependency.** The job queue is the `job_runs` table (atomic `SKIP LOCKED` claim, heartbeat, recovery sweep). No Redis, no broker, nothing extra to back up |
| Workload isolation | **One image, many roles.** The same app image runs as web pod, api-worker and crawler-http, and an ML image runs ml-worker. Each pod picks job types through `JOB_TYPE_WHITELIST` |
| Cost control | **Gate before enqueue.** Preflight checks and credit deduction happen when a job is enqueued and are refunded on failure or cancel. Expensive tiers (Playwright, ScrapingDog, LLM) are only reached by escalation |
| Fast reads at 700k rows | **Push filtering into SQL.** Indexed filter columns, pgvector for semantic search, streamed CSV export to S3 |

## Technology choices

| Area | Choice | Reason |
|---|---|---|
| API | FastAPI + SQLAlchemy 2 (sync sessions in threads) | Simple, typed, one process model for API and jobs |
| DB | PostgreSQL 16 + pgvector via CloudNativePG | One store for relational data, queue and embeddings. WAL archiving to S3 |
| Frontend | Next.js (App Router), proxies `/api` to FastAPI | SSR for SEO pages, one origin, no CORS |
| ML | sentence-transformers (multilingual mpnet), spaCy NER, lingua, scikit-learn/HDBSCAN | Runs offline on CPU, on the ML node |
| Crawling | httpx → curl_cffi → Playwright → ScrapingDog | Cheapest tier first, escalate only on bot blocks |
| Infra | K3s on Hetzner, Helmfile, Terraform, GitHub Actions | Low cost, reproducible, deploys triggered by commit tags |
