# Code reviews and design references

Deep dives and design docs written during reviews. The **Actual status** column reflects the code on 2026-10-15. Some
docs still carry an older status line in their own header, so trust this table over the header.

| Doc | Topic | Written | Header says | Actual status | Read it when |
|---|---|---|---|---|---|
| [web-pipeline-holistic-rework.md](web-pipeline-holistic-rework.md) | Search → identity → content → fit, as one 4-layer pipeline | 2026-07-24 | approved, not implemented | **Phases 1–4 done** (page inventory, structured extraction, evidence ledger, per-candidate identity verdict). Company-level verdict vocabulary and per-org fit still open | Changing anything in the crawler or website verdict. **Entry point for web work** |
| [scoring-multitenancy-rework.md](scoring-multitenancy-rework.md) | Per-org and per-user scores over global facts | 2026-07-17 | approved, not implemented | **Phases 1–4 done** (`company_score`, `org_company_ai`, config resolution, `rescore_scope`, overlay read cut-over). Phases 5–6 open: map/CSV filters, settings UI, dropping legacy columns | Touching scores, map, CSV export or tenancy |
| [web-identity-rework.md](web-identity-rework.md) | Split identity from content, evidence ledger | 2026-07-18 | approved, not implemented | **Superseded** by the holistic rework (folded in as layer B) | Only for the original reasoning |
| [job-system-deep-dive.md](job-system-deep-dive.md) | Job worker, claiming, recovery, handler registry | 2026-07-31 | rewritten, current | **Current.** Matches arc42 §6.1 and decisions 1–5 | Changing `job_worker`, `crud.job_run` or handlers |
| [billing-worldline-deep-dive.md](billing-worldline-deep-dive.md) | Worldline/Saferpay return and webhook handling | 2026-07-17 | updated 2026-07 (Stripe removed) | **Current.** `worldline_return` is still the top complexity hotspot | Any billing change. Read with `docs/payment-flows.md` |
| [company-filtering-deep-dive.md](company-filtering-deep-dive.md) | List filtering at 700k rows (`crud.company._apply_filters`) | 2026-07-15 | — | **Open.** `_apply_filters` is still cc 114 and changes often | Before refactoring filters or adding filter fields |
| [directory-and-uid-hygiene.md](directory-and-uid-hygiene.md) | Directory-domain status double duty, UID source hygiene | 2026-08-19 | planned, not implemented | **Planned** | Touching `directory_crawl_domains` or UID provenance |
| [related-entity-identity.md](related-entity-identity.md) | `RELATED_ENTITY` identity category for subsidiaries | 2026-08-19 | rejected | **Rejected (measured).** Kept as the record of why | Someone proposes a parent/subsidiary graph for website identity |
| [risk-map.md](risk-map.md) | Manual review risk map | 2026-07-31 | — | **Partly superseded** by the generated findings (`docs/arc42/generated/risks.md`) and arc42 §11. Check items there before re-reporting | Planning a review |

## Where review findings go now

- **Code-level findings** (upward imports, cycles, broken routes, pod drift, untested hotspots) are generated on every
  run: `docs/arc42/generated/risks.md` and the viewer's Findings tab.
- **Risks code analysis can't see** go in `docs/arc42/11-risks.md`.
- **Decisions** (including rejected options like `related-entity-identity.md`) get a row in `docs/arc42/09-decisions.md`.
- **New deep dives** go here. Add a row to this table with an honest status.
