from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import company_roles, job_fit, posting_check
from ..db import get_db
from ..models import Application, ApplicationEvent, CompanyRole, EmailLink, Job
from . import apply_kit
from ..schemas import JobCreate, JobEvidenceSelectionRead, JobEvidenceSelectionUpdate, JobRead

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.post("", response_model=JobRead, status_code=status.HTTP_201_CREATED)
def create_job(payload: JobCreate, db: Session = Depends(get_db)) -> Job:
    job = Job(**payload.model_dump())
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


@router.get("", response_model=list[JobRead])
def list_jobs(
    sort: Optional[Literal["fit"]] = Query(
        None,
        description="'fit' puts scored jobs first by score; default is newest first.",
    ),
    db: Session = Depends(get_db),
) -> list[Job]:
    query = db.query(Job)
    if sort == "fit":
        return list(query.order_by(*job_fit.fit_order(Job)).all())
    return list(query.order_by(Job.created_at.desc()).all())


@router.get("/{job_id}", response_model=JobRead)
def get_job(job_id: str, db: Session = Depends(get_db)) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return job


@router.get("/{job_id}/evidence-selection", response_model=JobEvidenceSelectionRead)
def get_job_evidence_selection(
    job_id: str, db: Session = Depends(get_db)
) -> JobEvidenceSelectionRead:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return JobEvidenceSelectionRead(evidence_source_ids=job.evidence_source_ids)


@router.put("/{job_id}/evidence-selection", response_model=JobEvidenceSelectionRead)
def update_job_evidence_selection(
    job_id: str,
    payload: JobEvidenceSelectionUpdate,
    db: Session = Depends(get_db),
) -> JobEvidenceSelectionRead:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    job.evidence_selection = json.dumps(payload.evidence_source_ids)
    db.commit()
    db.refresh(job)
    return JobEvidenceSelectionRead(evidence_source_ids=job.evidence_source_ids)


@router.post("/{job_id}/score-fit", response_model=JobRead)
def score_job_fit(job_id: str, db: Session = Depends(get_db)) -> Job:
    """Score a job's fit; the request runs to completion on the server.

    The scoring does not depend on the caller staying connected: if the
    browser navigates away the result is still stored, and the job reads
    ``fit_scoring`` true until it is. A second request for a job that is being
    scored answers 409 and makes no model call.
    """
    try:
        job_fit.score_job(db, job_id)
    except job_fit.JobFitNotFound:
        raise HTTPException(status_code=404, detail="job not found") from None
    except job_fit.JobFitBusy:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "fit_scoring_in_progress",
                "message": "This job is already being scored.",
            },
        ) from None
    except job_fit.JobFitInputError as exc:
        detail: dict = {"error": exc.kind, "message": exc.message}
        if exc.missing:
            detail["missing"] = exc.missing
        if exc.skipped:
            detail["skipped"] = exc.skipped
        raise HTTPException(status_code=422, detail=detail) from None
    except job_fit.JobFitCallError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "error": "fit_scoring_failed",
                "error_kind": exc.kind,
                "message": exc.message,
            },
        ) from None
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    db.refresh(job)
    return job


# ---- Is the posting still open, and was this job applied to ----------------


def _checked(job: Job, result: tuple[str, str]) -> None:
    """Store an answer. No answer does not reopen a posting known to be gone:
    LinkedIn is never asked, so only the applicant can say one there is."""
    if result[0] == posting_check.UNKNOWN and job.posting_state == posting_check.CLOSED:
        return
    job.posting_state, job.posting_note = result[0], result[1] or None
    job.posting_checked_at = datetime.now(timezone.utc)


def _target(job: Job) -> tuple[Optional[str], Optional[str], Optional[str]]:
    return job.external_url, job.external_job_id, job.source_platform


def _check(target: tuple[Optional[str], Optional[str], Optional[str]]) -> tuple[str, str]:
    return posting_check.check(*target)


def _needs_browser(job: Job) -> bool:
    return posting_check.needs_browser(job.external_url, job.source_platform)


#: A browser's answer is asked for again after this long.
BROWSER_ANSWER_LASTS = timedelta(days=3)


def _ask_browser(job: Job, now: datetime) -> bool:
    """Whether the browser should ask about this posting. A posting that is
    gone stays gone, and a recent answer is not asked for twice: the site
    refuses a browser that asks a lot."""
    if job.applied_at is not None or not _needs_browser(job) or job.posting_state == posting_check.CLOSED:
        return False
    at = job.posting_checked_at
    if at is None or job.posting_state != posting_check.OPEN:
        return True
    return now - (at if at.tzinfo else at.replace(tzinfo=timezone.utc)) > BROWSER_ANSWER_LASTS


def _note_listed(db: Session, jobs: list[Job]) -> None:
    """Count a posting as open when a referral scan saw it on the company's list
    since it was last checked. The careers sites share their job numbers."""
    wanted = {job.external_job_id: job for job in jobs if job.external_job_id}
    if not wanted:
        return
    for role in db.query(CompanyRole).filter(
        CompanyRole.external_job_id.in_(wanted), CompanyRole.gone_at.is_(None)
    ):
        job = wanted[role.external_job_id]
        if company_roles.company_key(role.company) != company_roles.company_key(job.company):
            continue
        if job.posting_checked_at is None or role.last_seen_at > job.posting_checked_at:
            job.posting_state, job.posting_note = posting_check.OPEN, None
            job.posting_checked_at = role.last_seen_at


def _require(db: Session, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return job


@router.post("/check-postings", response_model=list[JobRead])
def check_postings(db: Session = Depends(get_db)) -> list[Job]:
    """Ask each job's site whether the posting is still up.

    Jobs already applied to are skipped: whether their posting is still up no
    longer matters. Returns every job, newest first.
    """
    jobs = list(db.query(Job).order_by(Job.created_at.desc()).all())
    todo = [job for job in jobs if job.applied_at is None and not _needs_browser(job)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        # Plain values go to the worker threads, never the session's objects.
        results = list(pool.map(_check, [_target(job) for job in todo]))
    for job, result in zip(todo, results):
        _checked(job, result)
    now = datetime.now(timezone.utc)
    _note_listed(db, [job for job in jobs if _ask_browser(job, now)])
    db.commit()
    return jobs


@router.post("/{job_id}/check-posting", response_model=JobRead)
def check_posting(job_id: str, db: Session = Depends(get_db)) -> Job:
    job = _require(db, job_id)
    # What the browser last found for a Workday job is kept, not overwritten.
    if not _needs_browser(job):
        _checked(job, _check(_target(job)))
    db.commit()
    db.refresh(job)
    return job


class AppliedWith(BaseModel):
    """Which of the apply screen's resume files was sent."""

    sent_file: Optional[str] = None


@router.post("/{job_id}/mark-applied", response_model=JobRead)
def mark_applied(
    job_id: str, payload: Optional[AppliedWith] = None, db: Session = Depends(get_db)
) -> Job:
    """Record that the applicant applied to this job, here or elsewhere.

    ``sent_file`` says which resume went with it; a copy of that exact file is
    kept. Without one, which resume was sent stays unknown: nothing is assumed.
    """
    job = _require(db, job_id)
    shot = None
    if payload is not None and payload.sent_file:
        # Read before anything is saved: a file that cannot be made stops this.
        shot = apply_kit.sent_snapshot(db, job, payload.sent_file)
    if job.applied_at is None:
        now = datetime.now(timezone.utc)
        # An application already prepared for this job is the one submitted.
        open_ones = [a for a in job.applications if a.status in ("draft", "generated", "approved")]
        application = max(open_ones, key=lambda a: a.updated_at) if open_ones else Application(job_id=job.id)
        application.status = "submitted"
        application.submitted_at = now
        job.finish_on_pc_at = None
        db.add(application)
        db.flush()
        db.add(
            ApplicationEvent(
                application_id=application.id, event_type="submitted", event_time=now, source="user"
            )
        )
        db.commit()
        db.refresh(job)
    if shot is not None:
        apply_kit.kit.record_sent(db, apply_kit.submitted_application(job), shot)
        db.refresh(job)
    return job


class PastEmail(BaseModel):
    """One email a past-application proposal found (``POST /gmail/past-applications``)."""

    message_id: str = Field(..., min_length=1, max_length=128)
    thread_id: Optional[str] = Field(default=None, max_length=128)
    subject: Optional[str] = Field(default=None, max_length=1024)
    sender: Optional[str] = Field(default=None, max_length=512)
    snippet: Optional[str] = Field(default=None, max_length=2000)
    received_at: Optional[datetime] = None
    classification: str


class PastApplicationRecord(BaseModel):
    applied_at: datetime
    emails: list[PastEmail] = Field(default_factory=list, max_length=50)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


@router.post("/{job_id}/record-past-application", response_model=JobRead)
def record_past_application(
    job_id: str, payload: PastApplicationRecord, db: Session = Depends(get_db)
) -> Job:
    """Record an application the user made earlier, with the replies Gmail found.

    The application is submitted on ``applied_at``. Each email is linked in
    the order it arrived and moves the status the way a synced email would,
    so a confirmation then a rejection leaves the application rejected. Every
    event carries the email's own time, not today's.
    """
    from ..gmail_application_classifier import CLASSIFIER_LABELS, LABEL_TO_EMAIL_LINK_STATUS
    from .applications import _EMAIL_SIDE_EFFECTS

    job = _require(db, job_id)
    if job.applied_at is not None:
        raise HTTPException(status_code=409, detail="This job is already marked applied.")
    applied_at = _utc(payload.applied_at)
    now = datetime.now(timezone.utc)
    if applied_at > now:
        raise HTTPException(status_code=422, detail="The application date is in the future.")
    for email in payload.emails:
        if email.classification not in CLASSIFIER_LABELS:
            raise HTTPException(status_code=422, detail=f"Unknown email label: {email.classification}")

    open_ones = [a for a in job.applications if a.status in ("draft", "generated", "approved")]
    application = max(open_ones, key=lambda a: a.updated_at) if open_ones else Application(job_id=job.id)
    application.status = "submitted"
    application.submitted_at = applied_at
    db.add(application)
    db.flush()
    db.add(
        ApplicationEvent(
            application_id=application.id,
            event_type="submitted",
            event_time=applied_at,
            source="user",
            notes="recorded from Gmail",
        )
    )

    linked = {link.gmail_message_id for link in application.email_links}
    emails = sorted(
        payload.emails,
        key=lambda e: (e.received_at is None, _utc(e.received_at) if e.received_at else now),
    )
    for email in emails:
        link_status = LABEL_TO_EMAIL_LINK_STATUS.get(email.classification)
        if link_status is None or email.message_id in linked:
            continue
        linked.add(email.message_id)
        received = _utc(email.received_at) if email.received_at else None
        db.add(
            EmailLink(
                application_id=application.id,
                gmail_message_id=email.message_id,
                gmail_thread_id=email.thread_id,
                subject=email.subject,
                sender=email.sender,
                snippet=email.snippet,
                received_at=received,
                classified_status=link_status,
                match_method="past_application",
                linked_by_user=True,
                evidence_json=json.dumps(
                    [{"field": "snippet", "text": (email.snippet or "")[:240],
                      "reason": "User confirmed this email belongs to a past application"}]
                ),
            )
        )
        rules = _EMAIL_SIDE_EFFECTS[link_status]
        if rules["target_status"] is not None and application.status not in rules["blocked_by"]:
            application.status = rules["target_status"]
        db.add(
            ApplicationEvent(
                application_id=application.id,
                event_type=rules["event_type"],
                event_time=received or applied_at,
                source="email",
                notes=f"past_application:{email.classification}",
            )
        )

    if payload.emails:
        application.email_search_state = "email_received"
        application.last_gmail_check_at = now
    db.commit()
    db.refresh(job)
    return job


@router.post("/{job_id}/unmark-applied", response_model=JobRead)
def unmark_applied(job_id: str, db: Session = Depends(get_db)) -> Job:
    """Undo ``mark-applied`` while nothing has happened to the application since."""
    job = _require(db, job_id)
    for application in job.applications:
        if application.submitted_at is None:
            continue
        if application.status != "submitted":
            raise HTTPException(
                status_code=409,
                detail="This application has moved on since it was submitted. Change it on its own page.",
            )
        application.submitted_at = None
        apply_kit.kit.forget_sent(db, application)
        application.status = "approved" if application.resume_version_id else "draft"
    db.commit()
    db.refresh(job)
    return job


class PostingAnswer(BaseModel):
    """What a job's site answered the applicant's browser for its posting."""

    status: int
    has_posting: bool = False
    can_apply: Optional[bool] = None


@router.get("/browser-check/postings")
def postings_for_browser(db: Session = Depends(get_db)) -> list[dict]:
    """The postings the browser should ask about now: where to ask for each."""
    jobs = db.query(Job).order_by(Job.created_at.desc()).all()
    now = datetime.now(timezone.utc)
    return [
        {
            "job_id": job.id,
            "title": job.title,
            "url": posting_check.api_url(job.external_url, job.external_job_id, job.source_platform),
        }
        for job in jobs
        if _ask_browser(job, now)
    ]


@router.post("/{job_id}/posting-answer", response_model=JobRead)
def posting_answer(job_id: str, body: PostingAnswer, db: Session = Depends(get_db)) -> Job:
    job = _require(db, job_id)
    _checked(job, posting_check.from_browser(body.status, body.has_posting, body.can_apply))
    db.commit()
    db.refresh(job)
    return job
