"""How far sent applications got, and how sending and replies moved by week.

Feeds the dashboard's funnel and week-by-week chart. Everything here is
computed from what the server already records (application status, the
application's events and its linked emails), so the frontend never derives a
stage itself (ADR-010).

"Reached" is the furthest an application has ever got, not where it is now: an
application that had an interview and was then rejected still counts as having
reached the interview. Only applications that were sent take part.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

from .models import Application

# The longest week-by-week series the dashboard asks for.
MAX_WEEKS = 52

# Levels an application can reach after it is sent, in order.
SENT, HEARD, INTERVIEW, OFFER = 1, 2, 3, 4

# Status -> the level it proves was reached.
_STATUS_LEVEL = {
    "submitted": SENT,
    "response_received": HEARD,
    "rejected": HEARD,
    "interview": INTERVIEW,
    "offer": OFFER,
}

# Event type -> the level it proves was reached. A rejection is a reply; an
# "other" email is not (the contract leaves the status alone for it).
_EVENT_LEVEL = {
    "marked_response": HEARD,
    "marked_rejected": HEARD,
    "email_rejection_received": HEARD,
    "email_next_step_received": INTERVIEW,
    "marked_interview": INTERVIEW,
    "email_offer_received": OFFER,
    "marked_offer": OFFER,
}

# Linked email classification -> level. Confirmations and "other" emails are
# not replies, matching the timeline stage the server derives.
_EMAIL_LEVEL = {
    "rejection": HEARD,
    "next_step": INTERVIEW,
    "offer": OFFER,
}


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    """SQLite hands back naive datetimes; they are stored as UTC."""
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class Progress:
    """The furthest level one sent application reached, and when it first heard back."""

    sent_at: datetime
    level: int
    heard_at: Optional[datetime]
    status: str


def application_progress(app: Application) -> Optional[Progress]:
    """Return how far ``app`` got, or ``None`` if it was never sent."""
    sent_at = _aware(app.submitted_at)
    level = _STATUS_LEVEL.get(app.status, 0)
    heard_times: list[datetime] = []

    if sent_at is None:
        # Never sent, or sent and then un-marked (unmark-applied clears
        # submitted_at but keeps the old "submitted" event).
        return None

    for event in app.events:
        event_level = _EVENT_LEVEL.get(event.event_type, 0)
        level = max(level, event_level)
        when = _aware(event.event_time)
        if event_level >= HEARD and when is not None:
            heard_times.append(when)

    for link in app.email_links:
        link_level = _EMAIL_LEVEL.get(link.classified_status or "", 0)
        level = max(level, link_level)
        when = _aware(link.received_at)
        if link_level >= HEARD and when is not None:
            heard_times.append(when)

    level = max(level, SENT)
    # When only the status says a reply came, nothing dates it: heard_at stays
    # None and the reply counts in the funnel but not in any week.
    heard_at = min(heard_times) if heard_times else None
    return Progress(sent_at=sent_at, level=level, heard_at=heard_at, status=app.status)


def _week_start(moment: datetime) -> datetime:
    day = moment.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return day - timedelta(days=day.weekday())


def build_insights(
    applications: Iterable[Application],
    *,
    days: Optional[int],
    now: Optional[datetime] = None,
    weeks: Optional[int] = None,
) -> dict:
    """Funnel over applications sent in the last ``days`` (all time when ``None``),
    plus sent and first-reply counts for each week of the same range.

    ``weeks`` defaults to the weeks the range covers; for all time, from the
    week of the first sent application (at least 4 weeks, at most
    ``MAX_WEEKS``)."""
    now = _aware(now) or datetime.now(timezone.utc)
    since = now - timedelta(days=days) if days is not None else None

    progress = [p for p in (application_progress(a) for a in applications) if p is not None]
    in_range = [p for p in progress if since is None or p.sent_at >= since]

    funnel = {
        "sent": len(in_range),
        "heard": sum(1 for p in in_range if p.level >= HEARD),
        "interview": sum(1 for p in in_range if p.level >= INTERVIEW),
        "offer": sum(1 for p in in_range if p.level >= OFFER),
        "no_reply": sum(1 for p in in_range if p.level < HEARD),
        "rejected": sum(1 for p in in_range if p.status == "rejected"),
        "withdrawn": sum(1 for p in in_range if p.status == "withdrawn"),
    }

    this_week = _week_start(now)
    if weeks is None:
        if since is not None:
            weeks = (this_week - _week_start(since)).days // 7 + 1
        elif progress:
            first = min(_week_start(p.sent_at) for p in progress)
            weeks = (this_week - first).days // 7 + 1
        else:
            weeks = 4
        weeks = max(4, min(weeks, MAX_WEEKS))
    starts = [this_week - timedelta(weeks=i) for i in range(weeks - 1, -1, -1)]
    sent_by_week = {s: 0 for s in starts}
    heard_by_week = {s: 0 for s in starts}
    # The bars use the same cut as the funnel: nothing before ``since``.
    for p in progress:
        start = _week_start(p.sent_at)
        if start in sent_by_week and (since is None or p.sent_at >= since):
            sent_by_week[start] += 1
        if p.heard_at is not None and (since is None or p.heard_at >= since):
            start = _week_start(p.heard_at)
            if start in heard_by_week:
                heard_by_week[start] += 1

    return {
        "days": days,
        "funnel": funnel,
        "weeks": [
            {
                "week_start": s.date().isoformat(),
                "sent": sent_by_week[s],
                "heard": heard_by_week[s],
            }
            for s in starts
        ],
    }
