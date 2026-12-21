"""The best of the postings waiting for review (``app.inbox_shortlist``)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from .. import inbox_shortlist
from ..db import get_db
from .fit_batch import status_view

router = APIRouter(prefix="/inbox-shortlist", tags=["inbox-shortlist"])


@router.get("")
def get_shortlist(db: Session = Depends(get_db)) -> dict:
    return inbox_shortlist.view(db)


@router.post("/score", status_code=status.HTTP_202_ACCEPTED)
def score_next(db: Session = Depends(get_db)) -> dict:
    """Queue the next postings to score; answers with the batch's status."""
    inbox_shortlist.score_next(db)
    return status_view(db)
