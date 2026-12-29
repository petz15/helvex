"""Bulk status and tag edits belong to the caller's org.

Regression: both endpoints wrote to the shared `companies` table, where every org saw the values.
"""

from __future__ import annotations

import pytest

from app import crud
from app.api.routes.companies._shared import _overlay
from app.auth import get_current_user
from app.main import app
from app.models.company import Company
from app.models.org_company_state import OrgCompanyState
from app.models.organization import Organization
from app.models.user import User

URL = "/api/v1/companies"


@pytest.fixture
def org_client(client, db):
    """Client logged in as a normal member of org 1; company 1 has shared tags, company 2 has none."""
    db.add_all(Organization(id=i, name=f"Org {i}", slug=f"org-{i}") for i in (1, 2))
    user = User(id=50, email="member@test.ch", org_id=1, hashed_password="x")
    db.add(user)
    db.add(Company(id=1, name="A AG", uid="CHE-1", tags="shared", review_status="old"))
    db.add(Company(id=2, name="B AG", uid="CHE-2"))
    db.commit()
    app.dependency_overrides[get_current_user] = lambda: user
    return client


def _post(client, path, **body):
    resp = client.post(f"{URL}/{path}", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()["updated"]


def _seen_by(db, org_id, company_id):
    db.expire_all()
    state = crud.get_org_company_state(db, org_id=org_id, company_id=company_id)
    return _overlay(db.get(Company, company_id), state)


def _shared(db):
    db.expire_all()
    return [
        (c.review_status, c.contact_status, c.tags)
        for c in db.query(Company).order_by(Company.id)
    ]


@pytest.mark.parametrize("field", ["review_status", "contact_status"])
def test_bulk_status_is_visible_to_own_org_only(org_client, db, field):
    before = _shared(db)
    # 999 does not exist and is not counted.
    updated = _post(
        org_client, "bulk-update", company_ids=[1, 2, 999], field=field, value="good"
    )
    assert updated == 2
    assert _shared(db) == before
    assert [getattr(_seen_by(db, 1, i), field) for i in (1, 2)] == ["good", "good"]
    assert getattr(_seen_by(db, 2, 2), field) is None


def test_bulk_tag_is_visible_to_own_org_only(org_client, db):
    before = _shared(db)
    db.add(OrgCompanyState(org_id=2, company_id=2, tags="other org"))
    db.commit()
    assert (
        _post(org_client, "bulk-tag", company_ids=[1, 2], tag="vip", action="add") == 2
    )
    assert (
        _post(org_client, "bulk-tag", company_ids=[1, 2], tag="vip", action="add") == 0
    )
    assert _shared(db) == before
    assert [_seen_by(db, 1, i).tags for i in (1, 2)] == ["shared, vip", "vip"]
    assert [_seen_by(db, 2, i).tags for i in (1, 2)] == ["shared", "other org"]


def test_removing_a_shared_tag_hides_it_for_own_org_only(org_client, db):
    assert (
        _post(org_client, "bulk-tag", company_ids=[1, 2], tag="shared", action="remove")
        == 1
    )
    assert not _seen_by(db, 1, 1).tags
    assert _seen_by(db, 2, 1).tags == "shared"


def test_bulk_edit_works_across_batches(org_client, db):
    db.add_all(Company(id=i, name=f"C{i}", uid=f"CHE-{i}") for i in range(1000, 1600))
    db.commit()
    updated = _post(
        org_client,
        "bulk-update",
        company_ids=list(range(1000, 1600)),
        field="review_status",
        value="good",
    )
    assert updated == 600
    assert (
        db.query(OrgCompanyState).filter_by(org_id=1, review_status="good").count()
        == 600
    )


def test_without_an_org_the_shared_company_is_edited(client, db):
    """Unchanged: like the single edit, for administrators without an org."""
    db.add(Company(id=1, name="A AG", uid="CHE-1", tags="shared"))
    db.commit()
    _post(client, "bulk-update", company_ids=[1], field="review_status", value="good")
    _post(client, "bulk-tag", company_ids=[1], tag="shared", action="remove")
    assert _shared(db) == [("good", None, None)]
    assert db.query(OrgCompanyState).count() == 0


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("patch", "1", {"review_status": "good"}),
        ("patch", "1", {"contact_name": "Private Person"}),
        (
            "post",
            "bulk-update",
            {"company_ids": [1], "field": "review_status", "value": "good"},
        ),
        ("post", "bulk-tag", {"company_ids": [1], "tag": "vip", "action": "add"}),
    ],
)
def test_member_without_an_org_cannot_edit_the_shared_company(
    org_client, db, method, path, body
):
    before = _shared(db)
    user = User(id=51, email="no-org@test.ch", org_id=None, hashed_password="x")
    app.dependency_overrides[get_current_user] = lambda: user
    resp = org_client.request(method, f"{URL}/{path}", json=body)
    assert resp.status_code == 403, resp.text
    assert _shared(db) == before
    assert db.get(Company, 1).contact_name is None


def test_bulk_update_rejects_other_fields(org_client):
    body = {"company_ids": [1], "field": "name", "value": "x"}
    assert org_client.post(f"{URL}/bulk-update", json=body).status_code == 400
