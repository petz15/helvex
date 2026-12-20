"""Async CSV export job logic.

Writes ALL companies matching the given filters (no row cap) to a temporary
file, uploads it to S3, and returns a stats dict that is persisted in the
JobRun.stats_json column:

  {
    "s3_key": "exports/42/export.csv",
    "expires_at": "2026-04-08T12:00:00+00:00",   # ISO-8601 UTC
    "row_count": 123456
  }

The file lives for 7 days (TTL enforced only via the presigned-URL expiry;
no automatic S3 lifecycle rule is required for correctness).
"""
from __future__ import annotations

import csv
import inspect
import logging
import os
import tempfile
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.crud.company import list_companies, _apply_filters
from app.models.company import Company
from app.models.org_company_state import OrgCompanyState
from app.services.platform.s3_client import delete_object, export_s3_key, upload_file

logger = logging.getLogger(__name__)

_HEADERS = [
    "uid", "name", "legal_form", "status", "municipality", "canton",
    "website_url", "web_score", "flex_score", "ai_score", "combined_score",
    "review_status", "contact_status", "contact_name", "contact_email", "contact_phone",
    "tags", "ai_category", "tfidf_cluster", "purpose_keywords",
    "noga_code", "noga_label", "noga_level", "noga_confidence",
    "created_at", "updated_at",
]

_BATCH = 1000  # rows per DB page (avoids loading entire table in memory, reduced for large exports)


def _row(c: Any) -> list:
    return [
        c.uid, c.name, c.legal_form or "", c.status or "",
        c.municipality or "", c.canton or "",
        c.website_url or "",
        c.web_score if c.web_score is not None else "",
        c.flex_score if c.flex_score is not None else "",
        c.ai_score if c.ai_score is not None else "",
        getattr(c, "combined_score", None) or "",
        c.review_status or "", c.contact_status or "",
        c.contact_name or "", c.contact_email or "", c.contact_phone or "",
        c.tags or "", c.ai_category or "", c.tfidf_cluster or "",
        c.purpose_keywords or "",
        c.noga_code or "", c.noga_label or "", c.noga_level or "",
        c.noga_confidence if c.noga_confidence is not None else "",
        c.created_at.isoformat() if c.created_at else "",
        c.updated_at.isoformat() if c.updated_at else "",
    ]


def _bulk_org_states(db: Session, company_ids: list[int], org_id: int) -> dict[int, OrgCompanyState]:
    if not company_ids:
        return {}
    rows = (
        db.query(OrgCompanyState)
        .filter(OrgCompanyState.org_id == org_id, OrgCompanyState.company_id.in_(company_ids))
        .all()
    )
    return {r.company_id: r for r in rows}


def _overlay_org(company: Company, state: OrgCompanyState | None) -> Any:
    """Apply org workflow overlay in-place (returns same company object mutated)."""
    if state is None:
        return company
    for field in ("review_status", "contact_status", "contact_name",
                  "contact_email", "contact_phone", "tags"):
        val = getattr(state, field, None)
        if val is not None:
            setattr(company, field, val)
    return company


# Job params use the list route's query names; `_apply_filters` uses its own for three of them.
_PARAM_RENAMES = {"q": "name_filter", "uid": "uid_filter", "status": "zefix_status"}
_FILTER_PARAMS = {
    name: (None if p.default is inspect.Parameter.empty else p.default)
    for name, p in inspect.signature(_apply_filters).parameters.items()
    if name != "query"
}


def export_filter_kwargs(params: dict) -> dict[str, Any]:
    """Map job params to `_apply_filters` keyword arguments.

    Derived from `_apply_filters`' own signature, so a filter added there is exported too
    instead of being silently dropped (which made exports broader than the user's view).
    """
    kwargs = dict(_FILTER_PARAMS)
    kwargs["active_only"] = True
    for key, value in params.items():
        name = _PARAM_RENAMES.get(key, key)
        if name in kwargs and value is not None:
            kwargs[name] = value
    return kwargs


def run_csv_export(
    db: Session,
    *,
    params: dict,
    user_id: int,
    org_id: int | None,
    progress_cb: Callable[[int, int, dict], None] | None = None,
) -> dict:
    """Execute the export: write CSV to temp file, upload to S3, return stats dict.

    Honours the ``row_limit`` param injected at enqueue time from the org's tier limit.
    None means unlimited (superadmin only).
    """
    # Build filter kwargs from job params
    row_limit: int | None = params.get("row_limit")  # None = unlimited (superadmin)
    filter_kwargs: dict[str, Any] = {k: v for k, v in params.items()
                                     if k not in ("user_id", "org_id", "row_limit")}

    # First pass: count total rows for progress reporting
    from sqlalchemy import func as sqlfunc
    count_q = _apply_filters(db.query(sqlfunc.count(Company.id)), **export_filter_kwargs(filter_kwargs))
    total_matching: int = count_q.scalar() or 0
    # Cap the total reported to the tier limit so the progress bar is accurate.
    total = min(total_matching, row_limit) if row_limit is not None else total_matching

    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False, encoding="utf-8", newline="") as fh:
        tmp_path = fh.name
        writer = csv.writer(fh)
        writer.writerow(_HEADERS)

        written = 0
        page = 1
        while True:
            # Always use _BATCH as page_size so (page-1)*page_size gives the correct
            # DB offset. Stopping at row_limit is done by breaking after writing,
            # not by shrinking the query page — otherwise the offset calculation breaks.
            companies = list_companies(
                db,
                page=page,
                page_size=_BATCH,
                sort=filter_kwargs.get("sort", "-updated"),
                **export_filter_kwargs(filter_kwargs),
            )
            if not companies:
                break

            if org_id:
                ids = [c.id for c in companies]
                org_states = _bulk_org_states(db, ids, org_id)
                companies = [_overlay_org(c, org_states.get(c.id)) for c in companies]

            for c in companies:
                if row_limit is not None and written >= row_limit:
                    break
                writer.writerow(_row(c))
                written += 1

            fh.flush()
            if progress_cb:
                progress_cb(written, total, {"written": written})

            # Stop if we hit the tier cap or ran out of rows.
            if row_limit is not None and written >= row_limit:
                break
            if len(companies) < _BATCH:
                break
            page += 1

    try:
        s3_key = export_s3_key(user_id)
        # Remove old file (ignore errors — same key will be overwritten anyway)
        try:
            delete_object(s3_key)
        except Exception:  # noqa: BLE001
            pass
        upload_file(tmp_path, s3_key)
        expires_at = (datetime.now(tz=timezone.utc) + timedelta(days=7)).isoformat()
        capped = row_limit is not None and total_matching > row_limit
        _upgrade_to: str | None = None
        if capped and row_limit is not None:
            from app.services.billing.tiers import EXPORT_LIMITS as _EL
            for _t in ("simple", "explorer", "researcher", "strategist"):
                if _EL.get(_t, 0) > row_limit:
                    _upgrade_to = _t
                    break
        return {
            "s3_key": s3_key,
            "expires_at": expires_at,
            "row_count": written,
            "capped": capped,
            "tier_limit": row_limit,
            "total_matching": total_matching,
            "upgrade_to": _upgrade_to,
        }
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
