# Documentation review process

A repeatable loop to raise the quality and readability of `docs/arc42/`, `docs/REVIEW_GUIDE.md` and the generated
views. The reviewer and the author are always different contexts, so the author's knowledge of what they *meant*
can't cover up what the page actually says.

```
 ┌──────────── review (fresh context) ─────────────┐      ┌──────────── fix (working chat) ────────────┐
 │ /doc-review <doc>                                │      │ /doc-fix <findings file>                   │
 │  lint → verify claims vs code → read as 3        │ ───▶ │  triage: fixed / rejected / deferred      │
 │  readers → consistency → challenge → score       │      │  edit → render diagrams → gates           │
 │  writes docs/review/findings/<date>-<doc>.md     │      │  updates LOG (status only, no self-scores)│
 └──────────────────────────────────────────────────┘      └────────────────────────────────────────────┘
                     ▲                                                          │
                     └──────────────── next round re-scores ────────────────────┘
```

## Pieces

| Piece | What it does |
|---|---|
| [RUBRIC.md](RUBRIC.md) | Three readers, six dimensions scored 1–5, severity scale, findings format |
| `scripts/doc_lint.py` | Mechanical first pass: code names that don't exist, long sentences, undefined terms, sections without a lead sentence |
| `/doc-review` (`.claude/skills/doc-review`) | Reviewer: verifies, scores, writes a findings file. Never edits the doc |
| `/doc-fix` (`.claude/skills/doc-fix`) | Author: triages and applies findings, re-runs gates, updates the log |
| `doc-reviewer` agent (`.claude/agents`) | Same reviewer as a subagent, for parallel reviews from one chat |
| [LOG.md](LOG.md) | Scores per doc per round. The quality trend lives here |
| `tests/test_architecture_guards.py` | Hard gates: arc42 names all code, links resolve, frontend routes exist |

## How to run a round

**Option A: two chats (recommended for deep reviews).**
1. Chat 2 (fresh, or after `/clear`): `/doc-review docs/arc42/05b-web-enrichment.md`
2. Chat 1 (working chat): `/doc-fix docs/review/findings/<date>-05b-web-enrichment.md`
3. Repeat step 1 on the same doc for round 2. It re-scores, so you see whether the fix helped.

**Option B: one chat, parallel reviewers.** In the working chat: *"Spawn a doc-reviewer agent for each of 05a, 05b
and 06-runtime"*. Each agent starts with a clean context. Then run `/doc-fix` on each findings file. This is faster,
but you review the fixes in the same chat that made them.

**Option C: one chat, sequential.** `/doc-review` then `/doc-fix` in the same chat. This is the cheapest, but the
weakest: the reviewer has seen the author's reasoning. Use it only for small follow-up rounds.

## Order of review

Start where errors cost the most and readers arrive first:

1. `docs/REVIEW_GUIDE.md`: the entry point for every reviewer
2. `06-runtime.md`, `05f-platform-api.md`: job system invariants
3. `05b-web-enrichment.md`, `05d-scoring-tenancy.md`: most complex domains, most churn
4. `03-context.md`, `05-building-blocks.md`, `07-deployment.md`: the overview diagrams
5. The remaining §5.x chapters, then 08–12, then 01–02 and 04

## When a doc is done

- Overall ≥ 4 in two consecutive rounds, and no open blocker or major findings.
- After that, it's reviewed again only when the code it describes changes. `generated/coverage.md` and the guards
  show when new code appears.

## Tips for useful rounds

- One doc per review keeps findings concrete. Whole-folder reviews produce vague advice.
- Ask for a **challenge-only round** now and then: *"/doc-review 08-crosscutting.md, focus only on what's wrong or
  missing, skip wording"*.
- When `doc-fix` rejects a finding, the reason stays in the findings file, so the next reviewer sees why and doesn't
  re-raise it.
- Improve the tools too: lint false positives go under "Tooling notes" in findings, then get fixed in
  `scripts/doc_lint.py`.
