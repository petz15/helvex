# 5.9 Frontend (Next.js)

`frontend/src` is a Next.js App Router application with locale-prefixed routes (`/[locale]/…`, DE/FR/IT/EN).
Server components fetch from `FASTAPI_URL` directly. Browser code calls same-origin `/api/v1/*`, which `next.config.ts`
rewrites to FastAPI. Almost all browser calls go through typed helpers in `src/lib/api.ts`.

<!-- diagram: 05g-frontend-1 -->
![5.9 Frontend (Next.js)](img/05g-frontend-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart LR
  subgraph public["Public"]
    land["landing · demo ·<br/>impressum · agb · datenschutz"]
    authp["login · register ·<br/>verify-email · reset"]
  end
  subgraph appz["/app (signed in)"]
    work["dashboard · companies ·<br/>companies/[id] · map · search"]
    intel["explorer · categories · noga ·<br/>people · simap"]
    acct["account · org · organizations ·<br/>settings · billing · pricing"]
    ops["collection · jobs · pipeline"]
    adm["admin/* (superadmin)"]
  end
  api["src/lib/api.ts<br/>typed fetch helpers"]
  be["FastAPI /api/v1"]
  public & appz --> api --> be
```

</details>
<!-- /diagram -->

## Page groups

| Group | Pages | Main backend routers |
|---|---|---|
| Lead work | `/app/dashboard`, `/app/companies`, `/app/companies/[id]`, `/app/map`, `/app/search` | `companies.*`, `routes.map`, `routes.search`, `routes.views`, `routes.notes` |
| Market intelligence | `/app/explorer`, `/app/categories`, `/app/noga`, `/app/people`, `/app/people/[id]`, `/app/simap` | `companies.analytics`, `companies.search`, `routes.persons`, `routes.simap` |
| Account and org | `/app/account`, `/app/org`, `/app/organizations`, `/app/settings`, `/app/addresses` | `routes.auth`, `routes.orgs`, `workspace.*`, `routes.invites` |
| Billing | `/app/billing`, `/app/pricing`, `/app/payment`, `/app/dev/billing` | `billing.*` |
| Operations | `/app/collection`, `/app/jobs`, `/app/pipeline` | `routes.jobs` |
| Superadmin | `/app/admin`, `/app/admin/activity`, `/app/admin/analytics`, `/app/admin/api-keys`, `/app/admin/billing`, `/app/admin/clusters`, `/app/admin/crawler`, `/app/admin/credits`, `/app/admin/errors`, `/app/admin/orgs`, `/app/admin/users` | `routes.admin`, `admin.api_keys`, `routes.clusters`, `routes.ops_settings` |
| Public | `/`, `/demo`, `/demo/company`, `/login`, `/register`, `/verify-email`, `/forgot-password`, `/reset-password`, `/confirm-email-change`, `/accept-invite`, `/impressum`, `/agb`, `/datenschutz` | `routes.auth`, `companies.search` (demo) |

The exact page → endpoint mapping, including calls made through `api.ts`, is generated:
**[generated/frontend.md](generated/frontend.md)**.

## Shared components

`queue-export-button` queues a CSV export from the dashboard, explorer and categories pages.

`website-panel` (website identity and crawl coverage), `simap-panel`, `sogc-history`, `board-panel`,
`corporate-shareholders-panel`, `guided-wizard` (guided search), `nav-bar`, `notification-provider`,
`auth-error-provider`, the cookie consent components, `map-turnstile-gate`, `plan-comparison-table`, and `ui/` primitives.
