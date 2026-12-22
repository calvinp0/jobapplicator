"""Endpoints of the apply screen: what to copy into a form, and what was sent."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from .. import application_form as forms
from .. import apply_kit as kit
from ..db import get_db
from ..models import Application, ApplicationQuestion, Job
from ..resume_export import media_type_for
from ..schemas import JobRead
from .application_form import answer_context

router = APIRouter(prefix="/jobs/{job_id}", tags=["apply-kit"])


class QuestionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    question: str
    answer: str
    status: str
    reason: str


class SentResumeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    source: str
    size: int
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class KitFile(BaseModel):
    key: str
    name: str
    label: str


class ApplyKitRead(BaseModel):
    job: JobRead
    platform: Optional[str]
    resume_files: list[KitFile]
    attachments: list[str]
    edited_name: Optional[str]
    sent: Optional[SentResumeRead]
    personal: dict[str, Any]
    links: dict[str, Any]
    work_experience: list[dict[str, Any]]
    education: list[dict[str, Any]]
    languages: list[Any]
    skills: list[Any]
    questions: list[QuestionRead]
    warnings: list[str]


class QuestionCreate(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    options: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("question")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Paste a question first.")
        return value.strip()


class AnswerUpdate(BaseModel):
    answer: str = Field(..., max_length=20000)


class SentResumeWrite(BaseModel):
    file: str


class FinishOnPc(BaseModel):
    on: bool


def _http(exc: Exception) -> HTTPException:
    return HTTPException(getattr(exc, "status", 422), str(exc))


def _job(db: Session, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return job


def _profile() -> dict[str, Any]:
    try:
        return forms.load_profile()
    except forms.ApplicationFormError as exc:
        raise _http(exc) from exc


def sent_snapshot(db: Session, job: Job, key: str) -> kit.Snapshot:
    try:
        return kit.snapshot(db, job, key, _profile())
    except kit.ApplyKitError as exc:
        raise _http(exc) from exc


def submitted_application(job: Job) -> Application:
    """The application ``Job.applied_at`` speaks of."""
    sent = [a for a in job.applications if a.submitted_at is not None]
    if not sent:
        raise HTTPException(409, "This job is not marked as applied to.")
    return min(sent, key=lambda a: a.submitted_at)


@router.get("/apply-kit", response_model=ApplyKitRead)
def get_apply_kit(job_id: str, db: Session = Depends(get_db)) -> ApplyKitRead:
    job = _job(db, job_id)
    warnings: list[str] = []
    try:
        profile = forms.load_profile()
    except forms.ApplicationFormError as exc:
        profile, warnings = {}, [str(exc)]
    source = kit.resume_source(db, job, profile)
    edited = kit.edited_file(db, job.id)
    document, note = kit.form_document(db, job, source)
    facts = kit.form_facts(document, profile)
    warnings += [w for w in (source.warning, note) if w] + facts.pop("warnings")
    sent = kit.sent_file(db, job.id)
    questions = (
        db.query(ApplicationQuestion)
        .filter(ApplicationQuestion.job_id == job.id)
        .order_by(ApplicationQuestion.created_at.desc())
        .all()
    )
    return ApplyKitRead(
        job=JobRead.model_validate(job),
        platform=forms.form_platform(job.external_url or ""),
        resume_files=kit.list_resume_files(source, edited),
        attachments=[a["name"] for a in forms.attachments(profile)],
        edited_name=edited.name if edited is not None else None,
        sent=SentResumeRead.model_validate(sent) if sent is not None else None,
        questions=[QuestionRead.model_validate(q) for q in questions],
        warnings=warnings,
        **facts,
    )


@router.get("/apply-kit/files/{key}")
def get_resume_file(job_id: str, key: str, db: Session = Depends(get_db)) -> FileResponse:
    try:
        path, name = kit.resume_file(db, _job(db, job_id), key, _profile())
    except kit.ApplyKitError as exc:
        raise _http(exc) from exc
    return FileResponse(path, media_type=media_type_for(path.name), filename=name)


@router.get("/apply-kit/attachments/{name}")
def get_attachment(job_id: str, name: str, db: Session = Depends(get_db)) -> FileResponse:
    _job(db, job_id)
    for item in forms.attachments(_profile()):
        if item["name"] == name:
            return FileResponse(item["path"], filename=name)
    raise HTTPException(404, "There is no such attachment.")


@router.post("/edited-resume", status_code=status.HTTP_204_NO_CONTENT)
def upload_edited_resume(
    job_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)
) -> Response:
    job = _job(db, job_id)
    data = file.file.read(kit.MAX_UPLOAD_BYTES + 1)
    try:
        kit.save_edited(db, job, file.filename or "", data)
    except kit.ApplyKitError as exc:
        raise _http(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/edited-resume", status_code=status.HTTP_204_NO_CONTENT)
def remove_edited_resume(job_id: str, db: Session = Depends(get_db)) -> Response:
    kit.delete_edited(db, _job(db, job_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- What was sent ----


@router.get("/sent-resume", response_model=Optional[SentResumeRead])
def get_sent_resume(job_id: str, db: Session = Depends(get_db)):
    return kit.sent_file(db, _job(db, job_id).id)


@router.get("/sent-resume/file")
def get_sent_resume_file(job_id: str, db: Session = Depends(get_db)) -> FileResponse:
    row = kit.sent_file(db, _job(db, job_id).id)
    if row is None or not kit.stored_path(row).is_file():
        raise HTTPException(404, "No sent resume is kept for this job.")
    return FileResponse(kit.stored_path(row), media_type=media_type_for(row.path), filename=row.name)


@router.put("/sent-resume", response_model=SentResumeRead)
def set_sent_resume(job_id: str, body: SentResumeWrite, db: Session = Depends(get_db)):
    """Say, or correct, which file went with an application already recorded."""
    job = _job(db, job_id)
    application = submitted_application(job)
    return kit.record_sent(db, application, sent_snapshot(db, job, body.file))


@router.delete("/sent-resume", status_code=status.HTTP_204_NO_CONTENT)
def remove_sent_resume(job_id: str, db: Session = Depends(get_db)) -> Response:
    kit.forget_sent(db, submitted_application(_job(db, job_id)))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- Questions ----


@router.post("/questions", response_model=QuestionRead, status_code=status.HTTP_201_CREATED)
def ask_question(job_id: str, body: QuestionCreate, db: Session = Depends(get_db)):
    """Draft an answer to one question copied from the form, and save it.

    The same rules as the extension: fixed answers first, and personal
    questions never reach a model.
    """
    job = _job(db, job_id)
    profile = _profile()
    document, _ = kit.form_document(db, job, kit.resume_source(db, job, profile))
    context = answer_context(job, document, profile)
    db.rollback()  # the model call takes a while: hold no transaction open
    result = forms.answer_fields(
        [{"id": "q", "label": body.question, "type": "text", "options": body.options}],
        profile=profile,
        context=context,
    )[0]
    row = ApplicationQuestion(
        job_id=job_id,
        question=body.question,
        answer=result["value"] or "",
        status=result["status"],
        reason=result["reason"],
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _question(db: Session, job_id: str, question_id: str) -> ApplicationQuestion:
    row = db.get(ApplicationQuestion, question_id)
    if row is None or row.job_id != job_id:
        raise HTTPException(404, "There is no such question.")
    return row


@router.put("/questions/{question_id}", response_model=QuestionRead)
def edit_answer(job_id: str, question_id: str, body: AnswerUpdate, db: Session = Depends(get_db)):
    row = _question(db, job_id, question_id)
    if row.answer != body.answer:
        row.answer, row.status, row.reason = body.answer, "edited", ""
        db.commit()
        db.refresh(row)
    return row


@router.delete("/questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_question(job_id: str, question_id: str, db: Session = Depends(get_db)) -> Response:
    db.delete(_question(db, job_id, question_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- Left for the computer ----


@router.put("/finish-on-pc", response_model=JobRead)
def set_finish_on_pc(job_id: str, body: FinishOnPc, db: Session = Depends(get_db)) -> Job:
    job = _job(db, job_id)
    if body.on and job.applied_at is not None:
        raise HTTPException(409, "This job is already marked as applied to.")
    job.finish_on_pc_at = (job.finish_on_pc_at or datetime.now(timezone.utc)) if body.on else None
    db.commit()
    db.refresh(job)
    return job
