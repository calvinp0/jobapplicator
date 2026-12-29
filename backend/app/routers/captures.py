from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Job, JobCapture
from ..schemas import (
    JobCaptureConfirm,
    JobCaptureCreate,
    JobCaptureCreateResponse,
    JobCaptureRead,
    JobRead,
)
from ..url_canonicalizer import canonicalize_job_url

router = APIRouter(prefix="/captures", tags=["captures"])


# Fields required for a capture to skip manual review and auto-confirm into a
# Job. Location is intentionally excluded — remote roles legitimately omit it.
_AUTO_CONFIRM_REQUIRED_FIELDS = ("title", "company", "external_url", "description_text")


def _is_complete(capture: JobCapture) -> bool:
    for field_name in _AUTO_CONFIRM_REQUIRED_FIELDS:
        value = getattr(capture, field_name, None)
        if value is None or not str(value).strip():
            return False
    return True


def _find_job_by_url(db: Session, external_url: Optional[str]) -> Optional[Job]:
    if not external_url:
        return None
    # Dedup on canonical_url first — that is the stable identity post-task
    # 110 — then fall back to external_url for historical rows that
    # pre-date the split.
    by_canonical = (
        db.query(Job).filter(Job.canonical_url == external_url).first()
    )
    if by_canonical is not None:
        return by_canonical
    return db.query(Job).filter(Job.external_url == external_url).first()


def _job_from_capture(capture: JobCapture) -> Job:
    assert capture.company is not None and capture.title is not None
    return Job(
        source_platform=capture.source_platform,
        external_url=capture.external_url,
        source_url=capture.source_url,
        canonical_url=capture.canonical_url,
        external_job_id=capture.external_job_id,
        company=capture.company.strip(),
        title=capture.title.strip(),
        location=capture.location.strip() if capture.location else None,
        description_text=capture.description_text.strip(),
        application_method=(
            capture.application_method.strip()
            if capture.application_method
            else None
        ),
        created_from_capture_id=capture.id,
    )


# Capture methods filed by software rather than by the operator: a board run
# (``ats_board_poll``), a JSearch search (``aggregator_search``), an operator import (``operator_import``) and a Gmail
# alert check (``gmail_job_alert``). A hand capture of the same posting fills
# such a row in instead of adding a second one. Kept as literals because
# importing the discovery modules here would bind them before the test
# fixture reloads this module; a test keeps them equal to their sources.
_SOFTWARE_CAPTURE_METHODS = ("ats_board_poll", "aggregator_search", "operator_import", "gmail_job_alert", "chat_share", "job_site_page")

_DISMISSED_DETAIL = "You dismissed this posting in JobApplicator. Nothing was captured."


def _nonblank(value: Optional[str]) -> bool:
    return value is not None and bool(str(value).strip())


def _find_job_by_key(
    db: Session, source_platform: Optional[str], external_job_id: Optional[str]
) -> Optional[Job]:
    """Oldest Job with this (source_platform, external_job_id), if the id is set."""
    if not _nonblank(external_job_id) or not source_platform:
        return None
    return (
        db.query(Job)
        .filter(
            Job.source_platform == source_platform,
            Job.external_job_id == external_job_id,
        )
        .order_by(Job.created_at, Job.id)
        .first()
    )


def _find_existing_job(
    db: Session,
    source_platform: Optional[str],
    external_job_id: Optional[str],
    external_url: Optional[str],
) -> Optional[Job]:
    """A Job for this posting: by provider and id first, then by URL."""
    return _find_job_by_key(db, source_platform, external_job_id) or _find_job_by_url(
        db, external_url
    )


def _matching_captures(
    db: Session,
    source_platform: Optional[str],
    external_job_id: Optional[str],
    canonical_url: Optional[str],
) -> list[JobCapture]:
    """Captures of the same posting, oldest first.

    Matches on (source_platform, external_job_id) when the id is set. When that
    finds nothing, or the id is blank, matches on the canonical URL.
    """
    if _nonblank(external_job_id) and source_platform:
        by_key = (
            db.query(JobCapture)
            .filter(
                JobCapture.source_platform == source_platform,
                JobCapture.external_job_id == external_job_id,
            )
            .order_by(JobCapture.created_at, JobCapture.id)
            .all()
        )
        if by_key:
            return by_key
    if not canonical_url:
        return []
    return (
        db.query(JobCapture)
        .filter(JobCapture.canonical_url == canonical_url)
        .order_by(JobCapture.created_at, JobCapture.id)
        .all()
    )


def _apply_auto_confirm(
    db: Session, capture: JobCapture
) -> tuple[bool, Optional[str], bool]:
    """Promote a complete capture; returns (auto_confirmed, job_id, job_reused)."""
    if not _is_complete(capture):
        return False, None, False
    existing = _find_job_by_url(db, capture.external_url)
    if existing is not None:
        # Same URL captured before — reuse the existing Job rather than
        # producing a duplicate. We intentionally do not rewrite the
        # original Job.created_from_capture_id; the FK stays pointed at
        # whichever capture first promoted the URL.
        capture.user_confirmed = True
        return True, existing.id, True
    job = _job_from_capture(capture)
    db.add(job)
    db.flush()
    capture.user_confirmed = True
    return True, job.id, False


def _utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _fill_in(
    capture: JobCapture,
    payload: JobCaptureCreate,
    *,
    canonical_url: str,
    source_url: str,
    source_platform: Optional[str],
    external_job_id: Optional[str],
) -> None:
    """Update a software-filed capture with a hand capture of the same posting.

    Non-blank incoming text replaces the stored value; a blank one never
    clears it. URLs always take the incoming form. The (source_platform,
    external_job_id) pair is kept when the row already has an id, because it
    is the key discovery dedupes on. created_at, dismissed_at and id are not
    touched.
    """
    for name in (
        "company",
        "title",
        "location",
        "description_text",
        "application_method",
        "raw_text",
        "page_title",
        "page_text",
        "selected_text",
    ):
        incoming = getattr(payload, name)
        if _nonblank(incoming):
            setattr(capture, name, incoming)

    capture.external_url = canonical_url
    capture.canonical_url = canonical_url
    capture.source_url = source_url
    if not _nonblank(capture.external_job_id):
        capture.external_job_id = external_job_id
        capture.source_platform = source_platform or capture.source_platform

    discovery: dict[str, Any] = {}
    if capture.diagnostics_json:
        try:
            stored = json.loads(capture.diagnostics_json)
        except ValueError:
            stored = None
        if isinstance(stored, dict):
            discovery.update(stored)
    discovery["capture_method"] = capture.capture_method
    discovery["captured_at"] = _utc_iso(capture.captured_at)
    capture.diagnostics_json = json.dumps(
        {**(payload.diagnostics or {}), "discovery": discovery},
        ensure_ascii=False,
    )

    capture.capture_method = payload.capture_method
    capture.captured_at = payload.captured_at or datetime.now(timezone.utc)


@router.post(
    "",
    response_model=JobCaptureCreateResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        409: {
            "description": (
                "The posting was filed by discovery and then dismissed. "
                "Nothing is written."
            )
        }
    },
)
def create_capture(
    payload: JobCaptureCreate, db: Session = Depends(get_db)
) -> JobCaptureCreateResponse | JSONResponse:
    diagnostics_json = (
        json.dumps(payload.diagnostics, ensure_ascii=False)
        if payload.diagnostics is not None
        else None
    )

    # Task 110: canonicalize the captured URL deterministically. The raw
    # URL the extension shipped is preserved as ``source_url``;
    # ``external_url`` switches to the canonical form so dedup and display
    # both operate on the clean identity. ``external_job_id`` and
    # ``source_platform`` are taken from the extension when supplied (it
    # already extracts them for LinkedIn) and otherwise filled from the
    # canonicalizer so non-LinkedIn captures still get a sensible value.
    canonical = canonicalize_job_url(payload.external_url)
    canonical_url = canonical.canonical_url
    source_url = canonical.source_url
    external_job_id = payload.external_job_id or canonical.external_job_id
    source_platform = payload.source_platform or canonical.source_platform

    # A hand capture of a posting that software already filed completes that
    # row instead of adding a second one (ADR-014 point 6).
    capture: Optional[JobCapture] = None
    filled_in = False
    candidates = _matching_captures(db, source_platform, external_job_id, canonical_url)
    if candidates and _find_existing_job(
        db, source_platform, external_job_id, canonical_url
    ) is None and not any(c.user_confirmed for c in candidates):
        software = [c for c in candidates if c.capture_method in _SOFTWARE_CAPTURE_METHODS]
        live = [c for c in software if c.dismissed_at is None]
        if live:
            # Candidates are ordered oldest first, so this is the oldest row.
            capture = live[0]
            _fill_in(
                capture,
                payload,
                canonical_url=canonical_url,
                source_url=source_url,
                source_platform=source_platform,
                external_job_id=external_job_id,
            )
            filled_in = True
        elif software:
            # Only dismissed software-filed rows match: write nothing and do
            # not un-dismiss. ``detail`` is a plain string so the extension
            # popup shows it as the failure reason.
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "detail": _DISMISSED_DETAIL,
                    "reason": "capture_dismissed",
                    "capture": jsonable_encoder(
                        JobCaptureRead.model_validate(software[0])
                    ),
                },
            )

    if capture is None:
        capture = JobCapture(
            source_platform=source_platform,
            capture_method=payload.capture_method,
            external_url=canonical_url,
            source_url=source_url,
            canonical_url=canonical_url,
            external_job_id=external_job_id,
            company=payload.company,
            title=payload.title,
            location=payload.location,
            description_text=payload.description_text or "",
            application_method=payload.application_method,
            raw_text=payload.raw_text,
            page_title=payload.page_title,
            page_text=payload.page_text,
            selected_text=payload.selected_text,
            diagnostics_json=diagnostics_json,
            captured_at=payload.captured_at or datetime.now(timezone.utc),
            user_confirmed=False,
        )
        db.add(capture)
    db.flush()

    auto_confirmed, job_id, job_reused = _apply_auto_confirm(db, capture)

    db.commit()
    db.refresh(capture)

    return JobCaptureCreateResponse.model_validate(
        {
            **JobCaptureRead.model_validate(capture).model_dump(),
            "job_id": job_id if job_id is not None else capture.job_id,
            "auto_confirmed": auto_confirmed,
            "job_reused": job_reused,
            "filled_in": filled_in,
        }
    )


@router.get("", response_model=list[JobCaptureRead])
def list_captures(
    dismissed: bool = False, db: Session = Depends(get_db)
) -> list[JobCapture]:
    """List captures, newest first. Dismissed captures are hidden by default."""
    query = db.query(JobCapture)
    if not dismissed:
        query = query.filter(JobCapture.dismissed_at.is_(None))
    return list(query.order_by(JobCapture.created_at.desc()).all())


@router.get("/{capture_id}", response_model=JobCaptureRead)
def get_capture(capture_id: str, db: Session = Depends(get_db)) -> JobCapture:
    capture = db.get(JobCapture, capture_id)
    if capture is None:
        raise HTTPException(status_code=404, detail="capture not found")
    return capture


@router.post("/{capture_id}/dismiss", response_model=JobCaptureRead)
def dismiss_capture(capture_id: str, db: Session = Depends(get_db)) -> JobCapture:
    """Reject an unconfirmed capture without creating a Job.

    Dismissing an already dismissed capture returns it unchanged. A confirmed
    capture already has (or reused) a Job and cannot be dismissed.
    """
    capture = db.get(JobCapture, capture_id)
    if capture is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"message": "Capture not found"},
        )
    if capture.user_confirmed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Capture is confirmed and cannot be dismissed",
                "capture_id": str(capture.id),
            },
        )
    if capture.dismissed_at is None:
        capture.dismissed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(capture)
    return capture


@router.post("/{capture_id}/confirm", response_model=JobRead, status_code=status.HTTP_201_CREATED)
def confirm_capture(
    capture_id: str,
    payload: JobCaptureConfirm | None = None,
    db: Session = Depends(get_db),
) -> Job:
    """Promote a JobCapture into a confirmed Job.

    Task 002 §"Capture Confirmation Behavior":
      1. Load the capture.
      2. Validate that company, title, description_text are present.
      3. Create a Job from the capture.
      4. Mark the capture as user_confirmed = True.
      5. Return the created job.

    There is one Job per posting. If a Job with the same
    (source_platform, external_job_id) or canonical URL already exists, the
    capture is marked confirmed and that Job is returned; no second Job is
    created and the Job is not modified. This is checked before the
    required-field validation, so a capture without a description can be
    linked to a Job that already has one.

    Re-confirm behavior: if the capture is already confirmed, return the
    existing Job linked via created_from_capture_id, or found by URL or key
    (idempotent). If the invariant is broken (confirmed but no linked Job),
    409. A dismissed capture cannot be confirmed (409).
    """
    capture = db.get(JobCapture, capture_id)
    if capture is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"message": "Capture not found"},
        )

    if capture.dismissed_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Capture is dismissed and cannot be confirmed",
                "capture_id": str(capture.id),
            },
        )

    if capture.user_confirmed:
        existing_job = (
            db.query(Job)
            .filter(Job.created_from_capture_id == capture.id)
            .first()
        )
        if existing_job is None:
            # Fall back to URL-based lookup for captures that were
            # auto-confirmed against a pre-existing Job (dedup case) and
            # therefore have no created_from_capture_id pointing at them.
            existing_job = _find_job_by_url(
                db, capture.external_url
            ) or _find_job_by_key(
                db, capture.source_platform, capture.external_job_id
            )
        if existing_job is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": "Capture is marked confirmed but no linked job exists",
                    "capture_id": str(capture.id),
                },
            )
        return existing_job

    if payload is not None:
        if payload.external_url is not None:
            canonical = canonicalize_job_url(payload.external_url)
            capture.external_url = canonical.canonical_url
            capture.source_url = canonical.source_url
            capture.canonical_url = canonical.canonical_url
            capture.external_job_id = (
                capture.external_job_id or canonical.external_job_id
            )
            capture.source_platform = (
                capture.source_platform or canonical.source_platform
            )
        if payload.company is not None:
            capture.company = payload.company
        if payload.title is not None:
            capture.title = payload.title
        if payload.location is not None:
            capture.location = payload.location
        if payload.description_text is not None:
            capture.description_text = payload.description_text
        if payload.application_method is not None:
            capture.application_method = payload.application_method

    existing_job = _find_existing_job(
        db,
        capture.source_platform,
        capture.external_job_id,
        capture.external_url,
    )
    if existing_job is not None:
        capture.user_confirmed = True
        db.commit()
        db.refresh(existing_job)
        return existing_job

    required_fields = {
        "company": capture.company,
        "title": capture.title,
        "description_text": capture.description_text,
    }
    missing_fields = [
        field_name
        for field_name, value in required_fields.items()
        if value is None or not str(value).strip()
    ]

    if missing_fields:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": "Missing required fields for capture confirmation",
                "missing_fields": missing_fields,
            },
        )

    job = _job_from_capture(capture)
    # A score made while the posting waited comes along, unless the
    # description it was made from was just replaced.
    if payload is None or payload.description_text is None:
        # Imported here for the same reason as the literals above.
        from ..inbox_shortlist import copy_fit

        copy_fit(capture, job)

    capture.user_confirmed = True
    db.add(job)
    db.commit()
    db.refresh(job)

    return job
