# 1. Introduction and goals

## What Helvex does

Helvex is a B2B lead-intelligence platform for Swiss SMEs. It mirrors the entire Swiss commercial register (~700k
companies from Zefix and the UID register) and enriches every company with:
- official publications (SHAB/SOGC) and the people and auditors in them
- public tenders (SIMAP)
- the company's website, found by search, then crawled and parsed
- an industry classification (NOGA 2025)
- fit scores

Sales teams filter, map, score and export these companies. Each organisation keeps its own workflow state on top.

## Core requirements

| # | Requirement | Where it lives |
|---|---|---|
| R1 | Keep a complete, current copy of the Swiss register (bulk + nightly deltas) | `bulk`, `uid_import`, `shab_daily`, `simap_daily` jobs |
| R2 | Find and verify each company's website, and extract contacts, team and services | crawler pipeline ([§6.2](06-runtime.md#62-company-enrichment-pipeline)) |
| R3 | Classify every company into NOGA and score it per organisation | `reclassify_noga`, `claude_classify`, `rescore_scope` |
| R4 | Fast filtering, map and export over 700k rows | `crud.company`, `/companies`, `/map`, `csv_export` |
| R5 | Multi-tenant: orgs share master data but never see each other's workflow state or scores | `org_company_state`, `company_score`, `org_company_ai` ([§8](08-crosscutting.md)) |
| R6 | Usage-based billing with prepaid credits | Worldline/Saferpay, `org_credit_transactions` ([§6.3](06-runtime.md#63-credit-top-up)) |

## Quality goals

Ranked. Section [10](10-quality.md) turns them into scenarios.

| Priority | Goal | Why it matters here |
|---|---|---|
| 1 | **Data correctness** | Wrong website or NOGA attribution damages user trust more than a missing value |
| 2 | **Scale-safe batch processing** | Every job touches up to 700k rows on small nodes. No job may load all companies at once |
| 3 | **Operability by one person** | Self-hosted K3s, no SRE team. Jobs must be resumable, observable and self-healing |
| 4 | **Tenant isolation** | One org's enrichment or scoring must never change what another org sees |
| 5 | **Cost control** | Paid APIs (Serper, ScrapingDog, Anthropic) are metered and gated by credits and quotas |

## Stakeholders

| Role | Expectation |
|---|---|
| End users (sales and research at SMEs) | Find relevant companies quickly, trust the data, export it |
| Org admins | Manage members, credits, saved views and scoring config |
| Superadmin / operator (the developer) | Run imports and crawls, watch jobs, fix data, keep the cluster and backups healthy |
| Payment provider (Worldline) | Correct use of the Saferpay API |
