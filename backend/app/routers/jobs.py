from __future__ import annotations

import json
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from .. import job_fit
from ..db import get_db
from ..models import Job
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
