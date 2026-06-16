from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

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
def list_jobs(db: Session = Depends(get_db)) -> list[Job]:
    return list(db.query(Job).order_by(Job.created_at.desc()).all())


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
