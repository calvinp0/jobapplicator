from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import fit_batch, job_fit
from ..db import get_db
from ..models import AppSetting, ClaudeRun, DiscoveryRun, Job, JobCapture
from ..schemas import ActivityItemRead, ActivityRead, ActivitySummaryRead
from .captures import _SOFTWARE_CAPTURE_METHODS

router = APIRouter(prefix="/activity", tags=["activity"])


# Run lifecycle buckets. The actual ``ClaudeRun.status`` vocabulary today is
# ``created / running / completed / failed / imported`` (see
# ``models.CLAUDE_RUN_STATUSES``); the extra synonyms are listed so a future
# worker that emits e.g. ``queued`` / ``error`` lands in the right bucket
# without another edit here. ``created`` is deliberately NOT "running": a
# created-but-not-invoked run could sit forever and would be misleading in a
# "what is running right now" feed.
RUNNING_STATUSES = frozenset({"running", "in_progress", "queued", "started"})
ATTENTION_STATUSES = frozenset({"failed", "error", "blocked"})
RECENT_STATUSES = frozenset({"completed", "imported"})

# Bounds so a long-lived local DB doesn't return an unbounded feed. Pending
# captures are usually few, but cap them too so the popover stays compact.
_MAX_ATTENTION_RUNS = 10
_MAX_RECENT_RUNS = 6
_MAX_PENDING_CAPTURES = 20

_DETAIL_MAX_LEN = 140

CLEARED_KEY = "activity_cleared_at"


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


def _cleared_at(db: Session) -> Optional[datetime]:
    """When the user last cleared the feed; None when never, or unreadable."""
    row = db.get(AppSetting, CLEARED_KEY)
    try:
        return _utc(datetime.fromisoformat(row.value)) if row else None
    except ValueError:
        return None


def _short_detail(message: Optional[str]) -> Optional[str]:
    """First line of an error message, trimmed for a one-line popover row."""
    if not message:
        return None
    first_line = message.strip().splitlines()[0].strip() if message.strip() else ""
    if not first_line:
        return None
    if len(first_line) > _DETAIL_MAX_LEN:
        return first_line[: _DETAIL_MAX_LEN - 1].rstrip() + "…"
    return first_line


# Where the items of a scoring batch are shown.
_BATCH_HREFS = {
    fit_batch.KIND_JOB: "/jobs",
    fit_batch.KIND_ROLE: "/discover?tab=referrals",
    fit_batch.KIND_CAPTURE: "/discover",
}
# A search the server never finished says "running" for ever (app.discovery).
_SEARCH_STALE_AFTER = timedelta(hours=1)


def _batch_item(batch: dict) -> Optional[ActivityItemRead]:
    """The scoring batch as one row, or None when there has been none."""
    failed = batch["failed"]
    done, tried = batch["done"], batch["done"] + len(failed)
    row = {"id": "fit-batch", "type": "fit_batch", "href": "/discover"}
    if batch["running"]:
        now = batch["current"] or (batch["queued"] or [None])[0]
        return ActivityItemRead(
            **{**row, "href": _BATCH_HREFS.get(now["kind"], "/discover") if now else "/discover"},
            status="running",
            group="running",
            title=f"Scoring jobs: {tried} of {batch['total']} done",
            subtitle=f"Now: {now['title']}" if now else None,
            detail=f"{len(failed)} could not be scored" if failed else None,
            started_at=batch["started_at"],
        )
    if not tried:
        return None
    jobs = f"{done} {'job' if done == 1 else 'jobs'}"
    if failed:
        row["href"] = _BATCH_HREFS.get(failed[-1]["kind"], "/discover")
        return ActivityItemRead(
            **row,
            status="failed",
            group="attention",
            title="Scoring stopped early" if batch["halted"] else "Some jobs could not be scored",
            subtitle=f"{jobs} scored, {len(failed)} failed",
            detail=_short_detail(failed[-1]["error"]),
            started_at=batch["finished_at"],
        )
    return ActivityItemRead(
        **row,
        status="completed",
        group="recent",
        title=f"Scored {jobs}",
        started_at=batch["finished_at"],
    )


def _search_item(run: DiscoveryRun) -> ActivityItemRead:
    emails = run.trigger == "alert_check"
    boards = len(run.source_results)
    return ActivityItemRead(
        id=run.id,
        type="discovery_run",
        status="running",
        group="running",
        title="Reading job-alert emails" if emails else "Finding new jobs",
        subtitle=None if emails else f"{boards} {'board' if boards == 1 else 'boards'} read so far",
        started_at=run.started_at,
        href="/discover",
    )


def _run_subtitle(job: Optional[Job]) -> Optional[str]:
    if job is None:
        return None
    return f"{job.title} — {job.company}"


@router.get("", response_model=ActivityRead)
def get_activity(db: Session = Depends(get_db)) -> ActivityRead:
    """Unified activity feed backing the sidebar activity center.

    Aggregates tailoring-run lifecycle state, jobs being scored and pending
    browser-extension captures into a single, domain-agnostic feed so the
    bottom-left component never has to know about individual domain models.
    Grouped into ``running`` (active runs and jobs being scored, each linking
    to its job, a scoring batch with its progress, and a search), ``attention`` (failed runs, runs that finished but could not
    be imported, and pending captures), and ``recent`` (lately
    completed/imported runs). Postings that a search filed are one row, however
    many wait. What is older than the last clear is left out, except work that
    is still running.
    """
    cleared = _cleared_at(db)

    def is_cleared(at: Optional[datetime]) -> bool:
        at = _utc(at)
        return cleared is not None and at is not None and at <= cleared

    runs = list(db.query(ClaudeRun).order_by(ClaudeRun.created_at.desc()).all())

    job_ids = {run.job_id for run in runs}
    jobs: dict[str, Job] = {}
    if job_ids:
        for job in db.query(Job).filter(Job.id.in_(job_ids)).all():
            jobs[job.id] = job

    running_items: list[ActivityItemRead] = []
    attention_items: list[ActivityItemRead] = []
    recent_items: list[ActivityItemRead] = []

    failed_seen = 0
    recent_seen = 0
    for run in runs:
        status = (run.status or "").lower()
        subtitle = _run_subtitle(jobs.get(run.job_id))
        started = run.started_at or run.created_at
        href = f"/runs/{run.id}"

        if status in RUNNING_STATUSES:
            running_items.append(
                ActivityItemRead(
                    id=run.id,
                    type="tailoring_run",
                    status="running",
                    group="running",
                    title="Tailoring resume",
                    subtitle=subtitle,
                    started_at=started,
                    href=f"/jobs/{run.job_id}",
                )
            )
        elif is_cleared(run.completed_at or started):
            continue
        elif status == "completed" and run.error_message:
            # Finished, but the server could not import the draft.
            if failed_seen >= _MAX_ATTENTION_RUNS:
                continue
            failed_seen += 1
            attention_items.append(
                ActivityItemRead(
                    id=run.id,
                    type="tailoring_run",
                    status="failed",
                    group="attention",
                    title="Draft could not be loaded",
                    subtitle=subtitle,
                    detail=_short_detail(run.error_message),
                    started_at=run.completed_at or started,
                    href=f"/jobs/{run.job_id}",
                )
            )
        elif status in ATTENTION_STATUSES:
            if failed_seen >= _MAX_ATTENTION_RUNS:
                continue
            failed_seen += 1
            attention_items.append(
                ActivityItemRead(
                    id=run.id,
                    type="tailoring_run",
                    status="failed",
                    group="attention",
                    title="Tailoring failed",
                    subtitle=subtitle,
                    detail=_short_detail(run.error_message)
                    or "Run did not complete",
                    started_at=started,
                    href=href,
                )
            )
        elif status in RECENT_STATUSES:
            if recent_seen >= _MAX_RECENT_RUNS:
                continue
            recent_seen += 1
            recent_items.append(
                ActivityItemRead(
                    id=run.id,
                    type="tailoring_run",
                    status=status,
                    group="recent",
                    title="Tailoring complete",
                    subtitle=subtitle,
                    started_at=run.completed_at or started,
                    href=href,
                )
            )

    scoring = [
        job
        for job in db.query(Job)
        .filter(Job.fit_scoring_started_at.is_not(None))
        .order_by(Job.fit_scoring_started_at.desc())
        .all()
        if job_fit.is_fit_scoring(job.fit_scoring_started_at)
    ]
    batch = fit_batch.get_scorer().status()
    in_batch = batch["current"]["id"] if batch["current"] else None
    batch_item = _batch_item(batch)
    if batch_item is not None:
        if batch_item.group == "running":
            running_items.insert(0, batch_item)
        elif not is_cleared(batch_item.started_at):
            (attention_items if batch_item.group == "attention" else recent_items).insert(0, batch_item)
    searches = (
        db.query(DiscoveryRun)
        .filter(
            DiscoveryRun.status == "running",
            DiscoveryRun.started_at > datetime.now(timezone.utc) - _SEARCH_STALE_AFTER,
        )
        .order_by(DiscoveryRun.started_at.desc())
    )
    running_items.extend(_search_item(run) for run in searches)
    for job in scoring:
        if job.id == in_batch:
            continue  # the batch's own row names it
        running_items.append(
            ActivityItemRead(
                id=job.id,
                type="fit_scoring",
                status="running",
                group="running",
                title="Scoring job fit",
                subtitle=_run_subtitle(job),
                started_at=job.fit_scoring_started_at,
                href=f"/jobs/{job.id}",
            )
        )

    pending = list(
        db.query(JobCapture)
        .filter(JobCapture.user_confirmed.is_(False), JobCapture.gone_at.is_(None))
        .order_by(JobCapture.created_at.desc())
        .all()
    )
    pending_count = len(pending)
    waiting = [c for c in pending if c.dismissed_at is None and not is_cleared(c.created_at)]
    found = [c for c in waiting if c.capture_method in _SOFTWARE_CAPTURE_METHODS]
    if found:
        attention_items.append(
            ActivityItemRead(
                id="discovered-jobs",
                type="discovered_jobs",
                status="attention",
                group="attention",
                title=f"{len(found)} new {'job' if len(found) == 1 else 'jobs'} to review",
                subtitle="Found by your searches",
                started_at=found[0].created_at,
                href="/discover",
            )
        )
    by_hand = [c for c in waiting if c.capture_method not in _SOFTWARE_CAPTURE_METHODS]
    for capture in by_hand[:_MAX_PENDING_CAPTURES]:
        parts = [p for p in (capture.title, capture.company) if p]
        subtitle = " — ".join(parts) if parts else None
        attention_items.append(
            ActivityItemRead(
                id=capture.id,
                type="pending_capture",
                status="attention",
                group="attention",
                title="Capture needs review",
                subtitle=subtitle,
                detail=f"Captured from {capture.source_platform}"
                if capture.source_platform
                else None,
                started_at=capture.captured_at or capture.created_at,
                href=f"/captures/{capture.id}",
            )
        )

    summary = ActivitySummaryRead(
        running_count=len(running_items),
        attention_count=len(attention_items),
        pending_capture_count=pending_count,
    )
    items = running_items + attention_items + recent_items
    return ActivityRead(summary=summary, items=items)


@router.post("/clear", response_model=ActivityRead)
def clear_activity(db: Session = Depends(get_db)) -> ActivityRead:
    """Empty the feed up to now. Only the feed: no run, draft or job is changed."""
    now = datetime.now(timezone.utc).isoformat()
    row = db.get(AppSetting, CLEARED_KEY)
    if row is None:
        db.add(AppSetting(key=CLEARED_KEY, value=now))
    else:
        row.value = now
    db.commit()
    return get_activity(db)
