# 2. Constraints

| Constraint | Consequence |
|---|---|
| **Single developer** | Prefer boring, few moving parts: Postgres as the queue, no Redis, no message broker |
| **Small Hetzner nodes** (cx43 app, cx43 DB, cax21 ARM for ML) | Memory budgets per pod are explicit. ML runs on its own tainted node |
| **~700k companies, multi-hour `pg_dump`** | Every job batches with keyset/LIMIT pagination. Backups and dumps need long timeouts |
| **Public data sources with rate limits** (Zefix REST, UID SOAP, SHAB, SIMAP) | Imports are resumable, cursor-based and throttled |
| **Paid APIs** (Serper, ScrapingDog, Anthropic and other LLM providers) | Quota tracking, circuit breakers and credit deduction before enqueue |
| **Swiss market**: CHF, DE/FR/IT/EN | Payments via Worldline/Saferpay. Language-aware NOGA matching. UI in four languages |
| **No Google Maps** | Geocoding is offline (swisstopo building addresses, GeoNames fallback) |
| **Privacy** (Swiss FADP / GDPR) | Person data comes only from official publications. Crawled HTML stays in our own S3 |
| **Tech stack** | Python 3.13 + FastAPI + SQLAlchemy 2 + Alembic, PostgreSQL 16 + pgvector, Next.js frontend, Helm on K3s |
