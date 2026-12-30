# Frontend rules

Next.js app; reference arc42 §5g and ARCHITECTURE.md §10, §19, §20.

- **Done means** `npx tsc --noEmit && npm run lint && npm run build` pass (CI runs the same three). The check `test-copy` then opens the main pages in a browser; add a check with a picture for what you change ([e2e/README.md](../e2e/README.md)).
- **API shapes are a contract.** Backend routes and frontend calls must match; `tests/test_architecture_guards.py` checks API↔frontend. Never change a response shape on one side only.
- **Jobs in the UI:** every job type needs a trigger, a status indicator and progress display, plus its entry in the job catalog in `src/app/[locale]/app/collection/collection-client.tsx`. Progress comes from the SSE stream (`jobs-client.tsx` ↔ `app/api/routes/jobs.py`) reading `job_runs`; never poll other endpoints for it.
- **New pages** must be named in arc42 §5g, or the architecture guard fails.
- Ask before UX decisions the task does not specify (layout, wording, new navigation entries).
