"""Turn the planner's answer into a comment, and an approved plan into issues (see agent-plan.yml).

agent_plan.py post     post the questions or the plan (env: ISSUE, RESULT = the planner's JSON)
agent_plan.py create   create the issues of the latest plan as sub-issues (env: ISSUE)

The plan itself is kept in a hidden marker of the comment, so approving creates exactly what was shown.
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import zlib

from agent_watch import APPROVED, BOT, OWNER, REPO, gh, get_all

MAX_ISSUES = 8
MARKER = re.compile(r"<!-- agent-plan:(questions|plan) ?([A-Za-z0-9+/=]*) -->")
KINDS = {
    "Refactor (no behavior change)",
    "Bug fix",
    "Small feature",
    "Tests only",
    "Docs only",
}
NEVER = ['Anything not named above: note it in the PR under "Noticed, not touched"']


def check(result: dict) -> None:
    issues = result.get("issues") or []
    if result.get("outcome") == "questions" and result.get("message") and not issues:
        return
    if (
        result.get("outcome") != "plan"
        or not result.get("message")
        or not 1 <= len(issues) <= MAX_ISSUES
    ):
        raise ValueError(
            "The planner gave neither questions nor a plan with 1 to 8 parts."
        )
    for issue in issues:
        if issue["kind"] not in KINDS or not issue["acceptance"] or not issue["scope"]:
            raise ValueError(f"Incomplete part: {issue['title']}")


def comment_text(result: dict) -> str:
    if result["outcome"] == "questions":
        return (
            f"@{OWNER} I need your decision before I can plan this.\n\n{result['message']}\n\n"
            "Answer in a comment here. I'll then continue on my own.\n\n<!-- agent-plan:questions -->"
        )
    parts = [
        f"{n}. **{i['title']}**: {i['summary']}"
        + (
            f" _Needs your OK before it merges: {i['owner_ok']}_"
            if i["owner_ok"]
            else ""
        )
        for n, i in enumerate(result["issues"], 1)
    ]
    data = base64.b64encode(
        zlib.compress(
            json.dumps(result["issues"]).encode()
        )  # a comment holds 65,536 characters
    ).decode()
    return (
        f"@{OWNER} here is the plan.\n\n{result['message']}\n\n### Parts, built one after another\n\n"
        + "\n".join(parts)
        + f"\n\n**To start:** add the label `{APPROVED}`. **To change something:** write it in a comment, "
        f"and I'll post a new plan.\n\n<!-- agent-plan:plan {data} -->"
    )


def issue_body(issue: dict, parent: int) -> str:
    """Same sections as .github/ISSUE_TEMPLATE/agent-task.yml."""

    def bullets(items: list[str], box: str = "") -> str:
        return "\n".join(f"- {box}{item}" for item in items)

    sections = {
        "Goal": issue["goal"],
        "Kind": issue["kind"],
        "Acceptance criteria": bullets(issue["acceptance"], "[ ] "),
        "Files / areas in scope": bullets(issue["scope"]),
        "Out of scope (do not touch)": bullets(issue["out_of_scope"] + NEVER),
        "Risk": issue["risk"],
        "Context / pointers": f"Part of the plan in #{parent}.\n\n{issue['context']}",
    }
    if issue["owner_ok"]:
        sections["Needs the owner's OK"] = issue["owner_ok"]
    return "\n\n".join(f"### {title}\n\n{text}" for title, text in sections.items())


def latest_plan(comments: list[dict]) -> list[dict] | None:
    """The issues of the newest planner comment; None if that comment is not a plan."""
    found = [
        m
        for c in comments
        if c["user"]["login"] == BOT
        for m in MARKER.findall(c["body"])
    ]
    if not found or found[-1][0] != "plan":
        return None
    return json.loads(zlib.decompress(base64.b64decode(found[-1][1])))


def post(issue: str) -> None:
    result = json.loads(os.environ.get("RESULT") or "{}")
    check(result)
    gh("issue", "comment", issue, "-R", REPO, "--body", comment_text(result))


def create(issue: str) -> None:
    plan = latest_plan(get_all(f"repos/{REPO}/issues/{issue}/comments?per_page=100"))
    if plan is None:
        gh(
            "issue",
            "comment",
            issue,
            "-R",
            REPO,
            "--body",
            f"@{OWNER} there is no finished plan to approve yet, so I removed the label `{APPROVED}`.",
        )
        gh("issue", "edit", issue, "-R", REPO, "--remove-label", APPROVED)
        return
    # Continue where an interrupted run stopped instead of creating parts twice.
    done = len(get_all(f"repos/{REPO}/issues/{issue}/sub_issues?per_page=100"))
    for part in plan[done:]:
        new = json.loads(
            gh(
                "api",
                f"repos/{REPO}/issues",
                "-f",
                f"title={part['title']}",
                "-f",
                f"body={issue_body(part, int(issue))}",
                "-f",
                "labels[]=agent-task",
                "-f",
                f"assignees[]={OWNER}",
            )
        )
        gh(
            "api",
            f"repos/{REPO}/issues/{issue}/sub_issues",
            "-F",
            f"sub_issue_id={new['id']}",
        )
        print(f"Created #{new['number']}")


if __name__ == "__main__":
    {"post": post, "create": create}[sys.argv[1]](os.environ["ISSUE"])
