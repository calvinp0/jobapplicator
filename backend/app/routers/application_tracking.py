"""After sending: cover letter drafts, interviews, offers, and what's ahead.

Recording the first interview or an offer moves the application forward
through the same ``_mark_status`` the board uses, so the timeline stage
stays server-derived (ADR-010) and the move can be undone like any other.
Nothing here sends anything (ADR-003).
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from .. import cover_letter, cover_letter_document
from ..db import get_db
from ..models import Application, CoverLetterDraft, Interview, Offer
from ..schemas import (
    CoverLetterGenerate,
    CoverLetterRead,
    CoverLetterUpdate,
    InterviewCreate,
    InterviewRead,
    InterviewUpdate,
    OfferRead,
    OfferWrite,
    UpcomingItem,
)
from .applications import _mark_status

router = APIRouter(prefix="/applications", tags=["applications"])

# Statuses that move forward when an interview or offer is recorded.
_BEFORE_INTERVIEW = {"submitted", "response_received"}
_BEFORE_OFFER = {"submitted", "response_received", "interview"}


def _application(db: Session, application_id: str) -> Application:
    app_obj = db.get(Application, application_id)
    if app_obj is None:
        raise HTTPException(status_code=404, detail="application not found")
    return app_obj


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


# ---- What's ahead -----------------------------------------------------------


@router.get("/upcoming", response_model=list[UpcomingItem])
def upcoming(
    days: int = Query(14, ge=1, le=365), db: Session = Depends(get_db)
) -> list[UpcomingItem]:
    """Scheduled interviews in the next ``days`` days, and pending offers whose
    reply-by date falls in that window or has already passed. Soonest first."""
    now = datetime.now(timezone.utc)
    until = now + timedelta(days=days)
    items: list[UpcomingItem] = []
    for interview in db.query(Interview).filter(Interview.state == "scheduled").all():
        when = _utc(interview.scheduled_at)
        if when is None or when < now - timedelta(hours=2) or when > until:
            continue
        job = interview.application.job
        items.append(
            UpcomingItem(
                kind="interview",
                application_id=interview.application_id,
                job_title=job.title,
                company=job.company,
                when=when,
                title=interview.title,
            )
        )
    for offer in db.query(Offer).filter(Offer.decision == "pending").all():
        if offer.respond_by is None:
            continue
        when = datetime.combine(offer.respond_by, time(23, 59), tzinfo=timezone.utc)
        if when > until:
            continue
        job = offer.application.job
        items.append(
            UpcomingItem(
                kind="offer_deadline",
                application_id=offer.application_id,
                job_title=job.title,
                company=job.company,
                when=when,
                day=offer.respond_by,
                title="Reply to the offer",
            )
        )
    return sorted(items, key=lambda item: item.when)


# ---- Cover letter -----------------------------------------------------------


@router.get("/{application_id}/cover-letter", response_model=CoverLetterRead)
def get_cover_letter(application_id: str, db: Session = Depends(get_db)) -> CoverLetterDraft:
    app_obj = _application(db, application_id)
    if app_obj.cover_letter is None:
        raise HTTPException(status_code=404, detail="no cover letter yet")
    return app_obj.cover_letter


@router.post("/{application_id}/cover-letter", response_model=CoverLetterRead)
def write_cover_letter(
    application_id: str,
    payload: CoverLetterGenerate | None = None,
    db: Session = Depends(get_db),
) -> CoverLetterDraft:
    """Write the letter and email; runs to completion on the server."""
    try:
        return cover_letter.draft_cover_letter(
            db, application_id, replace_edits=bool(payload and payload.replace_edits)
        )
    except cover_letter.CoverLetterNotFound:
        raise HTTPException(status_code=404, detail="application not found") from None
    except cover_letter.CoverLetterBusy:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "cover_letter_in_progress",
                "message": "A cover letter for this application is already being written.",
            },
        ) from None
    except cover_letter.CoverLetterInputError as exc:
        code = 409 if exc.kind == "edited" else 422
        raise HTTPException(
            status_code=code, detail={"error": exc.kind, "message": exc.message}
        ) from None
    except cover_letter.CoverLetterCallError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "error": "cover_letter_failed",
                "error_kind": exc.kind,
                "message": exc.message,
            },
        ) from None


@router.patch("/{application_id}/cover-letter", response_model=CoverLetterRead)
def edit_cover_letter(
    application_id: str, payload: CoverLetterUpdate, db: Session = Depends(get_db)
) -> CoverLetterDraft:
    app_obj = _application(db, application_id)
    draft = app_obj.cover_letter
    if draft is None:
        raise HTTPException(status_code=404, detail="no cover letter yet")
    changes = payload.model_dump(exclude_none=True)
    for field, value in changes.items():
        setattr(draft, field, value)
    if changes:
        draft.edited_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(draft)
    return draft


_LETTER_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}


@router.get("/{application_id}/cover-letter/file")
def download_cover_letter(
    application_id: str, kind: Literal["docx", "pdf"] = "pdf", db: Session = Depends(get_db)
) -> Response:
    """The saved letter with the resume's letterhead, ready to attach."""
    app_obj = _application(db, application_id)
    if app_obj.cover_letter is None:
        raise HTTPException(status_code=404, detail="no cover letter yet")
    try:
        content, filename = cover_letter_document.build(db, app_obj, kind)
    except cover_letter_document.NoPdf:
        raise HTTPException(
            status_code=503,
            detail={
                "error": "no_pdf",
                "message": "The PDF could not be made. Download the Word file instead.",
            },
        ) from None
    ascii_name = filename.encode("ascii", "ignore").decode()
    return Response(
        content,
        media_type=_LETTER_TYPES[kind],
        headers={
            "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
        },
    )


# ---- Interviews -------------------------------------------------------------


@router.get("/{application_id}/interviews", response_model=list[InterviewRead])
def list_interviews(application_id: str, db: Session = Depends(get_db)) -> list[Interview]:
    app_obj = _application(db, application_id)
    far = datetime.max.replace(tzinfo=timezone.utc)
    return sorted(
        app_obj.interviews,
        key=lambda i: (_utc(i.scheduled_at) or far, _utc(i.created_at) or far),
    )


@router.post(
    "/{application_id}/interviews",
    response_model=InterviewRead,
    status_code=status.HTTP_201_CREATED,
)
def add_interview(
    application_id: str, payload: InterviewCreate, db: Session = Depends(get_db)
) -> Interview:
    app_obj = _application(db, application_id)
    if app_obj.status in _BEFORE_INTERVIEW:
        _mark_status(db, application_id, "interview", "marked_interview")
    interview = Interview(
        application_id=application_id,
        title=payload.title.strip(),
        kind=payload.kind,
        scheduled_at=_utc(payload.scheduled_at),
        with_whom=payload.with_whom,
        notes=payload.notes,
    )
    db.add(interview)
    db.commit()
    db.refresh(interview)
    return interview


def _interview(db: Session, application_id: str, interview_id: str) -> Interview:
    interview = db.get(Interview, interview_id)
    if interview is None or interview.application_id != application_id:
        raise HTTPException(status_code=404, detail="interview not found")
    return interview


@router.patch("/{application_id}/interviews/{interview_id}", response_model=InterviewRead)
def update_interview(
    application_id: str,
    interview_id: str,
    payload: InterviewUpdate,
    db: Session = Depends(get_db),
) -> Interview:
    interview = _interview(db, application_id, interview_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        if field == "title" and value is None:
            continue
        setattr(interview, field, _utc(value) if field == "scheduled_at" else value)
    db.commit()
    db.refresh(interview)
    return interview


@router.delete(
    "/{application_id}/interviews/{interview_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_interview(
    application_id: str, interview_id: str, db: Session = Depends(get_db)
) -> Response:
    db.delete(_interview(db, application_id, interview_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- Offer ------------------------------------------------------------------


@router.get("/{application_id}/offer", response_model=OfferRead)
def get_offer(application_id: str, db: Session = Depends(get_db)) -> Offer:
    app_obj = _application(db, application_id)
    if app_obj.offer is None:
        raise HTTPException(status_code=404, detail="no offer recorded")
    return app_obj.offer


@router.put("/{application_id}/offer", response_model=OfferRead)
def save_offer(
    application_id: str, payload: OfferWrite, db: Session = Depends(get_db)
) -> Offer:
    app_obj = _application(db, application_id)
    if app_obj.status in _BEFORE_OFFER:
        _mark_status(db, application_id, "offer", "marked_offer")
        db.refresh(app_obj)
    offer = app_obj.offer or Offer(application_id=application_id)
    for field, value in payload.model_dump().items():
        setattr(offer, field, value)
    if app_obj.offer is None:
        db.add(offer)
    db.commit()
    db.refresh(offer)
    return offer


@router.delete("/{application_id}/offer", status_code=status.HTTP_204_NO_CONTENT)
def delete_offer(application_id: str, db: Session = Depends(get_db)) -> Response:
    app_obj = _application(db, application_id)
    if app_obj.offer is not None:
        db.delete(app_obj.offer)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
