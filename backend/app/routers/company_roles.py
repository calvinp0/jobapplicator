"""A company's referral shortlist (``app.company_roles``)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import company_roles, fit_batch
from ..db import get_db
from ..models import CompanyRole, DiscoverySource
from .fit_batch import status_view

router = APIRouter(prefix="/company-roles", tags=["company-roles"])

#: Boards the backend reads itself for a company scan.
SERVER_PROVIDERS = ("greenhouse", "lever", "ashby", "comeet", "eightfold", "amazon")
BROWSER_PROVIDERS = ("workday",)


class CompanyRequest(BaseModel):
    company: str = Field(min_length=1, max_length=512)


class RoleUpdate(BaseModel):
    included: bool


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
                "browser": source.provider in BROWSER_PROVIDERS,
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
    ]
    return {
        "results": results,
        "browser_source_ids": [s.id for s in sources if s.provider in BROWSER_PROVIDERS],
    }


@router.get("/browser-plan")
def browser_plan(company: str = Query(min_length=1, max_length=512), db: Session = Depends(get_db)) -> dict:
    """What the extension reads for the company's Workday boards."""
    return company_roles.browser_plan(db, company_roles.company_key(company))


@router.post("/browser-results")
def browser_results(payload: BrowserResult, db: Session = Depends(get_db)) -> dict:
    """Store what the extension read from one Workday board."""
    source = db.get(DiscoverySource, payload.source_id)
    if source is None or source.provider != "workday":
        raise HTTPException(status_code=404, detail="workday source not found")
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


@router.patch("/{role_id}")
def update_role(role_id: str, payload: RoleUpdate, db: Session = Depends(get_db)) -> dict:
    """Put a role the title screen set aside back on the shortlist, or set it aside."""
    role = db.get(CompanyRole, role_id)
    if role is None:
        raise HTTPException(status_code=404, detail="role not found")
    role.included = payload.included
    db.commit()
    db.refresh(role)
    return _role_view(role, company_roles.history(db, role.company_key))
