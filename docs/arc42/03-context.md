# 3. Context and scope

C4 level 1: who and what Helvex talks to.

<!-- diagram: 03-context-1 -->
![3. Context and scope](img/03-context-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart LR
  user(["Sales / research user<br/>(browser)"])
  admin(["Operator / superadmin"])

  subgraph helvex["Helvex"]
    sys["Helvex platform<br/>search · enrich · score · export"]
  end

  subgraph registers["Swiss public registers"]
    zefix["Zefix REST<br/>commercial register"]
    uid["UID register<br/>SOAP V5"]
    shab["SHAB / SOGC<br/>official gazette"]
    simap["SIMAP<br/>public tenders"]
  end

  subgraph web["Web discovery"]
    serper["Serper.dev<br/>Google search"]
    sdog["ScrapingDog<br/>search + paid scrape"]
    sites["Company websites<br/>(~210k)"]
  end

  subgraph ai["AI providers"]
    anth["Anthropic Claude<br/>(Batch API)"]
    other["OpenAI · Gemini ·<br/>DeepSeek · Groq"]
  end

  subgraph biz["Business services"]
    wl["Worldline / Saferpay<br/>payments"]
    smtp["SMTP<br/>transactional mail"]
    oauth["Google · LinkedIn<br/>OAuth sign-in"]
  end

  s3[("Hetzner Object Storage<br/>S3: crawl HTML, exports,<br/>models, DB backups")]

  user -->|HTTPS| sys
  admin -->|HTTPS admin UI| sys
  sys -->|bulk + detail import| zefix
  sys -->|gap import| uid
  sys -->|daily + archive| shab
  sys -->|daily + archive| simap
  sys -->|find website candidates| serper
  sys -->|fallback search, paid crawl| sdog
  sys -->|crawl impressum, about, team| sites
  sys -->|classify + score| anth
  sys -.->|optional per key| other
  sys -->|top-ups, subscriptions| wl
  wl -.->|return / notify| sys
  sys -->|verification, alerts, job mail| smtp
  sys -->|login| oauth
  sys <-->|read / write| s3
```

</details>
<!-- /diagram -->

## External interfaces

| Partner | Direction | Protocol | Client in code | Notes |
|---|---|---|---|---|
| Zefix | out | REST/JSON | `app/clients/zefix_client.py` | Canton-by-canton bulk, per-company detail |
| UID register | out | SOAP | `app/clients/uid_client.py` | Fills companies Zefix lacks; strict rate limits |
| SHAB / SOGC | out | REST + PDF archive | `app/clients/shab_client.py`, `shab_archive_client.py` | Feeds publications, changes, persons, auditors |
| SIMAP | out | REST | `app/clients/simap_client.py`, `simap_archive_client.py` | Tender awards → `simap_awards` |
| Serper / ScrapingDog search | out | REST | `google_search_client.py`, `scrapingdog_search_client.py` | Daily quota, circuit breaker |
| Company websites | out | HTTP(S) via httpx → curl_cffi → Playwright → ScrapingDog | `app/services/enrichment/crawler_*` | SSRF guard, bounded decompression |
| Anthropic and others | out | REST, Batch API | `app/services/scoring/claude*.py` | Batch jobs wait in `waiting_external` |
| Worldline / Saferpay | out + return redirect | REST | `app/api/routes/billing/*` | See [§6.3](06-runtime.md#63-credit-top-up) |
| SMTP | out | SMTP/TLS | `app/services/notifications/email.py` | |
| Google / LinkedIn | out | OAuth 2 | `app/api/routes/auth.py` | |
| Hetzner S3 | out | S3 API | `app/services/platform/s3_client.py` | Buckets: crawl, exports, models, backups |

Out of scope: no CRM sync, no outbound email campaigns, and no public API for third parties yet (planned, see ROADMAP).
