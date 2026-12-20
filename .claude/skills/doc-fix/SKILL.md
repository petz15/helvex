---
name: doc-fix
description: Apply a documentation review's findings file (docs/review/findings/*.md) - triage each finding (fix, reject with reason, or defer), edit the docs, re-render diagrams, re-run the doc guards, and update the review log. Use after /doc-review, e.g. "/doc-fix docs/review/findings/2026-10-17-05b-web-enrichment.md".
---

# Doc fix

You are the **author** responding to a review. Argument: a findings file. With no argument, use the newest file in
`docs/review/findings/` that still has `Status: open` findings.

## Steps

1. Read the findings file, `docs/review/RUBRIC.md`, and the target doc.
2. **Triage every finding** before editing anything. Set its `Status:` line to one of:
   - `fixed`: you will apply it (possibly in a better form than suggested; say how)
   - `rejected: <reason>`: the finding is wrong. For accuracy findings, show the evidence (file:line, query output).
   - `deferred: <reason>`: right, but it needs a code change, a product decision, or another doc. Add it to
     `docs/arc42/11-risks.md` or `docs/REVIEW_GUIDE.md` §4 if it's real debt.

   Verify an accuracy finding yourself before accepting it. Reviewers can be wrong too.
3. **Edit** the doc. Writing rules:
   - Lead each section with one sentence saying what it answers.
   - Keep sentences short, in active voice, using the glossary's terms.
   - Use tables for lookup and prose for reasoning.
   - No new jargon without a glossary entry.
4. If a Mermaid block changed: `python scripts/render_diagrams.py` (needs Playwright; if it's unavailable, say so and
   leave the stale SVG noted in the findings file).
5. **Run the gates:**
   - `python scripts/gen_arch_docs.py`
   - `pytest tests/test_architecture_guards.py -q` (arc42 coverage, links, routes)
   - `python scripts/doc_lint.py <doc>`: the lint count for the doc must not go up.
6. Update the doc's row in `docs/review/LOG.md`: open findings remaining, and `fixed` in the status column.
   Don't re-score your own work. Scores come only from the next `doc-review` round.
7. If a finding revealed a pattern that affects other docs (e.g. a wrong number repeated elsewhere), grep for it and
   fix all copies. List them in the findings file under "Also fixed".
8. **Reply** with a table of findings → status, the files changed, and the gate results.

## Don't

- Don't change code to make a doc true. Defer it instead; code changes are a separate decision.
- Don't edit `docs/arc42/generated/*` or `docs/architecture/*`. They're regenerated.
- Don't commit.
