"""Single company CRUD routes plus Google search and website selection."""

from __future__ import annotations

import json
import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app import crud
from app.crud import company_search_result as csr_crud
from app.crud import crawler as crawler_crud
from app.auth import get_current_user, require_superadmin
from app.services.jobs.rate_limit import check_rate_limit
from app.database import get_db
from app.models.organization import Organization
from app.models.company_crawl_state import CompanyCrawlState
from app.models.company_url_candidate import CompanyUrlCandidate
from app.models.company_web_extract import CompanyWebExtract
from app.models.simap_award_vendor import SimapAwardVendor
from app.models.user import User
from app.schemas.company import CompanyCreate, CompanyRead, CompanyUpdate, GoogleSearchResult
from app.schemas.note import NoteRead
from app.services.billing import credits as credits_service
from app.services.notifications.activity import log_activity
from app.services.ingestion.collection import enrich_company_website
from app.services.ml.noga import is_branch_office
from app.services.scoring.scoring import is_social_lead_domain
from app.services.billing.tiers import has_feature

from app.api.routes.companies._shared import (
    _ORG_FIELDS,
    _require_org_for_workflow,
    _apply_web_results_gate,
    _bulk_scores,
    _clear_noga_cache,
    _overlay,
)
from app.services.jobs.job_worker import enqueue_job

router = APIRouter()


def _resolve_branch_company_ids(db: Session, db_company: Any) -> dict[int, str]:
    """Resolve this company's `branch_offices` UIDs to (company_id -> branch name) for rows that exist in our DB."""
    if not db_company.branch_offices:
        return {}
    from app.clients.zefix_client import _normalise_uid as _norm_uid
    from app.models.company import Company as CompanyModel

    try:
        entries = json.loads(db_company.branch_offices)
        if isinstance(entries, dict):
            entries = [entries]
    except (TypeError, ValueError):
        return {}

    uids = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        raw_uid = e.get("uid") or e.get("UID") or ""
        if raw_uid:
            uids.append(_norm_uid(str(raw_uid)))
    if not uids:
        return {}

    rows = db.execute(
        select(CompanyModel.id, CompanyModel.name).where(CompanyModel.uid.in_(uids))
    ).all()
    return {row.id: row.name for row in rows}


@router.post("/", response_model=CompanyRead, status_code=status.HTTP_201_CREATED, summary="Create company")
def create_company(
    company_in: CompanyCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_superadmin),  # master data — platform-managed, not per-tenant
):
    existing = crud.get_company_by_uid(db, company_in.uid)
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Company with this UID already exists")
    result = crud.create_company(db, company_in)
    _clear_noga_cache()
    return result


@router.get("/{company_id}", response_model=CompanyRead, summary="Get company by ID")
def get_company(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    db_company = crud.get_company(db, company_id)
    if not db_company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    if current_user.org_id is not None:
        scoped_notes = [n for n in db_company.notes if n.org_id == current_user.org_id]
    else:
        scoped_notes = [n for n in db_company.notes if n.user_id == current_user.id]
    org_state = crud.get_org_company_state(db, org_id=current_user.org_id, company_id=company_id) if current_user.org_id else None
    log_activity(
        db, action="company_viewed",
        user_id=current_user.id, org_id=current_user.org_id,
        resource_type="company", resource_id=company_id,
        meta={"name": db_company.name},
    )
    db.commit()
    search_result = csr_crud.get_search_result(db, company_id)
    score = _bulk_scores(db, [company_id], current_user.org_id, current_user.id).get(company_id)
    result = _overlay(db_company, org_state, search_result, score)
    result = result.model_copy(update={"notes": [NoteRead.model_validate(n) for n in scoped_notes]})

    parent_company_id: int | None = None
    parent_company: Any = None
    if db_company.head_offices:
        try:
            entries = json.loads(db_company.head_offices)
            if isinstance(entries, dict):
                entries = [entries]
            for entry in entries:
                uid = (entry.get("uid") or entry.get("UID") or "").strip()
                if uid:
                    parent = crud.get_company_by_uid(db, uid)
                    if parent:
                        parent_company_id = parent.id
                        parent_company = parent
                    break
        except (TypeError, ValueError):
            pass
    if parent_company_id is not None:
        result = result.model_copy(update={"parent_company_id": parent_company_id})

    # Branch offices (Zweigniederlassungen) are never searched/crawled themselves
    # (see web_enrichment.py / web_crawl.py), so their website_url stays NULL forever.
    # Surface the parent's website as a read-time-only fallback — nothing is written
    # to the branch's own row, so a branch that gets its own genuine site later (via
    # manual "Find website") takes priority automatically.
    if (
        parent_company is not None
        and (search_result is None or search_result.searched_at is None)
        and parent_company.website_url
        and is_branch_office(db_company)
    ):
        result = result.model_copy(update={
            "inherited_website_url": parent_company.website_url,
            "inherited_website_source_company_id": parent_company.id,
            "inherited_website_source_company_name": parent_company.name,
        })

    # Resolve UIDs from all related-company JSON fields to company IDs in one query.
    # UIDs in the Zefix JSON may be compact (CHE233785975) or formatted (CHE-233.785.975);
    # normalise them before the DB lookup since we store CHE-xxx.xxx.xxx.
    from app.clients.zefix_client import _normalise_uid as _norm_uid

    def _collect_uids(raw: str | None) -> list[str]:
        if not raw:
            return []
        try:
            entries = json.loads(raw)
            if isinstance(entries, dict):
                entries = [entries]
            result_uids = []
            for e in entries:
                if not isinstance(e, dict):
                    continue
                raw_uid = e.get("uid") or e.get("UID") or ""
                if raw_uid:
                    result_uids.append(_norm_uid(str(raw_uid)))
            return result_uids
        except Exception:
            return []

    all_uids: set[str] = set()
    for field_val in (
        db_company.head_offices, db_company.further_head_offices,
        db_company.branch_offices, db_company.has_taken_over,
        db_company.was_taken_over_by, db_company.audit_companies,
    ):
        all_uids.update(_collect_uids(field_val))

    resolved_uids: dict[str, int] = {}
    if all_uids:
        from app.models.company import Company as CompanyModel
        rows = db.execute(
            select(CompanyModel.uid, CompanyModel.id).where(CompanyModel.uid.in_(all_uids))
        ).all()
        resolved_uids = {row.uid: row.id for row in rows}

    # Build a reverse map: original (possibly compact) JSON uid → company_id,
    # so the frontend lookup (which uses the raw uid from JSON) still works.
    if resolved_uids:
        # Re-scan JSON entries to map raw uid → company_id via the normalised key
        raw_to_company: dict[str, int] = {}
        for field_val in (
            db_company.head_offices, db_company.further_head_offices,
            db_company.branch_offices, db_company.has_taken_over,
            db_company.was_taken_over_by, db_company.audit_companies,
        ):
            if not field_val:
                continue
            try:
                entries = json.loads(field_val)
                if isinstance(entries, dict):
                    entries = [entries]
                for e in entries:
                    if not isinstance(e, dict):
                        continue
                    raw_uid = e.get("uid") or e.get("UID") or ""
                    if not raw_uid:
                        continue
                    norm = _norm_uid(str(raw_uid))
                    if norm in resolved_uids:
                        raw_to_company[str(raw_uid)] = resolved_uids[norm]
                        raw_to_company[norm] = resolved_uids[norm]
            except Exception:
                pass
        result = result.model_copy(update={"resolved_uids": raw_to_company})

    org: Organization | None = db.get(Organization, current_user.org_id) if current_user.org_id else None
    return _apply_web_results_gate(result, org, current_user.is_superadmin)


@router.patch("/{company_id}", response_model=CompanyRead, summary="Update company")
def update_company(
    company_id: int,
    company_in: CompanyUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    db_company = crud.get_company(db, company_id)
    if not db_company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    payload = company_in.model_dump(exclude_unset=True)
    workflow = {k: v for k, v in payload.items() if k in _ORG_FIELDS}
    catalog = {k: v for k, v in payload.items() if k not in _ORG_FIELDS}

    # Catalog (master-data) fields are shared across all tenants — only superadmins
    # may edit them. Per-org workflow fields (_ORG_FIELDS) route to org_company_state.
    if catalog and not current_user.is_superadmin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can edit company master-data fields",
        )

    if workflow:
        _require_org_for_workflow(current_user)

    old_values = {f: getattr(db_company, f) for f in ("website_url", *_ORG_FIELDS)}

    if workflow and current_user.org_id:
        org_state = crud.get_or_create_org_company_state(db, org_id=current_user.org_id, company_id=company_id)
        for field, value in workflow.items():
            setattr(org_state, field, value)
        db.commit()
        db.refresh(org_state)
    elif workflow:
        catalog.update(workflow)

    if catalog:
        crud.update_company(db, db_company, CompanyUpdate(**catalog))
        _clear_noga_cache()

    crud.record_company_changes(
        db, company_id=company_id, user_id=current_user.id,
        old_values=old_values, new_values=payload,
    )
    log_activity(
        db, action="company_updated",
        user_id=current_user.id, org_id=current_user.org_id,
        resource_type="company", resource_id=company_id,
        meta={"fields": list(payload.keys())},
    )
    db.commit()
    org_state_final = crud.get_org_company_state(db, org_id=current_user.org_id, company_id=company_id) if current_user.org_id else None
    score_final = _bulk_scores(db, [company_id], current_user.org_id, current_user.id).get(company_id)
    return _overlay(db_company, org_state_final, csr_crud.get_search_result(db, company_id), score_final)


@router.delete("/{company_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete company")
def delete_company(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_superadmin),  # deletes shared master data
):
    db_company = crud.get_company(db, company_id)
    if not db_company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    log_activity(
        db, action="company_deleted",
        user_id=current_user.id, org_id=current_user.org_id,
        resource_type="company", resource_id=company_id,
        meta={"name": db_company.name},
    )
    crud.delete_company(db, db_company)


@router.get(
    "/{company_id}/google-search",
    response_model=list[GoogleSearchResult],
    summary="Search Google for a company's website",
)
def google_search_for_company(
    company_id: int,
    request: Request,
    num: int = Query(10, ge=1, le=10, description="Number of results"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Run Google enrichment for an existing company. Rate-limited to 30 searches per user per 10 minutes."""
    # Resolve the company before charging so a 404 never consumes credits.
    db_company = crud.get_company(db, company_id)
    if not db_company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    # Per-attempt reference so repeated failed searches of the same company each
    # get their own refund row (a shared ref would let refund_action's idempotency
    # suppress the refund for every attempt after the first).
    _ws_ref = f"google_search:company_{company_id}:user_{current_user.id}:{secrets.token_hex(8)}"
    _ws_charged = False
    if not current_user.is_superadmin:
        key = f"user_{current_user.id}"
        check_rate_limit(key, "google_search", window=600, max_calls=30, detail="Too many Google search requests. Maximum 30 per 10 minutes.")
        if current_user.org_id:
            org = db.get(Organization, current_user.org_id)
            if not org or not has_feature(org, "web_search"):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Website search is not available on the free plan. Upgrade to Simple or higher.",
                )
            if not credits_service.check_and_deduct(
                db,
                current_user.org_id,
                "web_search",
                1,
                reference_id=_ws_ref,
            ):
                raise HTTPException(
                    status_code=status.HTTP_402_PAYMENT_REQUIRED,
                    detail=f"Insufficient credits. A web search costs {credits_service.CREDIT_COSTS['web_search']:,} credits.",
                )
            _ws_charged = True

    log_activity(
        db,
        action="web_search_run",
        user_id=current_user.id,
        org_id=current_user.org_id,
        resource_type="company",
        resource_id=company_id,
        meta={"company_id": company_id, "name": db_company.name},
    )

    # Only the search itself is refundable: a failure in enrich_company_website means
    # the provider call didn't deliver. Result parsing below is post-processing — a
    # parse error there must NOT refund a search that actually ran and was billed.
    def _refund_failed_search() -> None:
        if _ws_charged and current_user.org_id:
            # Clear any partial/failed transaction state so the refund query/commit
            # can't inherit a poisoned session (the deduction was already committed).
            db.rollback()
            credits_service.refund_action(db, current_user.org_id, "web_search", 1, reference_id=_ws_ref)

    try:
        enrich_company_website(db, db_company, num=num)
    except ValueError as exc:
        _refund_failed_search()
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except Exception as exc:
        _refund_failed_search()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    # Search succeeded and was billed — read stored results defensively (a
    # missing/corrupt row yields an empty list, never a refund).
    search_result = csr_crud.get_search_result(db, company_id)
    stored = search_result.results_raw if search_result and isinstance(search_result.results_raw, list) else []

    return [
        GoogleSearchResult(
            title=str(item.get("title") or ""),
            link=str(item.get("link") or ""),
            snippet=(str(item.get("snippet")) if item.get("snippet") is not None else None),
        )
        for item in stored
        if isinstance(item, dict) and (item.get("link") or "")
    ]


@router.get("/{company_id}/serp-analysis", summary="SERP position analysis for the company's website")
def get_serp_analysis(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return a structured SERP snapshot derived from stored Google search data.

    Reads results_raw (organic position) and full_raw (ads/local pack counts)
    from company_search_results without making any new API calls.
    """
    from datetime import datetime, timezone
    from urllib.parse import urlparse
    from app.services.scoring.scoring import classify_domain, compute_seo_visibility_score, find_organic_position

    db_company = crud.get_company(db, company_id)
    if not db_company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    def _domain(url: str | None) -> str:
        if not url:
            return ""
        try:
            return urlparse(url).netloc.lower().removeprefix("www.")
        except Exception:
            return ""

    search_result = csr_crud.get_search_result(db, company_id)

    # Organic results (each has a `position` field = 0-based Google rank)
    organic_results: list[dict] = (
        search_result.results_raw if search_result and isinstance(search_result.results_raw, list) else []
    )

    # Sort by original Google rank; results without `position` go to end
    has_positions = any(r.get("position") is not None for r in organic_results)
    organic_by_rank = sorted(organic_results, key=lambda r: r.get("position", 9999)) if has_positions else organic_results

    # Full raw for ads and SERP features
    ads_count = 0
    ads_list: list[dict] = []
    has_local_pack = False
    local_count = 0
    has_knowledge_graph = False

    full = search_result.full_raw if search_result and isinstance(search_result.full_raw, dict) else None
    if full:
        ads = full.get("ads") or full.get("paid_results") or []
        if isinstance(ads, list):
            ads_count = len(ads)
            ads_list = [{"title": a.get("title", ""), "link": a.get("link", "")} for a in ads[:5]]
        local = full.get("places") or full.get("local_results") or []
        if isinstance(local, list):
            has_local_pack = bool(local)
            local_count = len(local)
        has_knowledge_graph = bool(full.get("knowledgeGraph") or full.get("knowledge_graph"))

    # Find company URL's organic position
    company_url = db_company.website_url
    organic_position = find_organic_position(organic_results, company_url)

    # Organic results ranked above the company's own website
    organic_above: list[dict] = []
    if organic_position is not None:
        for r in organic_by_rank:
            pos = r.get("position")
            if pos is None or pos + 1 >= organic_position:
                break
            link = r.get("link", "")
            organic_above.append({
                "title": r.get("title", ""),
                "link": link,
                "position": pos + 1,
                "type": classify_domain(link),
            })

    search_query: str | None = None
    if search_result and isinstance(search_result.params, dict):
        search_query = search_result.params.get("q")

    seo_score = compute_seo_visibility_score(
        organic_position,
        ads_count=ads_count,
        has_local_pack=has_local_pack,
        has_knowledge_graph=has_knowledge_graph,
    )
    if seo_score != db_company.seo_visibility_score:
        db_company.seo_visibility_score = seo_score
        db_company.seo_visibility_computed_at = datetime.now(timezone.utc)
        db.commit()

    return {
        "company_url": company_url,
        "search_query": search_query,
        "organic_position": organic_position,
        "total_organic": len(organic_results),
        "ads_count": ads_count,
        "ads": ads_list,
        "has_local_pack": has_local_pack,
        "local_count": local_count,
        "has_knowledge_graph": has_knowledge_graph,
        "organic_above": organic_above,
        "seo_visibility_score": seo_score,
        "searched_at": search_result.searched_at.isoformat() if search_result and search_result.searched_at else None,
    }


@router.post(
    "/{company_id}/noga-v2-explain",
    summary="Enqueue NOGA explain job for a company (superadmin only)",
    status_code=status.HTTP_202_ACCEPTED,
)
def noga_v2_explain_enqueue(
    company_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not current_user.is_superadmin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Superadmin only")
    db_company = crud.get_company(db, company_id)
    if not db_company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    job = enqueue_job(
        request.app,
        job_type="noga_v2_explain",
        label=f"NOGA explain: {db_company.name}",
        params={"company_id": company_id},
        db=db,
        org_id=None,
        user_id=current_user.id,
    )
    return {"job_id": job.id, "status": job.status}


@router.get(
    "/{company_id}/noga-v2-explain/{job_id}",
    summary="Get NOGA explain job result (superadmin only)",
)
def noga_v2_explain_result(
    company_id: int,
    job_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    import json as _json
    if not current_user.is_superadmin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Superadmin only")
    job = crud.get_job(db, job_id)
    if not job or job.job_type != "noga_v2_explain":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    result = _json.loads(job.stats_json) if job.stats_json else None
    return {
        "job_id": job_id,
        "status": job.status,
        "result": result if job.status == "completed" else None,
        "error": job.error if job.status == "failed" else None,
    }


class CompanyWebsiteSelect(BaseModel):
    link: str


@router.patch(
    "/{company_id}/website",
    response_model=CompanyRead,
    summary="Select the company's website from stored Google results",
)
def select_company_website(
    company_id: int,
    body: CompanyWebsiteSelect,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    db_company = crud.get_company(db, company_id)
    if not db_company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    search_result = csr_crud.get_search_result(db, company_id)
    if not search_result or not search_result.results_raw:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No stored Google results for this company")

    wanted = (body.link or "").strip()
    if not wanted:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="link is required")

    stored = search_result.results_raw
    match: dict | None = next((r for r in stored if (r.get("link") or "").strip() == wanted), None)
    if match is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Selected link not found in stored results")

    score = match.get("score")
    web_score = int(score) if isinstance(score, (int, float)) else None
    social_media_only = is_social_lead_domain(wanted)

    old_values = {f: getattr(db_company, f) for f in (
        "website_url", "review_status", "contact_status",
        "contact_name", "contact_email", "contact_phone", "tags",
    )}

    updated = crud.update_company(
        db,
        db_company,
        CompanyUpdate(
            website_url=wanted,
            web_score=web_score,
            social_media_only=social_media_only,
        ),
    )
    _clear_noga_cache()
    new_values = {
        "website_url": wanted,
        "web_score": web_score,
        "social_media_only": social_media_only,
    }
    crud.record_company_changes(
        db,
        company_id=company_id,
        user_id=current_user.id,
        old_values=old_values,
        new_values=new_values,
    )
    log_activity(
        db, action="company_website_set",
        user_id=current_user.id, org_id=current_user.org_id,
        resource_type="company", resource_id=company_id,
        meta={"url": wanted},
    )
    db.commit()
    return updated


@router.get("/{company_id}/simap-awards", summary="Get SIMAP contract awards for a company")
def get_company_simap_awards(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Return all SIMAP contract award records where this company, or one of its
    branch offices (Zweigniederlassungen), was a winning vendor."""
    db_company = crud.get_company(db, company_id)
    if not db_company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    branch_names = _resolve_branch_company_ids(db, db_company)
    vendor_company_ids = [company_id, *branch_names.keys()]

    rows = db.execute(
        select(SimapAwardVendor)
        .where(SimapAwardVendor.company_id.in_(vendor_company_ids))
        .options(joinedload(SimapAwardVendor.award))
        .order_by(SimapAwardVendor.id.desc())
    ).scalars().all()

    result = []
    for v in rows:
        a = v.award
        result.append({
            "id": a.id,
            # Present only when the award was won by a branch office, not this company itself.
            "via_company_id": v.company_id if v.company_id != company_id else None,
            "via_company_name": branch_names.get(v.company_id) if v.company_id != company_id else None,
            "publication_date": a.publication_date.isoformat() if a.publication_date else None,
            "award_decision_date": a.award_decision_date.isoformat() if a.award_decision_date else None,
            "title_de": a.title_de,
            "title_fr": a.title_fr,
            "title_it": a.title_it,
            "best_title": a.best_title(),
            "proc_office_name_de": a.proc_office_name_de,
            "proc_office_name_fr": a.proc_office_name_fr,
            "proc_office_name_it": a.proc_office_name_it,
            "best_proc_office": a.best_proc_office(),
            "pub_type": a.pub_type,
            "process_type": a.process_type,
            "project_type": a.project_type,
            "project_subtype": a.project_subtype,
            "cpv_code": a.cpv_code,
            "order_description_de": a.order_description_de,
            "order_description_fr": a.order_description_fr,
            "order_description_it": a.order_description_it,
            "number_of_submissions": a.number_of_submissions,
            "lot_number": a.lot_number,
            "lot_title_de": a.lot_title_de,
            "lot_title_fr": a.lot_title_fr,
            "lot_title_it": a.lot_title_it,
            "project_number": a.project_number,
            "publication_number": a.publication_number,
            "simap_project_id": a.simap_project_id,
            "simap_publication_id": a.simap_publication_id,
            # Vendor-specific fields for this company
            "price": float(v.price) if v.price is not None else None,
            "price_currency": v.price_currency,
            "rank": v.rank,
            # Total price range (when individual price is not set)
            "total_price_selection": a.total_price_selection,
            "total_price_range_min": float(a.total_price_range_min) if a.total_price_range_min is not None else None,
            "total_price_range_max": float(a.total_price_range_max) if a.total_price_range_max is not None else None,
            "total_price_currency": a.total_price_currency,
        })

    return result


@router.get("/{company_id}/web-extract", summary="Get crawled-website structured extract for a company")
def get_company_web_extract(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return the best web_extract row plus per-page crawl coverage (POC / debug view).

    The "best" extract is the highest-confidence row across all URL candidates
    crawled for this company. `pages` lists every crawled page (any candidate) so
    crawl coverage and content depth can be inspected.
    """
    db_company = crud.get_company(db, company_id)
    if not db_company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    extract = crawler_crud.get_best_web_extract(db, company_id)
    candidate_count = db.execute(
        select(func.count())
        .select_from(CompanyWebExtract)
        .where(CompanyWebExtract.company_id == company_id)
    ).scalar() or 0

    extract_out: dict[str, Any] | None = None
    if extract is not None:
        candidate = db.get(CompanyUrlCandidate, extract.url_candidate_id)
        web_uid = (extract.uid or "").replace(" ", "").upper() or None
        zefix_uid = (db_company.uid or "").replace(" ", "").upper() or None
        extract_out = {
            "url_candidate_id": extract.url_candidate_id,
            "url": candidate.url if candidate else None,
            "title": candidate.title if candidate else None,
            "emails": extract.emails or [],
            "phones": extract.phones or [],
            "socials": extract.socials or {},
            "address": extract.address,
            "uid": extract.uid,
            "uid_matches_zefix": (web_uid == zefix_uid) if (web_uid and zefix_uid) else None,
            "name_address_verified": bool(extract.name_address_verified),
            "persons": extract.persons or [],
            "persons_struct": extract.persons_struct or [],
            "languages": extract.languages or [],
            "description": extract.description,
            "about_text": extract.about_text,
            "service_keywords": extract.service_keywords or [],
            "services_struct": extract.services_struct or [],
            "extraction_method": extract.extraction_method,
            "confidence": extract.confidence,
            "evidence": extract.evidence or [],
            "identity_category": extract.identity_category,
            "identity_probability": extract.identity_probability,
            "page_count": extract.page_count,
            "extracted_at": extract.extracted_at.isoformat() if extract.extracted_at else None,
        }

    pages = crawler_crud.get_page_inventory(db, company_id)
    pages_out = [
        {
            "page_type": p.page_type,
            "url": p.url,
            "final_url": p.final_url,
            "http_status": p.http_status,
            "lang": p.lang,
            "word_count": p.word_count,
            "image_count": p.image_count,
            "video_count": p.video_count,
            "has_contact_form": p.has_contact_form,
            "has_html": p.s3_key_html is not None,
            "crawled": p.crawled,
            "needs_extraction": p.needs_extraction,
            "discovered_via": p.discovered_via,
            "crawled_at": p.crawled_at.isoformat() if p.crawled_at else None,
        }
        for p in pages
    ]

    # Crawl phase drives the UI's "identity confirmed, content still coming"
    # state: after phase A the URL is verified and worth showing, but the
    # content fields (services, team, about) are genuinely not collected yet —
    # which is different from "we crawled the site and found nothing".
    crawl_state = db.get(CompanyCrawlState, company_id)

    return {
        "extract": extract_out,
        "pages": pages_out,
        "candidate_count": int(candidate_count),
        "crawl_phase": crawl_state.crawl_phase if crawl_state else None,
        "crawl_status": crawl_state.crawl_status if crawl_state else None,
    }


@router.get("/{company_id}/web-extracts", summary="All URL candidate extracts for a company")
def get_all_web_extracts(
    company_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Return all extract rows for a company, one per URL candidate, ordered by confidence desc."""
    db_company = crud.get_company(db, company_id)
    if not db_company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    extracts = (
        db.query(CompanyWebExtract)
        .filter(CompanyWebExtract.company_id == company_id)
        .order_by(
            CompanyWebExtract.confidence.desc().nulls_last(),
            CompanyWebExtract.extracted_at.desc(),
        )
        .all()
    )
    result = []
    for ex in extracts:
        candidate = db.get(CompanyUrlCandidate, ex.url_candidate_id)
        result.append({
            "url_candidate_id": ex.url_candidate_id,
            "url": candidate.url if candidate else None,
            "candidate_status": candidate.status if candidate else None,
            "emails": ex.emails or [],
            "phones": ex.phones or [],
            "uid": ex.uid,
            "uid_matches_zefix": ex.uid_matches_zefix,
            "name_address_verified": bool(ex.name_address_verified),
            "confidence": ex.confidence,
            "identity_category": ex.identity_category,
            "extraction_method": ex.extraction_method,
            "page_count": ex.page_count,
            "review_flag": ex.review_flag,
            "extracted_at": ex.extracted_at.isoformat() if ex.extracted_at else None,
        })
    return result


@router.post("/{company_id}/web-extracts/{url_candidate_id}/promote", summary="Promote a URL candidate to best extract")
def promote_web_extract(
    company_id: int,
    url_candidate_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Switch the selected URL candidate to the given one and reset others to pending."""
    db_company = crud.get_company(db, company_id)
    if not db_company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    extract = (
        db.query(CompanyWebExtract)
        .filter(
            CompanyWebExtract.company_id == company_id,
            CompanyWebExtract.url_candidate_id == url_candidate_id,
        )
        .first()
    )
    if not extract:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Extract not found for this candidate")

    # Switch URL candidate selection
    candidate = crawler_crud.switch_selected_candidate(db, company_id, url_candidate_id)
    if candidate is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="URL candidate not found")

    # Clear review_flag on the promoted extract
    extract.review_flag = None
    db.flush()
    db.commit()
    return {"company_id": company_id, "url_candidate_id": url_candidate_id, "url": candidate.url}


@router.delete("/{company_id}/web-extracts/{url_candidate_id}", summary="Discard an extract / reject its URL candidate")
def discard_web_extract(
    company_id: int,
    url_candidate_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Delete the extract row and mark the URL candidate as rejected."""
    from app.crud.crawler import reject_url_candidate
    db_company = crud.get_company(db, company_id)
    if not db_company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    extract = (
        db.query(CompanyWebExtract)
        .filter(
            CompanyWebExtract.company_id == company_id,
            CompanyWebExtract.url_candidate_id == url_candidate_id,
        )
        .first()
    )
    if extract:
        db.delete(extract)
    reject_url_candidate(db, url_candidate_id)
    db.commit()
    return {"company_id": company_id, "url_candidate_id": url_candidate_id, "discarded": True}
