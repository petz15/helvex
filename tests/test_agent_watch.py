"""Decisions of the agent PR watcher (.github/scripts/agent_watch.py): when to fix, retry, wait or ask."""

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

_PATH = Path(__file__).parents[1] / ".github" / "scripts" / "agent_watch.py"
_spec = importlib.util.spec_from_file_location("agent_watch", _PATH)
watch = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(watch)

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
SHA, OLD = "a" * 40, "b" * 40


def _pr(
    labels=(),
    mergeable=True,
    ref="agent/1-x",
    login="helvex-agent[bot]",
    kind="Bot",
    repo=watch.REPO,
    draft=False,
):
    return {
        "number": 1,
        "draft": draft,
        "mergeable": mergeable,
        "labels": [{"name": name} for name in labels],
        "user": {"login": login, "type": kind},
        "head": {"ref": ref, "sha": SHA, "repo": {"full_name": repo}},
    }


def _check(name, conclusion="success", status="completed", id=1, app="github-actions"):
    return {
        "id": id,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "app": {"slug": app},
    }


def _comment(body, minutes_ago=600, login=watch.BOT):
    created = (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"body": body, "created_at": created, "user": {"login": login}}


def _mark(kind, sha=OLD, **kwargs):
    return _comment(f"text\n\n<!-- agent-watch:{kind} {sha} -->", **kwargs)


def _action(pr=None, checks=None, comments=(), scheduled=False):
    checks = [_check("test-backend", "failure")] if checks is None else checks
    return watch.decide(pr or _pr(), checks, list(comments), NOW, scheduled)[0]


def test_failed_check_or_conflict_starts_a_fix():
    assert _action() == "fix"
    assert _action(pr=_pr(mergeable=False), checks=[_check("changes")]) == "fix"


def test_healthy_or_unfinished_prs_are_left_alone():
    assert (
        _action(checks=[_check("test-backend"), _check("test-frontend", "skipped")])
        == "ok"
    )
    assert (
        _action(pr=_pr(mergeable=None), checks=[_check("changes")]) == "ok"
    )  # GitHub still computes it
    assert _action(checks=[]) == "wait"
    assert (
        _action(
            checks=[
                _check("test-backend", "failure"),
                _check("agent-review", None, "in_progress"),
            ]
        )
        == "wait"
    )
    assert (
        _action(checks=[_check("changes"), _check("scan", "failure", app="semgrep")])
        == "ok"
    )


def test_only_the_newest_run_of_a_check_counts():
    old, new = (
        _check("agent-review", "failure", id=1),
        _check("agent-review", "success", id=2),
    )
    assert _action(checks=[old, new]) == _action(checks=[new, old]) == "ok"


def test_three_attempts_then_the_owner_is_asked():
    marks = [_mark("fix"), _mark("rerun"), _mark("fix")]
    assert _action(comments=marks[:2]) == "fix"
    assert _action(comments=marks) == "stuck"
    assert _action(pr=_pr(labels=[watch.STUCK]), comments=marks) == "wait"


def test_removing_the_stuck_label_gives_new_attempts():
    assert (
        _action(comments=[_mark("fix")] * 3 + [_mark("stuck", sha=SHA, minutes_ago=5)])
        == "fix"
    )


def test_no_second_fix_while_one_is_running_on_the_same_commit():
    assert _action(comments=[_mark("fix", sha=SHA, minutes_ago=10)]) == "wait"
    assert _action(comments=[_mark("fix", sha=SHA, minutes_ago=90)]) == "fix"
    assert _action(comments=[_mark("fix", sha=OLD, minutes_ago=10)]) == "fix"


def test_markers_by_other_accounts_are_ignored():
    assert _action(comments=[_mark("fix", login="stranger")] * 3) == "fix"


def test_broken_review_is_rerun_hourly_but_real_findings_are_fixed():
    failed = [_check("agent-review", "failure")]
    assert _action(checks=failed) == "wait"
    assert _action(checks=failed, scheduled=True) == "rerun"
    assert (
        _action(checks=failed, comments=[_comment(f"x <!-- agent-review {SHA} -->")])
        == "fix"
    )
    assert (
        _action(
            checks=failed,
            comments=[_comment(f"x <!-- agent-review {OLD} -->")],
            scheduled=True,
        )
        == "rerun"
    )


@pytest.mark.parametrize(
    "changes, expected",
    [
        ({}, True),
        ({"login": "petz15", "kind": "User"}, True),
        ({"ref": "other/x"}, True),
        ({"ref": "renovate/x", "login": "renovate[bot]"}, False),
        ({"ref": "feature/x", "login": "petz15", "kind": "User"}, False),
        ({"repo": "stranger/helvex"}, False),
        ({"draft": True}, False),
    ],
)
def test_which_prs_are_agent_prs(changes, expected):
    assert watch.is_agent_pr(_pr(**changes)) is expected
