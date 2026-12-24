"""Score many jobs or company roles one after another, in the background.

One worker thread per process takes the queued items in turn and scores each
with the same call as the "Score fit" button: a job through
:func:`app.job_fit.score_job`, whose own flag keeps a second request for the
same job away, and a role on a company's referral shortlist through
:func:`app.company_roles.score_role`, and a posting waiting for review
through :func:`app.inbox_shortlist.score_capture`. One at a time, so a batch never runs
several model calls at once.

The queue and its progress live in memory. A restart of the backend drops
what was still queued; asking again queues what is still unscored, and the
scores already stored are kept.
"""

from __future__ import annotations

import importlib
import logging
import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

KIND_JOB = "job"
KIND_ROLE = "role"
KIND_CAPTURE = "capture"

#: One queued item: (kind, id, title shown in the progress line).
Item = tuple[str, str, str]
Scorer = Callable[[Session, str], Any]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _message(exc: BaseException) -> str:
    """A short reason fit to show, never a traceback."""
    text = getattr(exc, "message", None) or str(exc) or type(exc).__name__
    return " ".join(str(text).split())[:300]


#: Failures in a row after which a batch drops what is still queued.
HALT_AFTER = 3


class BatchScorer:
    """A queue of items to score, worked through by one background thread."""

    def __init__(self, scorers: dict[str, Scorer], session_factory: Callable[[], Session]):
        self._scorers = scorers
        self._session_factory = session_factory
        self._lock = threading.Lock()
        self._queue: deque[Item] = deque()
        self._current: Optional[Item] = None
        self._done = 0
        self._failed: list[dict[str, str]] = []
        self._halted = False
        self._total = 0
        self._started_at: Optional[datetime] = None
        self._finished_at: Optional[datetime] = None
        self._thread: Optional[threading.Thread] = None

    def _keys(self) -> set[tuple[str, str]]:
        keys = {(kind, item_id) for kind, item_id, _ in self._queue}
        if self._current is not None:
            keys.add(self._current[:2])
        return keys

    def enqueue(self, items: Iterable[Item]) -> int:
        """Queue the items not already queued or being scored; return how many."""
        with self._lock:
            idle = self._thread is None or not self._thread.is_alive()
            if idle:
                # A new batch: the last one's counts no longer apply.
                self._done = 0
                self._failed = []
                self._halted = False
                self._total = 0
                self._finished_at = None
            keys = self._keys()
            added = 0
            for kind, item_id, title in items:
                if kind not in self._scorers or (kind, item_id) in keys:
                    continue
                self._queue.append((kind, item_id, title))
                keys.add((kind, item_id))
                added += 1
            self._total += added
            if added and idle:
                self._started_at = _now()
                self._thread = threading.Thread(
                    target=self._run, name="fit-batch", daemon=True
                )
                self._thread.start()
            return added

    def stop(self) -> None:
        """Drop what is still queued; the item being scored finishes."""
        with self._lock:
            self._total -= len(self._queue)
            self._queue.clear()

    def status(self) -> dict[str, Any]:
        with self._lock:
            current = self._current
            return {
                "running": current is not None or bool(self._queue),
                "current": (
                    {"kind": current[0], "id": current[1], "title": current[2]}
                    if current
                    else None
                ),
                "queued": [
                    {"kind": kind, "id": item_id, "title": title}
                    for kind, item_id, title in self._queue
                ],
                "done": self._done,
                "failed": list(self._failed),
                "halted": self._halted,
                "total": self._total,
                "started_at": self._started_at,
                "finished_at": self._finished_at,
            }

    def wait(self, timeout: float = 10.0) -> None:
        """Block until the worker has finished (tests)."""
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _run(self) -> None:
        in_a_row = 0
        while True:
            with self._lock:
                if not self._queue:
                    self._current = None
                    self._finished_at = _now()
                    return
                item = self._queue.popleft()
                self._current = item
            kind, item_id, title = item
            db = self._session_factory()
            try:
                self._scorers[kind](db, item_id)
            except Exception as exc:  # one failure must not stop the batch
                logger.info("batch scoring of %s %s failed: %s", kind, item_id, type(exc).__name__)
                with self._lock:
                    self._failed.append(
                        {"kind": kind, "id": item_id, "title": title, "error": _message(exc)}
                    )
                    in_a_row += 1
                    if in_a_row >= HALT_AFTER and self._queue:
                        # A usage limit or a lost sign-in fails every item:
                        # leave the rest for later instead of failing them.
                        self._halted = True
                        self._total -= len(self._queue)
                        self._queue.clear()
            else:
                in_a_row = 0
                with self._lock:
                    self._done += 1
            finally:
                db.close()
                with self._lock:
                    self._current = None


def _score_job(db: Session, job_id: str) -> None:
    from . import job_fit

    job_fit.score_job(db, job_id)


def _score_role(db: Session, role_id: str) -> None:
    from . import company_roles

    company_roles.score_role(db, role_id)


def _score_capture(db: Session, capture_id: str) -> None:
    from . import inbox_shortlist

    inbox_shortlist.score_capture(db, capture_id)


def _new_session() -> Session:
    # Looked up on each call so the current database binding is used.
    return importlib.import_module("app.db").SessionLocal()


_scorer: Optional[BatchScorer] = None
_scorer_lock = threading.Lock()


def get_scorer() -> BatchScorer:
    """The process's one batch scorer."""
    global _scorer
    with _scorer_lock:
        if _scorer is None:
            _scorer = BatchScorer(
                {KIND_JOB: _score_job, KIND_ROLE: _score_role, KIND_CAPTURE: _score_capture},
                _new_session,
            )
        return _scorer


# ---- Which jobs a batch takes ---------------------------------------------


def inputs_changed_at(candidate_root: Optional[Path] = None) -> Optional[datetime]:
    """When the files a fit score reads last changed, or ``None`` if none exist.

    These are the candidate profile, the skills inventory, the evidence bank,
    the dealbreakers file and the master resumes: a score older than this was made against
    different facts.
    """
    from . import job_fit, master_resume_discovery, run_directory

    root = Path(candidate_root) if candidate_root else run_directory.default_candidate_context_root()
    paths = [
        root / job_fit.PROFILE_FILE,
        root / job_fit.SKILLS_FILE,
        root / job_fit.EVIDENCE_FILE,
        root / job_fit.DEALBREAKERS_FILE,
    ]
    resumes_root = (
        root / "master_resumes"
        if candidate_root
        else master_resume_discovery.default_master_resumes_root()
    )
    try:
        paths += [
            record.absolute_path
            for record in master_resume_discovery.list_filesystem_master_resumes(resumes_root)
        ]
    except Exception:  # noqa: BLE001 - a missing folder only means no resume files
        pass
    stamps = []
    for path in paths:
        try:
            stamps.append(datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc))
        except OSError:
            continue
    return max(stamps) if stamps else None


def _eligible(job: Any) -> bool:
    """A job worth scoring: it has a description, no application, and its
    posting was not last seen closed."""
    return (
        bool((job.description_text or "").strip())
        and not job.applications
        and job.posting_state != "closed"
    )


def job_candidates(
    db: Session, *, candidate_root: Optional[Path] = None
) -> tuple[list[Any], list[Any], Optional[datetime]]:
    """``(unscored, stale, inputs_changed_at)`` among the jobs worth scoring."""
    from .models import Job

    changed = inputs_changed_at(candidate_root)
    unscored: list[Any] = []
    stale: list[Any] = []
    for job in db.query(Job).order_by(Job.created_at.desc()):
        if not _eligible(job):
            continue
        if job.fit_json is None:
            unscored.append(job)
        elif changed is not None and (scored := as_utc(job.fit_scored_at)) is not None and scored < changed:
            stale.append(job)
    return unscored, stale, changed
