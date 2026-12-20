# Documentation review log

One row per review round per document. Scores (1–5) come from `doc-review` only. The author never scores their own
fixes. Overall = the lowest dimension. Lint = issue count from `python scripts/doc_lint.py <doc>` at review time.

Process: [README](README.md). Rubric: [RUBRIC.md](RUBRIC.md).

| Doc | Round | Date | Acc | Read | Struct | Compl | Cons | Diag | Overall | Lint | Open findings | Findings file | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| docs/REVIEW_GUIDE.md | 1 | 2026-10-17 | 4 | 4 | 4 | 3 | 3 | 5 | 3 | 4 | 0 | [2026-10-17-review-guide.md](findings/2026-10-17-review-guide.md) | fixed (10/10) |
| docs/REVIEW_GUIDE.md | 2 | 2026-10-17 | 4 | 5 | 5 | 5 | 5 | 5 | 4 | 0 | 0 | [2026-10-17-review-guide-r2.md](findings/2026-10-17-review-guide-r2.md) | fixed (2/2) |
| docs/REVIEW_GUIDE.md | 3 | 2026-10-17 | 5 | 4 | 5 | 4 | 5 | 5 | 4 | 0 | 0 | [2026-10-17-review-guide-r3.md](findings/2026-10-17-review-guide-r3.md) | fixed (2/2). **Done**: overall ≥ 4 in rounds 2 and 3, no blocker/major open |
| docs/arc42/05b-web-enrichment.md | 1 | 2026-10-17 | 2 | 4 | 4 | 3 | 3 | 3 | 2 | 4 | 0 | [2026-10-17-05b-web-enrichment.md](findings/2026-10-17-05b-web-enrichment.md) | fixed (15/15) |
| docs/arc42/05f-platform-api.md | 1 | 2026-10-17 | 2 | 3 | 3 | 3 | 3 | 2 | 2 | 5 | 0 | [2026-10-17-05f-platform-api.md](findings/2026-10-17-05f-platform-api.md) | fixed (15/15) |
| docs/arc42/06-runtime.md | 1 | 2026-10-17 | 2 | 4 | 4 | 3 | 3 | 3 | 2 | 0 | 0 | [2026-10-17-06-runtime.md](findings/2026-10-17-06-runtime.md) | fixed (15/15) |
| docs/arc42/06-runtime.md | 2 | 2026-10-17 | 3 | 4 | 4 | 4 | 4 | 4 | 3 | 0 | 0 | [2026-10-17-06-runtime-r2.md](findings/2026-10-17-06-runtime-r2.md) | fixed (8/8), awaiting round 3 |
| docs/arc42/05f-platform-api.md | 2 | 2026-10-17 | 3 | 4 | 4 | 3 | 3 | 4 | 3 | 0 | 0 | [2026-10-17-05f-platform-api-r2.md](findings/2026-10-17-05f-platform-api-r2.md) | fixed (7/7), awaiting round 3 |
| docs/arc42/05b-web-enrichment.md | 2 | 2026-10-17 | 3 | 4 | 5 | 4 | 3 | 3 | 3 | 0 | 0 | [2026-10-17-05b-web-enrichment-r2.md](findings/2026-10-17-05b-web-enrichment-r2.md) | fixed (11/11), awaiting round 3 |
| docs/arc42/05f-platform-api.md | 3 | 2026-10-18 | 3 | 4 | 4 | 4 | 3 | 5 | 3 | 0 | 6 | [2026-10-18-05f-platform-api-r3.md](findings/2026-10-18-05f-platform-api-r3.md) | open (1 blocker, 1 major). R2 fixes: 6 confirmed, 1 wanting (F2) |
| docs/arc42/05b-web-enrichment.md | 3 | 2026-10-18 | 3 | 4 | 5 | 4 | 4 | 4 | 3 | 0 | 9 | [2026-10-18-05b-web-enrichment-r3.md](findings/2026-10-18-05b-web-enrichment-r3.md) | open (2 major). R2 fixes: 10 confirmed, 1 wanting (F2) |
| docs/arc42/06-runtime.md | 3 | 2026-10-18 | 4 | 4 | 4 | 3 | 4 | 4 | 3 | 0 | 8 | [2026-10-18-06-runtime-r3.md](findings/2026-10-18-06-runtime-r3.md) | open (1 major, 3 minor, 4 nit). R2 fixes: 8 confirmed, 0 wanting |
