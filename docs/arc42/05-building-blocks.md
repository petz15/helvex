# 5. Building block view

## 5.1 Level 1: containers (C4 L2)

<!-- diagram: 05-building-blocks-1 -->
![5.1 Level 1: containers (C4 L2)](img/05-building-blocks-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart TB
  browser(["Browser"])

  subgraph cluster["K3s cluster · namespace helvex-prod"]
    traefik["Traefik ingress<br/>TLS, rate limit"]
    fe["frontend<br/>Next.js · SSR + UI"]
    web["web pod (app)<br/>FastAPI · REST + SSE<br/>no jobs in prod"]
    apiw["api-worker ×2<br/>app image · registry, imports,<br/>search, LLM, export, billing"]
    crawl["crawler-http ×2<br/>app image · httpx crawl,<br/>URL selection, extract"]
    ml["ml-worker ×1<br/>ML image · embeddings, NOGA,<br/>clustering, Playwright, extract"]
    pg[("PostgreSQL 16 + pgvector<br/>CloudNativePG<br/>data + job queue")]
  end

  s3[("Hetzner S3")]
  ext["External APIs<br/>(see §3)"]

  browser --> traefik
  traefik -->|"/"| fe
  traefik -->|"/api, /health"| web
  fe -->|"server-side fetch +<br/>/api rewrite"| web
  web -->|"enqueue: INSERT job_runs"| pg
  apiw & crawl & ml -->|"claim: UPDATE … SKIP LOCKED"| pg
  web -->|"SSE: poll job_runs"| pg
  apiw --> ext
  crawl -->|websites| ext
  ml -->|websites, Playwright| ext
  crawl & ml -->|raw HTML| s3
  apiw -->|CSV exports| s3
  pg -->|WAL + base backups| s3
```

</details>
<!-- /diagram -->

The containers share no state except Postgres (and S3 for blobs). A pod's role is defined by its job-type whitelist.
The live mapping is generated: see [generated/deployment.md](generated/deployment.md).

| Container | Image | Responsibility | Source |
|---|---|---|---|
| frontend | `helvex-frontend` | Pages, i18n (DE/FR/IT/EN), calls `/api/v1/*` | `frontend/src` |
| web (app) | `helvex-app` | HTTP API, auth, SSE job stream. Like every pod, it also starts the nightly scheduler threads ([§6.4](06-runtime.md#64-scheduled-work)) | `app/main.py`, `app/api/routes` |
| api-worker | `helvex-app` | Register imports, search enrichment, LLM classification, export, billing renewal | `app/services/jobs` + handlers |
| crawler-http | `helvex-app` | Website crawling (httpx/curl_cffi), URL selection, extraction | `app/services/enrichment/crawler_*` |
| ml-worker | `helvex-ml` | Embeddings, NOGA, clustering, Playwright crawling, spaCy extraction | `app/services/ml`, `crawler_playwright` |
| postgres | CNPG | All relational data, `job_runs` queue, pgvector embeddings | `app/models`, `alembic/` |

## 5.2 Level 2: inside the backend (C4 L3)

<!-- diagram: 05-building-blocks-2 -->
![5.2 Level 2: inside the backend (C4 L3)](img/05-building-blocks-2.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart TB
  routes["api.routes<br/>HTTP endpoints"]
  deps["web: api.deps · auth<br/>session / JWT / org context"]
  jobs["services.jobs<br/>worker loop · claim · dedup · credits"]
  handlers["services.jobs.handlers<br/>one handler per job type"]

  subgraph domain["Domain services"]
    ingestion["ingestion<br/>Zefix · UID import"]
    registry["registry<br/>SHAB/SOGC · SIMAP · persons"]
    enrichment["enrichment<br/>search · crawl · extract · geocode"]
    ml["ml<br/>embeddings · NOGA · clusters"]
    scoring["scoring<br/>flex/web/AI · rescore_scope"]
    billing["billing<br/>credits · Worldline · tiers"]
    notif["notifications<br/>email · alerts · activity"]
    platform["platform<br/>S3 · LLM providers · CSV"]
  end

  crud["crud<br/>DB access only"]
  clients["clients<br/>external API wrappers"]
  models["models<br/>SQLAlchemy ORM"]
  core["core<br/>config · database"]

  routes --> deps
  routes --> jobs
  routes --> domain
  routes --> crud
  jobs --> handlers
  handlers --> domain
  domain --> crud
  domain --> clients
  crud --> models
  models --> core
```

</details>
<!-- /diagram -->

This is the **intended** layering. The real import graph, with its upward edges and cycles, is generated: open the
**Layers** and **Modules** tabs of the [architecture viewer](../architecture/index.html), or see
[layers.md](../architecture/layers.md).

| Package | Responsibility | Main modules |
|---|---|---|
| `services/ingestion` | Load and refresh register data | `zefix_import`, `uid_import`, `collection` (legacy orchestration, still widely imported), `incremental_classify` |
| `services/registry` | Official publications and tenders, people and auditor graph | `shab_import`, `shab_archive_import`, `sogc_preprocessor`, `sogc_person_extractor`, `sogc_entity_resolver`, `simap_*` |
| `services/enrichment` | Find, crawl and verify company websites, then extract facts. Geocoding | `web_enrichment`, `crawler_http/playwright/external/sitemap`, `crawler_extract`, `website_status`, `geocoding_pipeline` |
| `services/ml` | Language detection, embeddings, NOGA classification, clustering, boilerplate | `noga`, `noga_pipeline`, `embeddings`, `cluster_pipeline`, `boilerplate_*` |
| `services/scoring` | Score formulas, config resolution, per-scope materialisation, LLM classification | `scoring`, `config_resolution`, `rescore_scope`, `claude_classify` |
| `services/billing` | Credit ledger, payments, tiers, renewals | `credits`, `payments`, `tiers`, `billing_renewal` |
| `services/jobs` | Queue mechanics and handler registry | `job_worker`, `job_handlers/*` |
| `services/notifications` | Email, saved-view alerts, activity log | `email`, `saved_view_alerts`, `activity` |
| `services/platform` | Shared infrastructure adapters | `s3_client`, `llm`, `providers`, `csv_export` |
