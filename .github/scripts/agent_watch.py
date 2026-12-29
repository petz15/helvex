"""Keep agent work moving: unstick agent PRs, start the next part of approved plans (see agent-watch.yml).

For each open agent PR: wait while checks run, start the fix workflow when something failed,
and after MAX_ATTEMPTS ask the owner and add the label `agent-stuck`. State lives in marker
comments on the PR, so removing the label gives the agent a fresh set of attempts.

For each issue with the label `plan-approved`: when a part (sub-issue) is closed, start the next open one.

Run with DRY_RUN=1 to print the decisions without acting on them.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone

REPO = os.environ.get("GITHUB_REPOSITORY", "petz15/helvex")
OWNER = REPO.split("/")[0]
BOT = "github-actions[bot]"  # only its comments count as state; the agent has its own account
STUCK = "agent-stuck"
APPROVED = "plan-approved"
STARTED = "agent-ready"
REVIEW = "agent-review"
MAX_ATTEMPTS = 3
RETRY_AFTER = timedelta(minutes=75)  # longer than one fix run can take
FAILED = {"failure", "timed_out", "cancelled", "startup_failure"}
MARKER = re.compile(r"<!-- agent-watch:(fix|rerun|stuck) (\w+) -->")


def is_agent_pr(pr: dict) -> bool:
    if pr["draft"] or (pr["head"]["repo"] or {}).get("full_name") != REPO:
        return False
    user = pr["user"]
    return pr["head"]["ref"].startswith("agent/") or (
        user["type"] == "Bot" and user["login"] != "renovate[bot]"
    )


def decide(
    pr: dict, checks: list[dict], comments: list[dict], now: datetime, scheduled: bool
) -> tuple[str, list[str]]:
    """Return (action, problems); action is one of: wait, ok, fix, rerun, stuck."""
    if any(label["name"] == STUCK for label in pr["labels"]):
        return "wait", ["waiting for the owner"]

    latest: dict[str, dict] = {}
    for check in checks:
        if (
            check["app"]["slug"] == "github-actions"
            and check["id"] > latest.get(check["name"], {"id": 0})["id"]
        ):
            latest[check["name"]] = check
    if not latest or any(c["status"] != "completed" for c in latest.values()):
        return "wait", ["checks are still running"]

    problems = sorted(name for name, c in latest.items() if c["conclusion"] in FAILED)
    if pr["mergeable"] is False:
        problems.append("merge conflict")
    if not problems:
        return "ok", []

    sha = pr["head"]["sha"]
    own = [c for c in comments if c["user"]["login"] == BOT]
    attempts: list[tuple[str, datetime]] = []
    for comment in own:
        for kind, marked_sha in MARKER.findall(comment["body"]):
            if kind == "stuck":
                attempts = []
            else:
                attempts.append(
                    (
                        marked_sha,
                        datetime.fromisoformat(
                            comment["created_at"].replace("Z", "+00:00")
                        ),
                    )
                )
    if attempts and attempts[-1][0] == sha and now - attempts[-1][1] < RETRY_AFTER:
        return "wait", ["a fix is already on its way"]
    if len(attempts) >= MAX_ATTEMPTS:
        return "stuck", problems

    # A failed review without a posted result means the review broke (usage limit, outage), not the PR.
    # Only the hourly run retries it, so that three quick retries don't use up all attempts.
    if problems == [REVIEW] and not any(
        f"<!-- agent-review {sha} -->" in c["body"] for c in own
    ):
        return (
            ("rerun", problems)
            if scheduled
            else ("wait", ["the review will be retried"])
        )
    return "fix", problems


def gh(*args: str) -> str:
    return subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout


def get(path: str) -> list | dict:
    return json.loads(gh("api", path))


def get_all(path: str, key: str = "") -> list[dict]:
    return [
        json.loads(line)
        for line in gh("api", "--paginate", path, "-q", f".{key}[]").splitlines()
    ]


def act(pr: dict, action: str, problems: list[str], checks: list[dict]) -> None:
    number, sha, what = str(pr["number"]), pr["head"]["sha"], ", ".join(problems)
    text = {
        "fix": f"Not ready to merge yet ({what}). The agent is working on it.",
        "rerun": "The review didn't finish, so it is being run again.",
        "stuck": f"@{OWNER} the agent tried {MAX_ATTEMPTS} times and could not get this PR ready ({what}).\n\n"
        f"To let it try again, add a comment with your guidance and remove the `{STUCK}` label. "
        "If the change is no longer needed, close the PR.",
    }[action]
    # The marker goes first: if the action itself fails, the attempt still counts and can't loop.
    gh(
        "pr",
        "comment",
        number,
        "-R",
        REPO,
        "--body",
        f"{text}\n\n<!-- agent-watch:{action} {sha} -->",
    )
    if action == "fix":
        gh(
            "workflow",
            "run",
            "agent-fix.yml",
            "-R",
            REPO,
            "--ref",
            "prod_init",
            "-f",
            f"pr={number}",
        )
    elif action == "rerun":
        url = max((c for c in checks if c["name"] == REVIEW), key=lambda c: c["id"])[
            "details_url"
        ]
        gh(
            "run",
            "rerun",
            re.search(r"/runs/(\d+)", url).group(1),
            "-R",
            REPO,
            "--failed",
        )
    else:
        gh(
            "label",
            "create",
            STUCK,
            "-R",
            REPO,
            "--force",
            "--color",
            "D93F0B",
            "--description",
            "Waiting for the owner; remove to let the agent retry",
        )
        gh("api", f"repos/{REPO}/issues/{number}/labels", "-f", f"labels[]={STUCK}")


def next_part(parts: list[dict]) -> tuple[str, int | None]:
    """Return (action, issue number); action is one of: empty, done, wait, start."""
    if not parts:
        return "empty", None
    for part in parts:
        if part["state"] == "open":
            started = any(label["name"] == STARTED for label in part["labels"])
            return ("wait" if started else "start"), part["number"]
    return "done", None


def move_plans(dry_run: bool) -> None:
    """Start at most one part per run; the next run waits while it is being worked on."""
    for plan in get_all(
        f"repos/{REPO}/issues?state=open&labels={APPROVED}&per_page=100"
    ):
        number = str(plan["number"])
        action, part = next_part(
            get_all(f"repos/{REPO}/issues/{number}/sub_issues?per_page=100")
        )
        print(f"Plan #{number}: {action}" + (f" #{part}" if part else ""))
        if dry_run:
            continue
        if action == "done":
            gh(
                "issue",
                "comment",
                number,
                "-R",
                REPO,
                "--body",
                f"@{OWNER} all parts of this plan are finished. Nothing is deployed yet: that is your step.",
            )
            gh("issue", "close", number, "-R", REPO)
        elif action == "start":
            gh(
                "workflow",
                "run",
                "agent-task.yml",
                "-R",
                REPO,
                "--ref",
                "prod_init",
                "-f",
                f"issue={part}",
            )
            gh("api", f"repos/{REPO}/issues/{part}/labels", "-f", f"labels[]={STARTED}")
            return


def main() -> None:
    dry_run = bool(os.environ.get("DRY_RUN"))
    scheduled = os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "workflow_dispatch")
    runs = get(f"repos/{REPO}/actions/workflows/agent-task.yml/runs?per_page=20")[
        "workflow_runs"
    ]
    if any(run["status"] != "completed" for run in runs):
        print(
            "An agent task is still running and may push again; its end starts this check once more."
        )
        return
    failed = False
    for listed in get_all(f"repos/{REPO}/pulls?state=open&base=prod_init&per_page=100"):
        if not is_agent_pr(listed):
            continue
        number = listed["number"]
        try:
            pr = get(
                f"repos/{REPO}/pulls/{number}"
            )  # only the single-PR endpoint has "mergeable"
            checks = get_all(
                f"repos/{REPO}/commits/{pr['head']['sha']}/check-runs?per_page=100",
                "check_runs",
            )
            comments = get_all(f"repos/{REPO}/issues/{number}/comments?per_page=100")
            action, details = decide(
                pr, checks, comments, datetime.now(timezone.utc), scheduled
            )
            print(f"#{number}: {action} ({', '.join(details) or 'nothing to do'})")
            if action not in ("wait", "ok") and not dry_run:
                act(pr, action, details, checks)
        except (
            subprocess.CalledProcessError
        ) as exc:  # one broken PR must not hide the others
            print(f"::error::#{number}: {exc.stderr.strip()}")
            failed = True
    try:
        move_plans(dry_run)
    except subprocess.CalledProcessError as exc:
        print(f"::error::plans: {exc.stderr.strip()}")
        failed = True
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
