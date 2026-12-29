# Refactor session prompts

Use one template per session. Rules live in `CLAUDE.md` → "Refactor tasks".

## A. Find what to delete (read-only)
```
Task: Produce a deletion-candidate list for <area: job types | frontend pages | settings | services/X>.
Read-only — do not edit any code.
For each candidate give: name, location, references (who calls it), evidence it is unused,
estimated lines removed, risk (low/med/high). Output as a table in docs/refactor/candidates-<area>.md.
I will mark each row keep/delete.
```

## B. Execute deletions
```
Task: Delete the items marked "delete" in docs/refactor/candidates-<area>.md.
Follow the Deletions rules in CLAUDE.md. Delete nothing else.
After each item: grep for its identifiers, run pytest. Report lines removed.
```

## C. Add a safety-net test
```
Task: Add behavior-snapshot tests for <flow: job claiming | scoring | credit charging | import upsert | company list/export>.
Test observable outputs (return values, DB rows, HTTP responses), not internal calls,
so the tests survive refactoring. Do not change production code. If you find a bug, report it, don't fix it.
```

## D. Restructure one hotspot
```
Task: Refactor <file> with no behavior change.
Target: <e.g. "move business logic from routes into app/services/jobs/; each route ≤ 40 lines"
        or "split into fetch / extract / persist / orchestrate modules, each ≤ 400 lines">.
Steps: 1) run pytest, record baseline  2) propose the split (new file names + what goes where)
and WAIT for my OK  3) implement  4) run pytest  5) report.
Keep public names/signatures other modules import, or update all callers in the same change.
```

## E. Rebuild a module next to the old one
```
Task: Build a simplified replacement for <module> alongside the old one.
The new version lives in <path>, is switched on by setting <name> (default off), and
must produce the same results on <test cases>. Do not modify or delete the old module yet.
First write a 1-page design (what it does, what it deliberately drops, data it reads/writes)
and WAIT for my OK.
```
