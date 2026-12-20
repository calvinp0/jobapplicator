"""Score many jobs one after another in the background (``app.fit_batch``)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .. import fit_batch
from ..db import get_db

router = APIRouter(prefix="/fit-batch", tags=["fit-batch"])


class JobBatchRequest(BaseModel):
    #: ``unscored``: open jobs never scored. ``stale``: scores older than the
    #: last change to the candidate files.
    scope: Literal["unscored", "stale"]


def status_view(db: Session) -> dict:
    unscored, stale, changed = fit_batch.job_candidates(db)
    return {
        **fit_batch.get_scorer().status(),
        "jobs": {"unscored": len(unscored), "stale": len(stale), "inputs_changed_at": changed},
    }


@router.get("")
def get_batch(db: Session = Depends(get_db)) -> dict:
    """What the batch is doing, and how many jobs a new one would take."""
    return status_view(db)


@router.post("/jobs", status_code=status.HTTP_202_ACCEPTED)
def score_jobs(payload: JobBatchRequest, db: Session = Depends(get_db)) -> dict:
    """Queue the jobs in ``scope``; scoring starts at once, one at a time."""
    unscored, stale, _ = fit_batch.job_candidates(db)
    chosen = unscored if payload.scope == "unscored" else stale
    fit_batch.get_scorer().enqueue(
        (fit_batch.KIND_JOB, job.id, f"{job.title} · {job.company}") for job in chosen
    )
    return status_view(db)


@router.delete("")
def stop_batch(db: Session = Depends(get_db)) -> dict:
    """Drop what is still queued; the posting being scored finishes."""
    fit_batch.get_scorer().stop()
    return status_view(db)
