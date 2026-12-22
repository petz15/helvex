#!/usr/bin/env bash
# Stop hook: on agent/* branches, Claude may only finish when the definition of
# done passes. Exit 2 = block the stop and feed stderr back to Claude.
# Interactive sessions on other branches are never affected.
input=$(cat)
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0

branch=$(git rev-parse --abbrev-ref HEAD 2>/dev/null) || exit 0
case "$branch" in agent/*) ;; *) exit 0 ;; esac

# Already blocked once in this stop cycle: let Claude stop (it must then report the failure).
printf '%s' "$input" | grep -q '"stop_hook_active"[[:space:]]*:[[:space:]]*true' && exit 0

py=python
[ -x .venv/Scripts/python.exe ] && py=.venv/Scripts/python.exe
[ -x .venv/bin/python ] && py=.venv/bin/python

fail() { echo "Definition of done not met on $branch: $1" >&2; echo "$2" | tail -40 >&2; exit 2; }

out=$("$py" -m ruff check app/ 2>&1) || fail "ruff check app/ failed" "$out"
out=$("$py" -m pytest -x -q -p no:cacheprovider 2>&1) || fail "pytest failed" "$out"

base=$(git merge-base HEAD origin/prod_init 2>/dev/null || echo HEAD)
new_py=$( { git diff --name-only --diff-filter=A "$base" -- '*.py'; git ls-files --others --exclude-standard -- '*.py'; } | sort -u)
if [ -n "$new_py" ]; then
  out=$("$py" -m ruff format --check $new_py 2>&1) || fail "new Python files are not formatted (run: python -m ruff format <file>)" "$out"
fi
if git diff --name-only "$base" -- frontend/ | grep -q . || git status --porcelain -- frontend/ | grep -q .; then
  out=$(cd frontend && npm run lint 2>&1) || fail "frontend lint failed" "$out"
fi
exit 0
