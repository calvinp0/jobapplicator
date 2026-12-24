"""The best of the postings waiting for review (``app.inbox_shortlist``)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .. import inbox_shortlist
from ..db import get_db
from .fit_batch import status_view

router = APIRouter(prefix="/inbox-shortlist", tags=["inbox-shortlist"])


class ScoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Only these postings; every waiting one when left out.
    only: Optional[list[str]] = Field(default=None, max_length=10_000)
    #: All that are left, not just the next batch.
    everything: bool = False


@router.get("")
def get_shortlist(db: Session = Depends(get_db)) -> dict:
    return inbox_shortlist.view(db)


@router.post("/score", status_code=status.HTTP_202_ACCEPTED)
def score_next(body: Optional[ScoreRequest] = None, db: Session = Depends(get_db)) -> dict:
    """Queue the next postings to score; answers with the batch's status."""
    body = body or ScoreRequest()
    inbox_shortlist.score_next(db, only=body.only, everything=body.everything)
    return status_view(db)
