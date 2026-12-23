"""A company's referral shortlist (``app.company_roles``)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import company_roles, fit_batch, job_boards
from ..db import get_db
from ..models import CompanyRole, DiscoverySource
from .fit_batch import status_view

router = APIRouter(prefix="/company-roles", tags=["company-roles"])

#: Boards the backend reads itself for a company scan (Microsoft excepted).
SERVER_PROVIDERS = ("greenhouse", "lever", "ashby", "comeet", "eightfold", "amazon", "deloitte")
BROWSER_PROVIDERS = ("workday",)


class CompanyRequest(BaseModel):
    company: str = Field(min_length=1, max_length=512)


#: Where a picked role's referral stands, in the order it usually goes.
REFERRAL_STAGES = ("picked", "asked", "referred", "dropped")
ReferralStage = Literal["picked", "asked", "referred", "dropped"]


class RoleUpdate(BaseModel):
    """Send only what changes. ``referral_stage: null`` unpicks the role."""

    included: Optional[bool] = None
    referral_stage: Optional[ReferralStage] = None
    referral_note: Optional[str] = Field(default=None, max_length=2000)


class BrowserResult(BaseModel):
    source_id: str
    jobs: list[Any] = Field(default_factory=list, max_length=500)
    listed: list[Any] = Field(default_factory=list, max_length=2000)
    labels: list[Any] = Field(default_factory=list, max_length=50)
    stopped: Optional[int] = None


def _sources_of(db: Session, key: str) -> list[DiscoverySource]:
    return [
        source
        for source in db.query(DiscoverySource)
        .filter(DiscoverySource.enabled.is_(True))
        .order_by(DiscoverySource.created_at)
        if company_roles.company_key(source.company_name) == key
        and source.provider in SERVER_PROVIDERS + BROWSER_PROVIDERS
    ]


def _role_view(role: CompanyRole, history: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": role.id,
        "company": role.company,
        "external_job_id": role.external_job_id,
        "provider": role.provider,
        "title": role.title,
        "location": role.location,
        "url": role.url,
        "posted_at": role.posted_at,
        "has_description": bool((role.description_text or "").strip()),
        "screen_reason": role.screen_reason,
        "included": role.included,
        "fit": role.fit,
        "fit_scoring": company_roles.is_scoring(role),
        "fit_scoring_error": role.fit_scoring_error,
        "first_seen_at": role.first_seen_at,
        "last_seen_at": role.last_seen_at,
        "gone_at": role.gone_at,
        "history": history.get(role.id),
        "referral_stage": role.referral_stage,
        "referral_stage_at": role.referral_stage_at,
        "referral_note": role.referral_note,
    }


@router.get("/companies")
def list_companies(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Watched companies a scan can read, with how many roles each has."""
    companies: dict[str, dict[str, Any]] = {}
    for source in (
        db.query(DiscoverySource)
        .filter(DiscoverySource.enabled.is_(True))
        .order_by(DiscoverySource.company_name)
    ):
        if source.provider not in SERVER_PROVIDERS + BROWSER_PROVIDERS:
            continue
        key = company_roles.company_key(source.company_name)
        entry = companies.setdefault(
            key,
            {
                "key": key,
                "company": company_roles.display_name(source.company_name),
                "sources": [],
                "roles": 0,
                "scored": 0,
                "last_seen_at": None,
            },
        )
        entry["sources"].append(
            {
                "id": source.id,
                "provider": source.provider,
                "board_token": source.board_token,
                "browser": job_boards.is_browser_source(source.provider, source.board_token),
            }
        )
    for role in db.query(CompanyRole).filter(CompanyRole.gone_at.is_(None)):
        entry = companies.get(role.company_key)
        if entry is None:
            continue
        entry["roles"] += 1
        entry["scored"] += 1 if role.fit_json else 0
        seen = company_roles._utc(role.last_seen_at)
        if seen is not None and (entry["last_seen_at"] is None or seen > entry["last_seen_at"]):
            entry["last_seen_at"] = seen
    return sorted(companies.values(), key=lambda c: (-c["roles"], c["company"].lower()))


@router.get("")
def list_roles(company: str = Query(min_length=1, max_length=512), db: Session = Depends(get_db)) -> list[dict]:
    key = company_roles.company_key(company)
    history = company_roles.history(db, key)
    roles = db.query(CompanyRole).filter(CompanyRole.company_key == key).order_by(CompanyRole.title)
    return [_role_view(role, history) for role in roles]


@router.get("/picks")
def list_picks(db: Session = Depends(get_db)) -> list[dict]:
    """Every role you picked for a referral, across companies, newest change first."""
    roles = (
        db.query(CompanyRole)
        .filter(CompanyRole.referral_stage.is_not(None))
        .order_by(CompanyRole.referral_stage_at.desc())
        .all()
    )
    histories: dict[str, dict[str, dict[str, Any]]] = {}
    views = []
    for role in roles:
        if role.company_key not in histories:
            histories[role.company_key] = company_roles.history(db, role.company_key)
        views.append(_role_view(role, histories[role.company_key]))
    return views


@router.post("/scan")
def scan(payload: CompanyRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Read the company's boards the backend may read; name the Workday ones.

    Runs to completion: a large board with no descriptions in its list
    (Eightfold) takes a minute or two.
    """
    key = company_roles.company_key(payload.company)
    sources = _sources_of(db, key)
    if not sources:
        raise HTTPException(status_code=404, detail="No board for this company is on your watchlist.")
    results = [
        company_roles.scan_source(db, source)
        for source in sources
        if source.provider in SERVER_PROVIDERS
        and not job_boards.is_browser_source(source.provider, source.board_token)
    ]
    return {
        "results": results,
        "browser_source_ids": [s.id for s in sources if job_boards.is_browser_source(s.provider, s.board_token)],
    }


@router.get("/browser-plan")
def browser_plan(company: str = Query(min_length=1, max_length=512), db: Session = Depends(get_db)) -> dict:
    """What the extension reads for the company's Workday boards."""
    return company_roles.browser_plan(db, company_roles.company_key(company))


@router.post("/browser-results")
def browser_results(payload: BrowserResult, db: Session = Depends(get_db)) -> dict:
    """Store what the extension read from one Workday board."""
    source = db.get(DiscoverySource, payload.source_id)
    if source is None or not job_boards.is_browser_source(source.provider, source.board_token):
        raise HTTPException(status_code=404, detail="no source the browser reads has this id")
    return {
        "result": company_roles.record_browser_result(
            db,
            source,
            listed=[job for job in payload.listed if isinstance(job, dict)],
            jobs=[
                {**job, "description": str(job.get("description") or "")[: company_roles.MAX_DESCRIPTION_CHARS]}
                for job in payload.jobs
                if isinstance(job, dict)
            ],
            labels=[label for label in payload.labels if isinstance(label, str)],
            stopped=payload.stopped,
        )
    }


@router.post("/score", status_code=status.HTTP_202_ACCEPTED)
def score(payload: CompanyRequest, db: Session = Depends(get_db)) -> dict:
    """Queue the company's kept roles with no score, or a score older than your files."""
    key = company_roles.company_key(payload.company)
    changed = fit_batch.inputs_changed_at()
    chosen = []
    for role in db.query(CompanyRole).filter(CompanyRole.company_key == key, CompanyRole.gone_at.is_(None)):
        if not company_roles.is_kept(role) or not (role.description_text or "").strip():
            continue
        scored = company_roles._utc(role.fit_scored_at)
        if role.fit_json is None or (changed is not None and scored is not None and scored < changed):
            chosen.append(role)
    fit_batch.get_scorer().enqueue((fit_batch.KIND_ROLE, role.id, f"{role.title} · {role.company}") for role in chosen)
    return status_view(db)


@router.post("/{role_id}/job")
def make_job(role_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Make the role one of your jobs, or find the one it already is.

    Returns ``{job_id, made}``; the app then opens the job to tailor for it.
    """
    role = db.get(CompanyRole, role_id)
    if role is None:
        raise HTTPException(status_code=404, detail="role not found")
    try:
        job, made = company_roles.job_for_role(db, role)
    except company_roles.RoleNotReady as exc:
        raise HTTPException(status_code=409, detail=f"{role.title} cannot become a job: {exc}") from exc
    db.commit()
    return {"job_id": job.id, "made": made}


@router.patch("/{role_id}")
def update_role(role_id: str, payload: RoleUpdate, db: Session = Depends(get_db)) -> dict:
    """Put a role back on the shortlist or set it aside; pick it and track its referral."""
    role = db.get(CompanyRole, role_id)
    if role is None:
        raise HTTPException(status_code=404, detail="role not found")
    sent = payload.model_fields_set
    if "included" in sent and payload.included is not None:
        role.included = payload.included
    if "referral_stage" in sent and payload.referral_stage != role.referral_stage:
        role.referral_stage = payload.referral_stage
        role.referral_stage_at = datetime.now(timezone.utc) if payload.referral_stage else None
    if "referral_note" in sent:
        note = (payload.referral_note or "").strip()
        role.referral_note = note or None
    db.commit()
    db.refresh(role)
    return _role_view(role, company_roles.history(db, role.company_key))
