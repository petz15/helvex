"""CSV export entry points.

Regression for a production bug: `GET /companies/export.csv` deducted credits and cancelled the user's
previous export, then crashed on a missing import, and the POST path silently dropped 19 list filters.
"""

from __future__ import annotations

import inspect
import json
from unittest.mock import patch

from fastapi.routing import APIRoute

from app.api.routes.jobs import CSVExportBody
from app.crud.company import _apply_filters
from app.main import app
from app.models.job_run import JobRun
from app.services.platform.csv_export import export_filter_kwargs

_LIST_ONLY = {"page", "page_size", "db", "current_user"}  # list-route params that are not filters


def _routes(routes=None, prefix=""):
    """Yield (full_path, methods, endpoint) for every route, through nested include_router wrappers."""
    for r in app.routes if routes is None else routes:
        if type(r).__name__ == "_IncludedRouter":
            yield from _routes(r.original_router.routes, prefix + r.include_context.prefix)
        elif isinstance(r, APIRoute):
            yield prefix + r.path, r.methods, r.endpoint


def _endpoint(path: str, method: str):
    for p, methods, endpoint in _routes():
        if p == path and method in methods:
            return endpoint
    raise AssertionError(f"{method} {path} not found")


def test_broken_get_export_route_is_gone():
    # The old entry point charged credits and then crashed. It must not come back.
    assert not [p for p, _, _ in _routes() if p.endswith("/companies/export.csv")]


def test_export_body_accepts_every_list_filter():
    list_filters = set(inspect.signature(_endpoint("/api/v1/companies/", "GET")).parameters) - _LIST_ONLY
    missing = sorted(list_filters - set(CSVExportBody.model_fields))
    assert not missing, f"CSV export would silently drop these list filters: {missing}"


def test_every_export_field_reaches_apply_filters():
    apply_params = set(inspect.signature(_apply_filters).parameters) - {"query"}
    params = {name: f"v_{name}" for name in CSVExportBody.model_fields if name != "sort"}
    kwargs = export_filter_kwargs(params)
    assert set(kwargs) == apply_params
    dropped = sorted(name for name, value in params.items() if value not in kwargs.values())
    assert not dropped, f"export params not mapped to _apply_filters: {dropped}"


def test_export_filter_kwargs_renames_and_defaults():
    kwargs = export_filter_kwargs({"q": "Muster", "uid": "CHE-1", "status": "ACTIVE", "ai_category": "IT", "row_limit": 5})
    assert kwargs["name_filter"] == "Muster"
    assert kwargs["uid_filter"] == "CHE-1"
    assert kwargs["zefix_status"] == "ACTIVE"
    assert kwargs["ai_category"] == "IT"
    assert kwargs["active_only"] is True
    assert "row_limit" not in kwargs


def test_post_export_enqueues_job_with_all_filters(client, db):
    body = {"ai_category": "Software", "has_website": True, "legal_form": "AG", "max_flex_score": 80, "q": "Muster"}
    with patch("app.services.platform.s3_client.is_configured", return_value=True):
        resp = client.post("/api/v1/jobs/enqueue/csv-export", json=body)
    assert resp.status_code == 202, resp.text
    job = db.get(JobRun, resp.json()["id"])
    assert job.job_type == "csv_export"
    params = json.loads(job.params_json)
    for key, value in body.items():
        assert params[key] == value
    assert "row_limit" in params  # None for the superadmin test user (uncapped)
