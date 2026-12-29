"""A shortlist of the postings waiting in Discover's To review list.

Three steps, cheapest first:

1. A title screen sets aside postings that plainly do not fit (sales, HR,
   people managers, chip design). They stay in the full list.
2. The rest are put in a likely order from their words alone, no model call
   (:func:`relevance`), which only decides what is scored first.
3. The next few are scored with the same call as "Score fit", in the
   background batch (``app.fit_batch``), and the best scores are the shortlist.

A score is kept on the capture and moves to the job when it is confirmed.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

from sqlalchemy.orm import Session

from . import fit_batch, job_fit
from .company_roles import screen_title
from .discovery_settings import get_discovery_filters
from .models import JobCapture

#: Capture methods software files into the To review list.
INBOX_METHODS = ("ats_board_poll", "aggregator_search", "gmail_job_alert", "operator_import", "chat_share", "job_site_page")

#: Postings one press scores. Each takes 30 to 60 seconds.
BATCH_SIZE = 20
#: Rows sent. The page shows ten, after its company and country filters.
SHORTLIST_SIZE = 100

# Boards list every department, so this goes further than the referral
# shortlist's screen. Words match at the start of a word in the title.
_INBOX_SCREEN: tuple[tuple[str, str], ...] = (
    ("account executive", "sales"),
    ("account director", "sales"),
    ("business development", "sales"),
    ("sales development", "sales"),
    ("partnership", "sales"),
    ("presales", "sales"),
    ("pre-sales", "sales"),
    ("customer success", "customer success"),
    ("marketing", "marketing"),
    ("demand generation", "marketing"),
    ("content writer", "marketing"),
    ("designer", "design"),
    ("talent acquisition", "not engineering"),
    ("payroll", "not engineering"),
    ("accountant", "not engineering"),
    ("accounting", "not engineering"),
    ("fp&a", "not engineering"),
    ("hr", "not engineering"),
    ("counsel", "not engineering"),
    ("office assistant", "not engineering"),
    ("product owner", "product management"),
    ("product manager", "product management"),
    ("product management", "product management"),
    ("project manager", "project management"),
    ("head of", "people manager"),
    ("vp", "people manager"),
    ("vice president", "people manager"),
    ("chief", "people manager"),
    ("team lead", "people manager"),
    ("team leader", "people manager"),
    ("group lead", "people manager"),
)


def screen(capture: Any) -> Optional[str]:
    """Why a posting is set aside by its title, or ``None`` to keep it."""
    text = (capture.title or "").lower()
    for words, reason in _INBOX_SCREEN:
        end = r"(?![a-z0-9])" if len(words) <= 4 else ""
        if re.search(r"(?<![a-z0-9])" + re.escape(words) + end, text):
            return reason
    return screen_title(capture.title)


_TECHNICAL_TITLE = re.compile(
    r"\b(engineer|developer|scientist|devops|sre|researcher|programmer|student|graduate)\b"
)
_TOO_SENIOR = re.compile(r"\b(principal|staff|architect|distinguished|lead)\b")
_YEARS = re.compile(r"\b(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?years")


def relevance(capture: Any, keywords: list[str]) -> int:
    """How soon to score a posting: higher first. Not a fit score, never shown.

    Your Discover keywords count double in the title; a technical title helps;
    a very senior title or a request for seven or more years hurts.
    """
    title = (capture.title or "").lower()
    body = (capture.description_text or "").lower()
    points = min(6, sum(1 for word in keywords if word in body))
    points += 2 * sum(1 for word in keywords if word in title)
    if _TECHNICAL_TITLE.search(title):
        points += 3
    if _TOO_SENIOR.search(title):
        points -= 3
    if any(7 <= int(years) <= 20 for years in _YEARS.findall(body)):
        points -= 2
    return points


def waiting(db: Session) -> list[JobCapture]:
    return (
        db.query(JobCapture)
        .filter(
            JobCapture.capture_method.in_(INBOX_METHODS),
            JobCapture.user_confirmed.is_(False),
            JobCapture.dismissed_at.is_(None),
            JobCapture.gone_at.is_(None),
        )
        .order_by(JobCapture.captured_at.desc())
        .all()
    )


def _is_stale(capture: JobCapture, changed: Optional[datetime]) -> bool:
    scored = fit_batch.as_utc(capture.fit_scored_at)
    return changed is not None and scored is not None and scored < changed


def to_score(db: Session, captures: list[JobCapture]) -> list[JobCapture]:
    """Kept postings that need a score, in the order to score them: never
    scored first, then scores older than your files, then ones that failed."""
    keywords = [k.lower() for k in get_discovery_filters().include_keywords]
    changed = fit_batch.inputs_changed_at()
    ranked = [
        (bool(c.fit_scoring_error), c.fit_json is not None, -relevance(c, keywords), i, c)
        for i, c in enumerate(captures)
        if (c.description_text or "").strip()
        and screen(c) is None
        and (c.fit_json is None or _is_stale(c, changed))
    ]
    ranked.sort(key=lambda row: row[:4])
    return [row[4] for row in ranked]


def _summary(capture: JobCapture) -> dict[str, Any]:
    return {
        "id": capture.id,
        "title": (capture.title or "").strip() or "Untitled job",
        "company": capture.company,
        "location": capture.location,
        "url": capture.canonical_url or capture.external_url,
    }


def _required_gaps(fit: dict[str, Any]) -> int:
    return sum(1 for r in fit.get("missing_requirements", []) if r.get("importance") == "required")


def view(db: Session) -> dict[str, Any]:
    captures = waiting(db)
    scored: list[tuple[JobCapture, dict[str, Any]]] = []
    aside = []
    for capture in captures:
        reason = screen(capture)
        if reason is not None:
            aside.append({**_summary(capture), "reason": reason})
        elif capture.fit is not None:
            scored.append((capture, capture.fit))
    worth = [(c, fit) for c, fit in scored if fit.get("verdict") != "skip"]
    worth.sort(key=lambda row: (-row[1].get("score", 0), _required_gaps(row[1])))
    pending = to_score(db, captures)
    return {
        "waiting": len(captures),
        "to_score": len(pending),
        "pending": [c.id for c in pending],
        "next_batch": min(BATCH_SIZE, len(pending)),
        "scored": len(scored),
        "skipped": len(scored) - len(worth),
        "scores": {
            c.id: {"score": fit.get("score", 0), "verdict": fit.get("verdict", "")}
            for c, fit in ((c, c.fit) for c in captures)
            if fit is not None and not (fit.get("meta") or {}).get("dry_run")
        },
        "best": [{**_summary(c), "fit": fit} for c, fit in worth[:SHORTLIST_SIZE]],
        "set_aside": aside,
    }


def score_next(db: Session, *, only: Optional[list[str]] = None, everything: bool = False) -> int:
    """Queue the next batch, or ``everything`` left; return how many were added.

    ``only`` narrows it to these postings: the ones your filters show.
    """
    chosen = to_score(db, waiting(db))
    if only is not None:
        wanted = set(only)
        chosen = [c for c in chosen if c.id in wanted]
    if not everything:
        chosen = chosen[:BATCH_SIZE]
    return fit_batch.get_scorer().enqueue(
        (fit_batch.KIND_CAPTURE, c.id, f"{c.title} · {c.company}") for c in chosen
    )


def score_capture(db: Session, capture_id: str) -> None:
    """Score one waiting posting and keep the result on it."""
    capture = db.get(JobCapture, capture_id)
    if capture is None or capture.user_confirmed or capture.dismissed_at or capture.gone_at:
        return  # decided on, or taken down, while it was queued
    try:
        fit = job_fit.evaluate_posting(db, capture)
    except Exception as exc:
        db.rollback()
        capture = db.get(JobCapture, capture_id)
        if capture is not None:
            capture.fit_scoring_error = getattr(exc, "message", None) or "Scoring stopped unexpectedly."
            db.commit()
        raise
    # Read again: you may have confirmed or dismissed it during the call.
    db.refresh(capture)
    capture.fit_json = fit.model_dump_json()
    capture.fit_scored_at = fit.scored_at
    capture.fit_scoring_error = None
    job = capture.created_job
    if job is not None and job.fit_json is None:
        copy_fit(capture, job)
    db.commit()


def copy_fit(capture: JobCapture, job: Any) -> None:
    """Give a job the score its posting already has."""
    fit = capture.fit
    if fit is None:
        return
    job.fit_json = capture.fit_json
    job.fit_score = fit.get("score")
    job.fit_verdict = fit.get("verdict")
    job.fit_scored_at = capture.fit_scored_at
