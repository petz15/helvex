# Review: docs/REVIEW_GUIDE.md (round 3, 2026-10-17)

| Accuracy | Readability | Structure | Completeness | Consistency | Diagrams | Overall |
|---|---|---|---|---|---|---|
| 5 | 4 | 5 | 4 | 5 | 5 | 4 |

Both round-2 findings are fixed. Lint shows 0 issues.

**Reviewer correction to round 2 F1:** that finding claimed "no edge comes from `tests`". That was wrong: `data.json` modules carry a `tests` list. The fixer's correction is accepted. The real problem was the generator's title "Unused shim", and that is now fixed.

## Findings

### F1 · minor · completeness · §4 shim row, "Decision" cell
**Problem:** "**Remove** `geocoding_client` now" is an action item, not accepted debt. Nothing blocks it, and no owner or ticket is named. The rubric asks for no TODO without an owner. Left in a "don't re-report" table, it can stay open indefinitely, because reviewers are told not to raise it.
**Evidence:** `data.json` module `app.api.geocoding_client`: `fan_in: 0`, `tests: []`. The finding detail reads "Nothing in app/ or tests/ imports it. Safe to delete." No importer under `app/`, `tests/` or `scripts/` (grep).
**Suggestion:** Delete the shim in the next touching PR and drop it from the row. If it has to wait, name an owner: "**Remove** the three test-imported shims once their tests are repointed to `app.clients` (owner: …)". Don't list `geocoding_client` as accepted debt.
**Status:** fixed (doc) + deferred (code): `geocoding_client` removed from the accepted-debt table. Deleting it is a code change, so it is recorded as a ready cleanup in arc42 §11 R10, with a trigger (next PR touching `app/api/` or `app/clients/`) instead of a named owner, since this is a single-maintainer repo. The §4 row now points to R10

### F2 · minor · readability · §4 shim row, "Item" cell
**Problem:** The Item cell is four sentences (the row is about 380 characters), by far the densest cell in the table. It repeats the per-shim test list that Viewer → Findings and arc42 §5.8 already hold, so there are three copies to keep in sync.
**Evidence:** `docs/REVIEW_GUIDE.md:69`. `docs/arc42/05f-platform-api.md:75` has the same list. The viewer shim findings name the importing tests per shim.
**Suggestion:** Item: "`app/api/*_client.py` shims: no app importers, some still imported by tests (Viewer → Findings lists which)". Keep the test names only in arc42 §5.8.
**Status:** fixed: the Item cell now uses the suggested wording. Per-test names are kept only in arc42 §5.8

## Checked and correct

Round 3 (new or changed claims):
- "No app code imports them": no `app.api.*_client` import under `app/` or `scripts/` (grep). The viewer has `fan_in: 0` for all four.
- `geocoding_client` is unused everywhere: `tests: []`. `tests/test_geocoding_client.py` imports `app.clients.geocoding_client`, not the shim.
- The test importers match `data.json`: `google_search_client` ← `test_google_search_client`, `shab_client` ← `test_shab_import_regressions`, `zefix_client` ← `test_shab_import_regressions`, `test_zefix_client`.
- "Viewer → Findings names the tests per shim": the 4 findings titled "Shim `X` has no app importer" list the tests in their detail.
- arc42 §5.8 is `05f-platform-api.md` ("# 5.8 Platform…"), and its shim row at line 75 is consistent with §4.
- The §4 lead is now wrapped over 2 lines.

Carried from rounds 1–2 (unchanged, not re-checked): everything else in §1–§6.

## Also fixed

- `docs/arc42/11-risks.md`: new R10 "Ready cleanups".
- Tooling note acted on: `scripts/doc_lint.py` has a new `long-cell` check (>200 chars). It flagged I2 and I7 in this doc, and both are tightened (now 167 and 188 chars). Repo-wide it finds 6 long cells; the other 4 are left for those docs' rounds.

## Gates (doc-fix)

`gen_arch_docs.py` ok · `tests/test_architecture_guards.py` 3 passed · lint `REVIEW_GUIDE.md` 0 → 0 (with the new check); `11-risks.md` 0.

## Tooling notes

- Table rows run up to 380 characters. `doc_lint.py` has no check for over-long table cells, so it didn't flag the length.
