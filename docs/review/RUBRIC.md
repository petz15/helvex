# Documentation review rubric

Used by the `doc-review` skill and by human reviewers. The scores make rounds comparable, so keep the scale fixed.

## Who the docs are for

Score every document against these three readers. A section may serve one of them, but must say which.

| Reader | Needs |
|---|---|
| **New developer** (first week) | Where things are, how they connect, what not to break |
| **Reviewer** (code or architecture review) | Intended design, invariants, known debt, decisions and their alternatives |
| **Operator** (on call, deploys) | What runs where, how it fails, how to recover |

## Dimensions (score 1–5 each)

| Dimension | 5 means | 1 means |
|---|---|---|
| **Accuracy** | Every checkable claim matches the code, the Helm chart or git. Names in backticks exist | Claims contradict the code, or name things that don't exist |
| **Readability** | Plain sentences, mostly under 25 words. Purpose stated in the first two lines. Terms defined or in the glossary | Long nested sentences, undefined jargon, the reader has to guess the point |
| **Structure** | Lead with the summary, then the detail. Headings say what the section answers. Tables for lookup, prose for reasoning | Wall of text, headings that don't match their content, mixed levels |
| **Completeness** | Covers what its reader needs for this topic, with links for the rest. No "TODO" without an owner | Key parts of the topic missing, or dead ends |
| **Consistency** | Same names, numbers and terms as the other docs and the glossary. No contradictions between sections | The same thing is described differently in two places |
| **Diagrams** | Each diagram has one clear question it answers, a readable size, labels that match the text | Decorative, unreadable, or out of sync with the text |

**Overall = the lowest dimension score**, not the average. A document is only as useful as its weakest aspect.

## Findings

Each finding has an id, severity, dimension, location, problem and a concrete suggestion.

| Severity | Use for |
|---|---|
| **blocker** | Wrong claim that would mislead a reader into a bug or a bad decision |
| **major** | Missing or confusing content that a reader of this doc's audience will trip over |
| **minor** | Wording, formatting, small inconsistencies |
| **nit** | Taste. The fixer may ignore these without a reason |

Rules for reviewers:
- **Verify, don't guess.** Every accuracy finding cites what you checked: a file and line, a grep, a codegraph query.
- **Suggest the fix,** not just the problem. Give replacement text where possible.
- **Don't re-report** what `docs/REVIEW_GUIDE.md` §4 lists as known and accepted.
- **Challenge, don't polish.** Ask "would the reader be misled or stuck here?" before raising wording issues.

## Finding file format

`docs/review/findings/<YYYY-MM-DD>-<doc-slug>.md`:

```markdown
# Review: <doc path> (round N, <date>)

| Accuracy | Readability | Structure | Completeness | Consistency | Diagrams | Overall |
|---|---|---|---|---|---|---|
| 4 | 3 | 4 | 4 | 5 | 4 | 3 |

## Findings

### F1 · major · readability · §"Jobs" table
**Problem:** …
**Evidence:** … (for accuracy: what was checked)
**Suggestion:** …
**Status:** open        <!-- doc-fix sets: fixed | rejected: <reason> | deferred: <reason> -->
```
