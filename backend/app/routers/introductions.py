"""Your connections, and the introductions you ask them for (ADR-019)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import func
from sqlalchemy.orm import Session
from typing_extensions import Annotated

from .. import introductions
from ..db import get_db
from ..models import Contact, Introducer, Introduction, Job

router = APIRouter(tags=["introductions"])

Status = Literal["to_ask", "asked", "introduced", "no"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
MaybeName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=256)]
Line = Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class ConnectionsFile(BaseModel):
    csv: str = Field(min_length=1, max_length=introductions.MAX_CSV_CHARS)


class IntroducerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    link: str = Field(min_length=1, max_length=4096)


class IntroductionCreate(BaseModel):
    """Give ``job_id``, or ``company`` for an ask about the company alone."""

    model_config = ConfigDict(extra="forbid")

    job_id: Optional[str] = None
    company: Line = ""
    connector_name: Name
    direct: bool = False
    employee_name: MaybeName = ""
    employee_position: Line = ""


class IntroductionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Optional[Status] = None
    note: Optional[Note] = None


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def _view(row: Introduction, job: Optional[Job]) -> dict[str, Any]:
    return {
        "id": row.id,
        "job_id": job.id if job else None,
        "job_title": job.title if job else None,
        "job_url": (job.canonical_url or job.external_url) if job else None,
        "company": row.company,
        "connector_name": row.connector_name,
        "direct": row.direct,
        "employee_name": row.employee_name,
        "employee_position": row.employee_position,
        "status": row.status,
        "status_at": _utc(row.status_at),
        "note": row.note,
    }


def _views(db: Session, rows: list[Introduction]) -> list[dict[str, Any]]:
    ids = {row.job_id for row in rows if row.job_id}
    jobs = {job.id: job for job in db.query(Job).filter(Job.id.in_(ids))} if ids else {}
    return [_view(row, jobs.get(row.job_id)) for row in rows]


def _contacts_state(db: Session) -> dict[str, Any]:
    total, imported_at = db.query(func.count(Contact.id), func.max(Contact.imported_at)).one()
    return {"total": total, "imported_at": _utc(imported_at)}


@router.get("/contacts")
def contacts(db: Session = Depends(get_db)) -> dict[str, Any]:
    return _contacts_state(db)


@router.put("/contacts")
def import_contacts(payload: ConnectionsFile, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Replace your connections with the ones in LinkedIn's file."""
    try:
        people = introductions.read_connections(payload.csv)
    except introductions.ConnectionsFileError as exc:
        raise HTTPException(status_code=422, detail={"message": str(exc)}) from exc
    introductions.replace_contacts(db, people)
    return _contacts_state(db)


@router.delete("/contacts", status_code=204)
def delete_contacts(db: Session = Depends(get_db)) -> Response:
    """Forget every imported connection. Introductions you recorded stay."""
    db.query(Contact).delete(synchronize_session=False)
    db.commit()
    return Response(status_code=204)


def _introducers(db: Session) -> list[dict[str, Any]]:
    rows = db.query(Introducer).order_by(Introducer.created_at)
    return [{"id": row.id, "name": row.name, "member_id": row.member_id} for row in rows]


@router.get("/introducers")
def list_introducers(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return _introducers(db)


@router.post("/introducers", status_code=201)
def add_introducer(payload: IntroducerCreate, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Save who a LinkedIn search is limited to. The same person again is renamed."""
    member_id = introductions.member_id_from(payload.link)
    if member_id is None:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "This link does not name one person. In LinkedIn's people search, set Connections of "
                "to that person only, show the results, and copy the whole address."
            },
        )
    row = db.query(Introducer).filter(Introducer.member_id == member_id).one_or_none()
    if row is None:
        db.add(Introducer(name=payload.name, member_id=member_id))
    else:
        row.name = payload.name
    db.commit()
    return _introducers(db)


@router.delete("/introducers/{introducer_id}", status_code=204)
def delete_introducer(introducer_id: str, db: Session = Depends(get_db)) -> Response:
    row = db.get(Introducer, introducer_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"message": "Person not found"})
    db.delete(row)
    db.commit()
    return Response(status_code=204)


def _find_job(db: Session, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail={"message": "Job not found"})
    return job


@router.get("/jobs/{job_id}/introductions")
def for_job(job_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Who you know at the job's company, and the asks you have recorded there."""
    job = _find_job(db, job_id)
    rows = [
        row
        for row in db.query(Introduction).order_by(Introduction.created_at)
        if row.job_id == job.id or introductions.same_employer(row.company, job.company) == "yes"
    ]
    return {
        "connections": _contacts_state(db)["total"],
        "contacts": introductions.contacts_at(db, job.company),
        "introductions": _views(db, rows),
        "introducers": _introducers(db),
    }


@router.get("/introductions")
def list_all(db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return _views(db, db.query(Introduction).order_by(Introduction.created_at).all())


@router.post("/introductions", status_code=201)
def create(payload: IntroductionCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    job = _find_job(db, payload.job_id) if payload.job_id else None
    company = job.company if job else payload.company
    if not company:
        raise HTTPException(status_code=422, detail={"message": "Name the job or the company the introduction is for."})
    row = Introduction(**{**payload.model_dump(), "company": company})
    db.add(row)
    db.commit()
    return _view(row, job)


def _find(db: Session, introduction_id: str) -> Introduction:
    row = db.get(Introduction, introduction_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"message": "Introduction not found"})
    return row


@router.patch("/introductions/{introduction_id}")
def update(introduction_id: str, payload: IntroductionUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _find(db, introduction_id)
    if payload.status is not None and payload.status != row.status:
        row.status = payload.status
        row.status_at = datetime.now(timezone.utc)
    if payload.note is not None:
        row.note = payload.note
    db.commit()
    return _views(db, [row])[0]


@router.delete("/introductions/{introduction_id}", status_code=204)
def delete(introduction_id: str, db: Session = Depends(get_db)) -> Response:
    db.delete(_find(db, introduction_id))
    db.commit()
    return Response(status_code=204)
