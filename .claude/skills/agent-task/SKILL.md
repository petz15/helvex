---
name: agent-task
description: Run one autonomous Helvex task end to end - read the GitHub issue or prompt, branch agent/<task>, baseline tests, implement, pass the definition of done, open a PR with the template. Use in cloud sessions, scheduled tasks, headless runs or agent worktrees, e.g. "/agent-task #123" or "/agent-task <prompt from docs/refactor/PROMPTS.md>".
---

# Agent task

Argument: an issue number (`#123`) or a task prompt. One task per run.

1. **Read the task.** Issue: `gh issue view <n>`. It needs goal, acceptance criteria and scope; if one is missing or ambiguous, comment the question on the issue and stop.
2. **Branch.** From an up-to-date `prod_init`, the trunk (`main` is stale): `git fetch origin && git switch -c agent/<issue-number>-<short-slug> origin/prod_init`. Never commit to `main` or `prod_init` directly.
3. **Baseline.** `python -m pytest -q` and `python -m ruff check app/`. Record the pass count. If the baseline is red, stop and report it; don't fix unrelated failures.
4. **Locate.** CodeGraph (`codegraph_explore`) if available, otherwise arc42 §5.x → ARCHITECTURE.md. Read the folder CLAUDE.md of every area you touch. Use `/new-job-type` or `/new-migration` when they apply.
5. **Implement** within the issue's scope and the root CLAUDE.md rules. Stay under ~500 changed lines including docs.
6. **Definition of done.** pytest, `ruff check app/`, `ruff format` on every **new** Python file (CI rejects unformatted new files; don't reformat existing files), and frontend `tsc`/lint/build if `frontend/` changed. The Stop hook enforces this. Users can see the change? Add a browser check with a picture (`e2e/README.md`); you can't run it yourself, the check `test-copy` does.
7. **Docs.** Update ARCHITECTURE.md / arc42 §5.x for what changed, briefly.
7b. **Self-review.** Run `/code-review` on your diff and fix every finding (or explain in the PR why it is wrong). In GitHub, a separate Claude then reviews the PR (`agent-review`): it fails tests that would pass without the change and false statements in the PR description, so check both yourself first.
8. **Commit and PR.** Commit messages are plain (no `[deploy-*]`). `git push -u origin agent/...`, then `gh pr create --base prod_init --fill` and complete the "Agent report" section of the PR template. Link the issue with `Closes #<n>`. Touched a protected path (migrations, billing, auth, job claim/worker, infra, .github)? Say so at the top of the PR; a human adds `needs-human`.
8b. **Auto-merge.** Only if the PR is not a draft, touches no protected path and is under 500 lines: run exactly `gh pr merge --auto --squash`. GitHub merges it once all required checks are green. Otherwise leave it for the user.
9. **Clean up.** `git switch prod_init` so the next task starts from the trunk, not from your branch.
10. **Stop.** Never merge directly, never use `--admin`, never deploy, never start a second task.

## Security or privacy problem found

One organisation seeing another's data, a leaked secret, a way around login or billing. Unless it is the task itself, don't fix it and don't describe it anywhere public (issue, PR, commit, code comment); the repo is public.

1. Write `$RUNNER_TEMP/advisory.json`: `{"summary": ..., "description": ..., "severity": "low|medium|high|critical", "vulnerabilities": [{"package": {"ecosystem": "other", "name": "helvex"}}]}`. The description says where it is, how you confirmed it, who is affected and how to fix it.
2. `gh api -X POST repos/<owner>/<repo>/security-advisories --input "$RUNNER_TEMP/advisory.json" -q .html_url`. Only the owner can see the result.
3. Comment on the issue: `@<owner> I found a security problem outside this task. Details are private: <url>`. If step 2 fails, write that the details could not be saved and which area to check, nothing more.
4. Continue with the task. If the task itself is a security fix, describe the change neutrally in the PR.

## When stuck

After two failed attempts at the same problem, stop: open a **draft** PR with what you tried, the exact error and your best hypothesis.
