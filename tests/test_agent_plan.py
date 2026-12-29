"""Planner comments, sub-issues, and the order in which approved parts start (.github/scripts)."""

import copy
import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(_ROOT / ".github" / "scripts"))

import agent_plan as plan  # noqa: E402
import agent_watch as watch  # noqa: E402

PART = {
    "title": "Add saved filters",
    "summary": "Users can save a filter.",
    "kind": "Small feature",
    "goal": "A filter can be saved. Umlauts work: Zürich.",
    "acceptance": ["Saving twice keeps one filter"],
    "scope": ["app/crud/x.py"],
    "out_of_scope": ["The map"],
    "risk": "Medium (service logic, frontend)",
    "context": "See docs/arc42.",
    "owner_ok": "",
}
PLAN = {
    "outcome": "plan",
    "message": "Users can save filters.",
    "issues": [PART, {**PART, "title": "Second", "owner_ok": "Adds a table."}],
}
QUESTIONS = {"outcome": "questions", "message": "1. Who may use it?", "issues": []}


def _comment(result, login=watch.BOT):
    return {"user": {"login": login}, "body": plan.comment_text(result)}


@pytest.mark.parametrize("result", [PLAN, QUESTIONS])
def test_valid_answers_are_accepted(result):
    plan.check(result)


@pytest.mark.parametrize(
    "change",
    [
        {"issues": []},
        {"issues": [PART] * 9},
        {"message": ""},
        {"outcome": "other"},
        {"issues": [{**PART, "acceptance": []}]},
        {"issues": [{**PART, "kind": "Epic"}]},
    ],
)
def test_incomplete_answers_are_refused(change):
    with pytest.raises(ValueError):
        plan.check({**copy.deepcopy(PLAN), **change})


def test_no_answer_is_refused():
    with pytest.raises(ValueError):
        plan.check({})


def test_plan_survives_the_comment():
    text = plan.comment_text(PLAN)
    assert "1. **Add saved filters**: Users can save a filter." in text
    assert "Needs your OK before it merges: Adds a table." in text
    assert plan.latest_plan([_comment(PLAN)]) == PLAN["issues"]


@pytest.mark.parametrize(
    ("comments", "found"),
    [
        ([], False),
        ([_comment(QUESTIONS)], False),
        ([_comment(PLAN), _comment(QUESTIONS)], False),
        ([_comment(QUESTIONS), _comment(PLAN)], True),
        ([_comment(PLAN, login="stranger")], False),
    ],
)
def test_only_the_newest_answer_by_the_bot_can_be_approved(comments, found):
    assert (plan.latest_plan(comments) is not None) == found


def test_issue_has_the_sections_of_the_template():
    template = (_ROOT / ".github/ISSUE_TEMPLATE/agent-task.yml").read_text("utf-8")
    body = plan.issue_body(PLAN["issues"][1], 7)
    for line in body.splitlines():
        if line.startswith("### ") and line != "### Needs the owner's OK":
            assert f"label: {line[4:]}" in template
    assert "- [ ] Saving twice keeps one filter" in body
    assert "#7" in body and "Adds a table." in body


def test_kinds_and_risks_match_template_and_planner_schema():
    template = (_ROOT / ".github/ISSUE_TEMPLATE/agent-task.yml").read_text("utf-8")
    workflow = (_ROOT / ".github/workflows/agent-plan.yml").read_text("utf-8")
    for kind in plan.KINDS:
        assert f"- {kind}" in template
        assert f'"{kind}"' in workflow


def test_create_continues_after_an_interrupted_run(monkeypatch):
    calls = []
    monkeypatch.setattr(
        plan,
        "get_all",
        lambda path: [_comment(PLAN)] if "comments" in path else [{"number": 8}],
    )

    def fake_gh(*args):
        calls.append(args)
        return json.dumps({"id": 900, "number": 9})

    monkeypatch.setattr(plan, "gh", fake_gh)
    plan.create("7")
    assert [a for a in calls[0] if a.startswith("title=")] == ["title=Second"]
    assert calls[1][1].endswith("/issues/7/sub_issues")
    assert len(calls) == 2


def _part(number, state="open", labels=()):
    return {
        "number": number,
        "state": state,
        "labels": [{"name": name} for name in labels],
    }


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        ([], ("empty", None)),
        ([_part(1), _part(2)], ("start", 1)),
        ([_part(1, labels=["agent-ready"]), _part(2)], ("wait", 1)),
        ([_part(1, "closed", ["agent-ready"]), _part(2)], ("start", 2)),
        ([_part(1, "closed"), _part(2, "closed")], ("done", None)),
    ],
)
def test_parts_start_one_after_another(parts, expected):
    assert watch.next_part(parts) == expected
