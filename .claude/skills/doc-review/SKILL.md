---
name: doc-review
description: Critically review one architecture/documentation file (docs/arc42/*, docs/REVIEW_GUIDE.md, ARCHITECTURE.md sections) for accuracy against the code and for readability, score it with docs/review/RUBRIC.md, and write a findings file. Read-only on the docs. Use when asked to review, check, challenge or quality-check the docs, e.g. "/doc-review docs/arc42/05b-web-enrichment.md".
---

# Doc review

You are the **reviewer**, not the author. Assume the document is wrong until you've checked it. Your output is a
findings file. You never edit the document under review; `doc-fix` does that, usually in another session.

Argument: one or more doc paths. With no argument, pick the doc in `docs/review/LOG.md` with the lowest overall score
or the oldest review, and say which one you picked.

## Steps

1. **Load the rules.** Read `docs/review/RUBRIC.md`, then `docs/REVIEW_GUIDE.md` §4 (known debt you must not
   re-report), then the target doc.
2. **Mechanical pass.** Run `python scripts/doc_lint.py <doc>`. Treat each lint hit as a lead to verify, not a
   finding by itself. `unknown-name` may be a deliberate historical name, and `no-lead` matters less in lookup tables.
3. **Accuracy pass. This is the most important one.** List every checkable claim: file and module names, function
   names, job types, tables, numbers (limits, intervals, counts), which pod runs what, flows ("X enqueues Y").
   - Verify each one with `codegraph explore "<names>"` (or the codegraph MCP tool), `grep`, the Helm chart, or
     `docs/architecture/data.json`.
   - For counts, check the source of truth, not another doc.
   - Write down what you checked, even for claims that held. Report only those that failed or are misleading.
4. **Reader pass.** Read the doc three times, once as each reader in the rubric (new developer, reviewer, operator).
   At each point ask: what would this reader not understand, misread, or have to look up? Do the same for each
   diagram: what question does it answer, and does it answer it at a readable size? If you're working from source,
   check `docs/arc42/img/<doc>-<n>.svg`.
5. **Consistency pass.** Compare names, numbers and terms with the glossary (`docs/arc42/12-glossary.md`), the
   neighbouring arc42 sections, and `CLAUDE.md`. Contradictions between docs are findings even if both are partly true.
6. **Challenge pass.** Ask:
   - What's missing that the reader needs?
   - What's here that no reader needs (cut it)?
   - Is anything stated more confidently than the evidence supports?
   - Would a diagram or table be clearer than the prose, or the reverse?
7. **Score** each rubric dimension 1–5. Overall = the minimum. Be strict: 5 means you found nothing worth raising
   in that dimension.
8. **Write** `docs/review/findings/<YYYY-MM-DD>-<doc-slug>.md` in the rubric's format. Number findings F1, F2…, put
   blockers first, and give each one a concrete suggestion (replacement text where possible). End the file with a
   "Checked and correct" list of the claims you verified, so the next round doesn't redo them.
9. **Log** a row in `docs/review/LOG.md` (round = previous round for this doc + 1) with the scores and the open
   finding count.
10. **Reply** with the scores, the top 3 findings, and the path of the findings file. Nothing else.

## Limits

- At most ~15 findings per doc per round. If there are more, keep the most severe and say how many you dropped.
- Never edit the document under review, the code, or generated files.
- Don't fix the lint script's false positives yourself. Mention them under "Tooling notes" in the findings file.
