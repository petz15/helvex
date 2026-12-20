# 5.6 Scoring, AI and tenancy overlays

Turns global facts into per-organisation opinions: scores, AI classification and workflow state.

<!-- diagram: 05d-scoring-tenancy-1 -->
![5.6 Scoring, AI and tenancy overlays](img/05d-scoring-tenancy-1.svg)

<details><summary>Diagram source (Mermaid)</summary>

```mermaid
flowchart TB
  subgraph cfg["Config resolution (config_resolution)"]
    as[("app_settings")] --> os[("org_settings")] --> uos[("user_org_settings")]
  end

  subgraph calc["Score calculation"]
    sc["scoring<br/>flex · web match · combined"]
    rs["rescore_scope<br/>materialise per scope"]
  end

  subgraph llm["LLM classification"]
    cc["claude_classify<br/>batch prompt + directory/web text"]
    cl["scoring.claude<br/>immediate + Batch API"]
    pl["platform.llm<br/>provider dispatch per key"]
    pv["providers: claude · openai ·<br/>gemini · deepseek · groq"]
  end

  facts[("companies · company_web_extract ·<br/>company_search_results")]
  t_cs[("company_score<br/>(org, user?, company)")]
  t_ai[("org_company_ai")]
  t_ocs[("org_company_state")]
  t_ucs[("user_company_state")]

  cfg --> rs
  facts --> sc --> rs --> t_cs
  facts --> cc --> cl & pl
  pl --> pv
  cc --> t_ai
  t_ai --> rs
```

</details>
<!-- /diagram -->

## Modules

| Module | Role |
|---|---|
| `scoring.scoring` | Score formulas: `compute_flex_score`, `score_result` (search-result match), combined weighting |
| `config_resolution` | AppSetting → OrgSetting → UserOrgSetting resolution of all `scoring_*` keys |
| `rescore_scope` | Chunked two-pass materialisation of `company_score` |
| `claude_classify`, `scoring.claude` | Prompt assembly, immediate and Batch API calls to Anthropic |
| `platform.llm` | Provider dispatch: the model is chosen per API key (`docs/MULTI_LLM_ARCHITECTURE.md`) |
| `providers.claude`, `providers.openai`, `providers.gemini`, `providers.deepseek`, `providers.groq` | Thin provider wrappers. OpenAI and Gemini also support batch calls |
| `job_handlers/claude.py`, `job_handlers/rescore.py` | Job entry points for `claude_classify` and `rescore_scope` |

## Scores

| Score | Inputs | Stored in |
|---|---|---|
| flex | Zefix facts only (legal form, age, purpose, capital…), no API cost | `company_score` (legacy: `companies.flex_score`) |
| web | Search-result match against name, location and purpose (`score_result`). Being replaced by the website verdict (§5.4) | `company_score` (copied from global) |
| AI | LLM classification with an org-level prompt | `org_company_ai.ai_score` (+ `ai_data` JSONB) |
| combined | Weighted mix with org- or user-configurable weights | `company_score` |

## Jobs

| Job type | What it does |
|---|---|
| `recalculate_scores` | Recompute flex and combined scores in batches |
| `claude_classify` | LLM classification. The Batch API path raises `JobWaitingExternalSignal` → `waiting_external`, and `_llm_poll_loop` completes it |
| `rescore_scope` | Materialise `company_score` for one `(org, user?)` scope, in two chunked passes. Has a special dedup key per user |

## Overlay tables (house standard)

| Table | Key | Holds |
|---|---|---|
| `org_company_state` | org, company | Review status, tags, contact info shared within an org (`crud.org_company_state`, `workspace.company_state`) |
| `user_company_state` | user, company | Private per-user state (`crud.user_company_state`). Being retired in favour of org-level AI |
| `company_score` | org, user?, company | Materialised scores (`crud.company_score`) |
| `org_company_ai` | org, company | AI results (`crud.org_company_ai`) |
| `org_settings`, `user_org_settings` | org / user+org | Config overrides (`crud.app_setting`, `crud.user_org_setting`) |

## Status of the rework

Phases 1–4 are done (tables, config resolution, `rescore_scope`, read cut-over in the company overlay). Still pending:
- `routes.map` and `csv_export` filter on legacy columns.
- List filters and sorting still use `companies` columns.
- The settings UI for scoring config doesn't exist yet.
- Legacy columns haven't been dropped.

See `docs/code-review/scoring-multitenancy-rework.md`.
