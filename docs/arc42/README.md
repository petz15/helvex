# Helvex architecture (arc42)

Reviewers: start with [../REVIEW_GUIDE.md](../REVIEW_GUIDE.md).

Explains the system top-down: what it is for, what it talks to, how it is deployed, and why it is built this way.
The [architecture viewer](../architecture/index.html) shows the same documentation in its **Guide** tab, next to the
code-level facts.

| § | Section | Kind |
|---|---|---|
| 1 | [Introduction and goals](01-introduction-goals.md) | written |
| 2 | [Constraints](02-constraints.md) | written |
| 3 | [Context and scope](03-context.md): C4 L1 | written |
| 4 | [Solution strategy](04-solution-strategy.md) | written |
| 5 | [Building blocks](05-building-blocks.md): C4 L2 + L3 | written; real import graph generated |
| 5.3 | [Register data](05a-register-data.md): Zefix, UID, SHAB/SOGC, SIMAP | written |
| 5.4 | [Web enrichment](05b-web-enrichment.md): search, crawl, extract, verify | written |
| 5.5 | [ML and classification](05c-ml-classification.md): language, embeddings, NOGA, clusters | written |
| 5.6 | [Scoring, AI and tenancy](05d-scoring-tenancy.md) | written |
| 5.7 | [Accounts, billing, notifications](05e-accounts-billing.md) | written |
| 5.8 | [Platform](05f-platform-api.md): HTTP API, job runtime, storage, operations | written |
| 5.9 | [Frontend](05g-frontend.md) + [page → API map](generated/frontend.md) | written + **generated** |
| 6 | [Runtime](06-runtime.md): job lifecycle, enrichment pipeline, top-up, schedules | written |
| 7 | [Deployment](07-deployment.md) + [pods and job routing](generated/deployment.md) | written + **generated** |
| 8 | [Cross-cutting concepts](08-crosscutting.md) | written |
| 9 | [Decisions](09-decisions.md) | written; append new ADRs |
| 10 | [Quality](10-quality.md) | written |
| 11 | [Risks](11-risks.md) + [code-level findings](generated/risks.md) | written + **generated** |
| 12 | [Glossary](12-glossary.md) | written |

## Keeping it current

- [generated/coverage.md](generated/coverage.md) measures how much of the code the written sections name: modules,
  job types, tables and frontend pages. Anything new shows up there as "not yet documented". Keep it at 100 %.
- `python scripts/render_diagrams.py` (dev only, needs `pip install playwright && playwright install chromium`)
  renders every Mermaid block to `img/*.svg` and puts the image above a collapsible source block, so diagrams show
  in plain VS Code and any Markdown preview. Edit the source inside the block and rerun. The script is idempotent.
- `python scripts/gen_arch_docs.py` regenerates `generated/` and the viewer. Never edit `generated/` by hand.
- The written sections describe things that change rarely (context, containers, flows, decisions). Update them in the
  same change as the code that alters them, and add an ADR row to §9 for any non-obvious design choice.
- Diagrams are Mermaid and render on GitHub, in VS Code and in the viewer.
- Quality reviews run in rounds: `/doc-review <doc>` in a fresh chat, then `/doc-fix <findings>`. Scores per round
  are in [../review/LOG.md](../review/LOG.md). Process: [../review/README.md](../review/README.md).
