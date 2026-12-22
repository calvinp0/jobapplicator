"""Endpoints the browser extension calls to fill an application form."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import application_form as forms
from ..db import get_db
from ..models import ApplicationFill, Job
from ..run_directory import default_candidate_context_root

router = APIRouter(prefix="/application-form", tags=["application-form"])

# Answer requests in flight or recently finished, newest last. Kept in memory:
# they are worth nothing after the page they were asked for is closed.
_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="form-answers")
_REQUESTS: dict[str, Future] = {}
_LOCK = threading.Lock()
_MAX_KEPT_REQUESTS = 50

_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class FormField(BaseModel):
    id: str
    label: str
    type: str = "text"
    options: list[str] = Field(default_factory=list)
    # Text the extension found in the field but not on screen.
    hidden_text: str = ""


class AnswersRequest(BaseModel):
    external_job_id: Optional[str] = None
    url: Optional[str] = None
    fields: list[FormField]
    # The title of the form page the questions are on.
    step: str = ""


def _job_id(external_job_id: Optional[str], url: Optional[str]) -> str:
    resolved = (external_job_id or "").strip() or forms.job_id_from_url(url or "")
    if not resolved:
        raise HTTPException(
            422,
            "Give external_job_id, or a url that contains the job's requisition id.",
        )
    return resolved


def _profile() -> dict[str, Any]:
    try:
        return forms.load_profile()
    except forms.ApplicationFormError as exc:
        raise HTTPException(422, str(exc)) from exc


def _job(db: Session, external_job_id: str) -> Optional[Job]:
    return db.scalars(
        select(Job).where(Job.external_job_id == external_job_id).order_by(Job.created_at.desc())
    ).first()


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


@router.get("")
def get_form_data(
    external_job_id: Optional[str] = Query(default=None),
    url: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Work experience, education and contact details for one job's form."""
    job_id = _job_id(external_job_id, url)
    data = forms.build_form_data(job_id, profile=_profile())
    job = _job(db, job_id)
    data["job"] = (
        {"id": job.id, "title": job.title, "company": job.company} if job is not None else None
    )
    return data


@router.get("/file")
def get_file(
    name: str = Query(...),
    external_job_id: Optional[str] = Query(default=None),
    url: Optional[str] = Query(default=None),
) -> FileResponse:
    """One file to upload: the job's resume or an attachment from the profile.

    ``name`` must be a file name ``GET /application-form`` listed for this
    job, so the endpoint cannot be used to read other files.
    """
    job_id = _job_id(external_job_id, url)
    path = forms.find_file(job_id, name, _profile())
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{name} is not a file for {job_id}.")
    media_type = _MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type, filename=path.name)


def _start(work, *args, request_id: Optional[str] = None, **kwargs) -> str:
    future = _EXECUTOR.submit(work, *args, **kwargs)
    request_id = request_id or uuid.uuid4().hex
    with _LOCK:
        while len(_REQUESTS) >= _MAX_KEPT_REQUESTS:
            _REQUESTS.pop(next(iter(_REQUESTS)))
        _REQUESTS[request_id] = future
    return request_id


def _result(request_id: str, key: str) -> dict[str, Any]:
    with _LOCK:
        future = _REQUESTS.get(request_id)
    if future is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown or expired request.")
    if not future.done():
        return {"request_id": request_id, "status": "pending"}
    error = future.exception()
    if error is not None:
        return {"request_id": request_id, "status": "error", "error": str(error)}
    return {"request_id": request_id, "status": "done", key: future.result()}


class ResumeRequest(BaseModel):
    external_job_id: Optional[str] = None
    url: Optional[str] = None
    # The posting as the extension read it from the employer's site.
    title: str = ""
    company: str = ""
    location: str = ""
    job_description: str = ""


# One resume is tailored per job at a time; a second request joins the first.
_PREPARING: dict[str, str] = {}
_STAGES: dict[str, str] = {}


@router.post("/resume", status_code=status.HTTP_202_ACCEPTED)
def post_resume(body: ResumeRequest) -> dict[str, Any]:
    """Make sure the job has an exported resume, tailoring one if it has none.

    Tailoring takes minutes: poll ``GET /application-form/resume/{id}``, which
    also says what stage the work is at.
    """
    from .. import application_prepare

    job_id = _job_id(body.external_job_id, body.url)
    posting = {
        "url": (body.url or "").split("/apply")[0],
        "title": body.title,
        "company": body.company,
        "location": body.location,
        "description": body.job_description,
    }
    with _LOCK:
        request_id = _PREPARING.get(job_id)
        running = _REQUESTS.get(request_id) if request_id else None
        joined = running is not None and not running.done()
    if not joined:
        request_id = uuid.uuid4().hex
        _STAGES[request_id] = "Starting."

        def stage(text: str, rid: str = request_id) -> None:
            _STAGES[rid] = text

        _start(application_prepare.prepare_resume, job_id, posting, stage, request_id=request_id)
        with _LOCK:
            _PREPARING[job_id] = request_id
    return {"request_id": request_id, "external_job_id": job_id, "status": "pending"}


@router.get("/resume/{request_id}")
def get_resume(request_id: str) -> dict[str, Any]:
    result = _result(request_id, "result")
    if result["status"] == "pending":
        result["stage"] = _STAGES.get(request_id, "")
    else:
        _STAGES.pop(request_id, None)
    return result


def _context(db: Session, job_id: str, profile: dict[str, Any]) -> dict[str, str]:
    docx_path = forms.choose_resume_file(job_id, profile, suffix=".docx")
    return answer_context(_job(db, job_id), docx_path, profile)


def answer_context(
    job: Optional[Job], docx_path: Optional[Path], profile: dict[str, Any]
) -> dict[str, str]:
    """The facts a model may answer a form's questions from."""
    resume_text = ""
    if docx_path is not None:
        import docx

        resume_text = "\n".join(p.text for p in docx.Document(str(docx_path)).paragraphs)
    return {
        "Candidate profile": _read(default_candidate_context_root() / "candidate_profile.md"),
        "Contact details and links": json.dumps(
            {"personal": profile.get("personal") or {}, "links": profile.get("links") or {}},
            indent=1,
            ensure_ascii=False,
        ),
        "Resume being submitted": resume_text,
        "Job description": (
            f"{job.title} at {job.company}\n\n{job.description_text}" if job is not None else ""
        ),
    }


@router.post("/answers", status_code=status.HTTP_202_ACCEPTED)
def post_answers(body: AnswersRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Start answering form questions from the profile file, then from Claude.

    A model call can take a minute, which is longer than a browser extension's
    background worker may wait on one request. So this returns at once with a
    ``request_id`` and the caller polls ``GET /application-form/answers/{id}``.
    """
    job_id = _job_id(body.external_job_id, body.url)
    profile = _profile()
    fields = [f.model_dump() for f in body.fields]
    request_id = _start(
        forms.answer_fields,
        fields,
        profile=profile,
        context=_context(db, job_id, profile),
        step=body.step,
    )
    return {"request_id": request_id, "external_job_id": job_id, "status": "pending"}


@router.get("/answers/{request_id}")
def get_answers(request_id: str) -> dict[str, Any]:
    return _result(request_id, "answers")


# --------------------------------------------------------------------------
# Fills started from the app
#
# The app cannot type into an employer's page; the extension can. So the app
# records that a fill is wanted and opens the posting, the extension asks on
# each page it loads whether a fill is waiting for that job, and reports back
# how far it got.

FILL_STATES = ("requested", "filling", "needs_you", "ready", "error")
# A request nobody picked up goes stale: the tab was closed or never opened.
LAUNCH_VALID_FOR = timedelta(minutes=10)


class LaunchRequest(BaseModel):
    job_id: str


class ClaimRequest(BaseModel):
    url: str


class ProgressRequest(BaseModel):
    url: str
    state: str
    step: str = ""
    detail: str = ""


def _fill_dict(fill: ApplicationFill) -> dict[str, Any]:
    return {
        "external_job_id": fill.external_job_id,
        "job_id": fill.job_id,
        "url": fill.url,
        "state": fill.state,
        "step": fill.step,
        "detail": fill.detail,
        "requested_at": fill.requested_at.isoformat() if fill.requested_at else None,
        "updated_at": fill.updated_at.isoformat() if fill.updated_at else None,
    }


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


@router.post("/launch")
def launch_fill(body: LaunchRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Ask for a job's application to be filled; returns the page to open."""
    job = db.get(Job, body.job_id)
    if job is None:
        raise HTTPException(404, "No such job.")
    if job.applied_at is not None:
        raise HTTPException(409, "This job is marked as applied to.")
    if job.posting_state == "closed":
        raise HTTPException(409, "The posting is gone from the site, so there is nothing to apply to.")
    url = (job.external_url or "").strip()
    if not url:
        raise HTTPException(422, "This job has no link to its posting.")
    if forms.form_platform(url) is None:
        raise HTTPException(
            422,
            "Applications can be filled on Workday, Greenhouse and Lever. "
            "This job is on another site: open it and apply there yourself.",
        )
    external = forms.job_id_from_url(url) or (job.external_job_id or "").strip()
    if not external:
        raise HTTPException(422, "The job's id could not be read from its link.")
    fill = db.get(ApplicationFill, external)
    if fill is None:
        fill = ApplicationFill(external_job_id=external)
        db.add(fill)
    fill.job_id = job.id
    fill.url = url
    fill.state = "requested"
    fill.step = None
    fill.detail = None
    fill.requested_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(fill)
    return _fill_dict(fill)


@router.post("/launch/claim")
def claim_fill(body: ClaimRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Whether a fill is waiting for the job at ``url``. A fill is claimed once."""
    external = forms.job_id_from_url(body.url)
    fill = db.get(ApplicationFill, external) if external else None
    if fill is None or fill.state != "requested" or fill.requested_at is None:
        return {"start": False}
    if datetime.now(timezone.utc) - _aware(fill.requested_at) > LAUNCH_VALID_FOR:
        return {"start": False}
    fill.state = "filling"
    fill.detail = "The application page is open."
    db.commit()
    return {"start": True, "external_job_id": external}


@router.post("/progress")
def report_progress(body: ProgressRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """The extension says how far a fill got, however it was started."""
    if body.state not in FILL_STATES or body.state == "requested":
        raise HTTPException(422, f"state must be one of {', '.join(FILL_STATES[1:])}.")
    external = _job_id(None, body.url)
    fill = db.get(ApplicationFill, external)
    if fill is None:
        fill = ApplicationFill(external_job_id=external)
        job = _job(db, external)
        fill.job_id = job.id if job is not None else None
        db.add(fill)
    fill.url = fill.url or body.url
    fill.state = body.state
    fill.step = body.step[:255] or None
    fill.detail = body.detail[:2000] or None
    db.commit()
    db.refresh(fill)
    return _fill_dict(fill)


@router.get("/fills")
def list_fills(job_id: Optional[str] = Query(default=None), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Fill states, newest first; one job's when ``job_id`` is given."""
    query = select(ApplicationFill).order_by(ApplicationFill.updated_at.desc())
    if job_id:
        query = query.where(ApplicationFill.job_id == job_id)
    return [_fill_dict(fill) for fill in db.scalars(query)]
