"""In-process background runner for tailoring runs.

``start_run`` marks a run ``running``, registers it as live and hands it to a
worker thread, then returns at once. The thread opens its own database
session, invokes Claude through :func:`app.claude_worker.invoke_claude_run`
(which records the run's lifecycle) and, when the run completes, imports its
outputs. Nothing in that chain waits for a browser, so a page that is closed
or navigated away does not lose the draft.

Which runs start unattended
    Only a run whose ``tailoring_method`` (in ``metadata.json``) is ``auto``.
    A ``word_handoff`` run waits for the operator to produce the document in
    Word and is neither started nor imported here; ``start_run`` refuses it
    with :class:`RunNotStartable`.

One run per job
    Starting a run while another run of the same job is ``running`` returns
    the running one and leaves the new one ``created``.

Registry
    ``_LIVE`` maps the ids of runs this process is working on to their thread.
    It is guarded by ``_LOCK``; a second start of a live id is a no-op. The
    legacy ``POST /runs/{id}/invoke`` route registers through :func:`claim` so
    it cannot run the same run twice at once either.

Recovery
    :func:`recover_interrupted_runs` runs when the app starts. A run left
    ``running`` by a process that is gone is marked failed, and a run left
    ``completed`` without an import is imported. It assumes a single server
    process.

Tests
    ``_spawn`` is the only place a thread is created. A test replaces it to
    capture the run id and calls :func:`_execute` itself, or starts the real
    thread and joins it with :func:`wait_for_idle`.

Modules that hold a database engine (``app.db``, ``app.models`` and the worker
and import modules) are imported inside the functions that use them, so the
runner always uses the engine the application is currently configured with.
"""

from __future__ import annotations

import logging
import os
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

INTERRUPTED_MESSAGE = (
    "The server stopped while this run was in progress. Generate the draft again."
)
IMPORT_FAILED_PREFIX = "Import failed: "
UNEXPECTED_STOP_PREFIX = "Background run stopped unexpectedly: "
# Set to 0/false/no/off to stop the one automatic revision after a first draft.
AUTO_REVISION_ENV = "JOBAPPLY_AUTO_REVISION"

# How many drafts may be written at once; the others wait their turn. Each one
# is a Claude Code process, which a small computer cannot run many of.
MAX_RUNS_ENV = "JOBAPPLY_MAX_RUNS"

_LOCK = threading.Lock()
_SLOTS = threading.Condition()
_working = 0
_LIVE: dict[str, Optional[threading.Thread]] = {}


class RunNotFound(LookupError):
    """The run id does not exist."""


class RunNotStartable(Exception):
    """The run needs the operator and must not be started unattended."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _tailoring_method(run_dir: str) -> str:
    from .run_directory import DEFAULT_TAILORING_METHOD, get_tailoring_method

    try:
        return get_tailoring_method(Path(run_dir))
    except Exception:  # noqa: BLE001 - unreadable metadata means the default
        return DEFAULT_TAILORING_METHOD


def is_live(run_id: str) -> bool:
    with _LOCK:
        return run_id in _LIVE


def start_run(run_id: str, db: Session):
    """Start ``run_id`` in the background and return the run row at once.

    Returns the run unchanged when it is already running, completed or
    imported, or when this process is already working on it. Returns the
    other run when a different run of the same job is ``running``. Raises
    :class:`RunNotFound` and :class:`RunNotStartable`.
    """
    from .models import ClaudeRun
    from .run_directory import DEFAULT_TAILORING_METHOD

    with _LOCK:
        run = db.get(ClaudeRun, run_id, populate_existing=True)
        if run is None:
            raise RunNotFound(run_id)
        if run_id in _LIVE or run.status in ("running", "completed", "imported"):
            return run
        if _tailoring_method(run.run_dir) != DEFAULT_TAILORING_METHOD:
            raise RunNotStartable(
                "This run is prepared for the Word handoff and is not started "
                "automatically."
            )
        other = (
            db.query(ClaudeRun)
            .filter(
                ClaudeRun.job_id == run.job_id,
                ClaudeRun.id != run.id,
                ClaudeRun.status == "running",
            )
            .order_by(ClaudeRun.created_at.desc())
            .first()
        )
        if other is not None:
            return other

        run.status = "running"
        run.started_at = _now()
        run.completed_at = None
        run.error_message = None
        db.commit()
        _LIVE[run_id] = None
        try:
            _spawn(run_id)
        except BaseException as exc:
            _LIVE.pop(run_id, None)
            run.status = "failed"
            run.error_message = f"{UNEXPECTED_STOP_PREFIX}could not start the worker: {exc}"
            run.completed_at = _now()
            db.commit()
            raise
        db.refresh(run)
        return run


def _spawn(run_id: str) -> None:
    thread = threading.Thread(
        target=_execute,
        args=(run_id,),
        name=f"run-{run_id}",
        daemon=True,
    )
    # Register the thread before it starts so ``wait_for_idle`` can join it.
    _LIVE[run_id] = thread
    thread.start()


def _record(run_id: str, apply: Callable) -> None:
    """Apply ``apply(run)`` to a fresh read of the run in its own short session."""
    from .db import SessionLocal
    from .models import ClaudeRun

    db = SessionLocal()
    try:
        run = db.get(ClaudeRun, run_id, populate_existing=True)
        if run is not None:
            apply(run)
            db.commit()
    finally:
        db.close()


def _mark_failed(run_id: str, message: str) -> None:
    def apply(run) -> None:
        if run.status in ("created", "running"):
            run.status = "failed"
            run.error_message = message
            run.completed_at = _now()
        elif run.status == "completed" and not run.error_message:
            # Claude finished but the import step died before it could record
            # why. Leave the run completed and say so, so the page offers
            # "Import again" instead of showing it as in progress for ever.
            run.error_message = f"{IMPORT_FAILED_PREFIX}{message}"

    _record(run_id, apply)


def _import(run_id: str) -> None:
    """Import a completed run's outputs, recording a failure on the run."""
    from .db import SessionLocal
    from .run_import import import_run_outputs

    db = SessionLocal()
    try:
        result = import_run_outputs(run_id, db)
        if result.created:
            _auto_revise(run_id, result.resume_version.id, db)
    except Exception as exc:  # noqa: BLE001 - recorded on the run below
        db.rollback()
        logger.warning("import of run %s failed: %s", run_id, exc)
        message = f"{IMPORT_FAILED_PREFIX}{exc}"

        def apply(run) -> None:
            if run.status == "completed":
                run.error_message = message

        _record(run_id, apply)
    finally:
        db.close()


def auto_revision_enabled() -> bool:
    """Automatic revision is on unless ``JOBAPPLY_AUTO_REVISION`` turns it off."""
    flag = os.environ.get(AUTO_REVISION_ENV, "").strip().lower()
    return flag not in ("0", "false", "no", "off")


def _auto_revise(run_id: str, version_id: str, db: Session) -> None:
    """Ask for one revision of a first draft that its own review faulted.

    The recruiter review is written after the resume in the same worker
    session, so nothing it says reaches the draft. This feeds the review and
    the quality gate's findings back as revision feedback, once: a run that
    is itself a revision is never revised again, so the chain ends after two
    runs. A failure here is logged and never fails the import.
    """
    if not auto_revision_enabled():
        return
    try:
        from .models import ClaudeRun
        from .quality_gate import (
            evaluate_run,
            revision_feedback_markdown,
            should_auto_revise,
        )
        from .run_directory import REVISION_FEEDBACK_FILENAME
        from .schemas import RevisionFeedbackCreate

        run = db.get(ClaudeRun, run_id)
        if run is None:
            return
        run_dir = Path(run.run_dir)
        if (run_dir / "input" / REVISION_FEEDBACK_FILENAME).exists():
            return
        report = evaluate_run(run_dir)
        if not should_auto_revise(report):
            return
        review_path = run_dir / "output" / "recruiter_review.md"
        review = (
            review_path.read_text(encoding="utf-8", errors="replace")
            if review_path.is_file()
            else None
        )
        # Imported here: the router imports this module.
        from .routers.resume_versions import create_revision_feedback

        feedback = create_revision_feedback(
            version_id,
            RevisionFeedbackCreate(
                feedback_markdown=revision_feedback_markdown(report, review)
            ),
            db,
        )
        feedback.origin = "quality_gate"
        db.commit()
        logger.info("run %s: automatic revision requested", run_id)
    except Exception:  # noqa: BLE001 - the first draft is imported either way
        db.rollback()
        logger.exception("could not request the automatic revision of run %s", run_id)


def max_runs() -> Optional[int]:
    """The limit from ``JOBAPPLY_MAX_RUNS``, or ``None`` for no limit."""
    raw = os.environ.get(MAX_RUNS_ENV, "").strip()
    return max(1, int(raw)) if raw.isdigit() else None


@contextmanager
def _turn() -> Iterator[bool]:
    """Wait for a free place. Yields whether there was a wait."""
    global _working

    def free() -> bool:
        limit = max_runs()
        return limit is None or _working < limit

    with _SLOTS:
        waited = not free()
        _SLOTS.wait_for(free)
        _working += 1
    try:
        yield waited
    finally:
        with _SLOTS:
            _working -= 1
            _SLOTS.notify_all()


def _execute(run_id: str) -> None:
    """Worker body: wait for a place, then do the run."""
    with _turn() as waited:
        if waited:
            # The time shown on the page is the draft's own, not the queue's.
            try:
                _record(run_id, lambda run: setattr(run, "started_at", _now()))
            except Exception:  # noqa: BLE001 - only the time shown is wrong
                logger.exception("could not record the start of run %s", run_id)
        _work(run_id)


def _work(run_id: str) -> None:
    """Invoke Claude for the run, then import its outputs."""
    try:
        from .claude_worker import invoke_claude_run
        from .db import SessionLocal

        db = SessionLocal()
        try:
            status = invoke_claude_run(run_id, db).status
        finally:
            db.close()
        if status == "completed":
            _import(run_id)
    except Exception as exc:  # noqa: BLE001 - recorded on the run
        logger.exception("background run %s stopped unexpectedly", run_id)
        try:
            _mark_failed(run_id, f"{UNEXPECTED_STOP_PREFIX}{exc}")
        except Exception:  # noqa: BLE001 - nothing more can be done
            logger.exception("could not record the failure of run %s", run_id)
    finally:
        with _LOCK:
            _LIVE.pop(run_id, None)


@contextmanager
def claim(run_id: str) -> Iterator[bool]:
    """Hold ``run_id`` in the registry for a synchronous caller.

    Yields ``True`` when the caller now owns the run and ``False`` when the
    runner (or another caller) already does, in which case it must not work
    on the run.
    """
    with _LOCK:
        owned = run_id not in _LIVE
        if owned:
            _LIVE[run_id] = None
    try:
        yield owned
    finally:
        if owned:
            with _LOCK:
                _LIVE.pop(run_id, None)


def wait_for_idle(timeout: float = 10.0) -> bool:
    """Join the live worker threads; ``True`` once no run is live."""
    with _LOCK:
        threads = [t for t in _LIVE.values() if t is not None]
    for thread in threads:
        thread.join(timeout)
    with _LOCK:
        return not _LIVE


def recover_interrupted_runs() -> None:
    """Settle runs a previous process left behind.

    A ``running`` run that this process is not working on is marked failed.
    A ``completed`` run with no recorded error is imported; an import that
    fails is recorded on the run (``Import failed: ...``) and the run stays
    ``completed``, so it is not retried at every start. Runs that wait for the
    operator (Word handoff) are left alone. Errors are logged, never raised.
    """
    from .db import SessionLocal
    from .models import ClaudeRun
    from .run_directory import DEFAULT_TAILORING_METHOD

    to_import: list[str] = []
    try:
        db = SessionLocal()
        try:
            for run in db.query(ClaudeRun).filter(ClaudeRun.status == "running").all():
                if is_live(run.id):
                    continue
                run.status = "failed"
                run.error_message = INTERRUPTED_MESSAGE
                run.completed_at = _now()
            db.commit()
            for run in (
                db.query(ClaudeRun)
                .filter(ClaudeRun.status == "completed", ClaudeRun.error_message.is_(None))
                .all()
            ):
                if _tailoring_method(run.run_dir) == DEFAULT_TAILORING_METHOD:
                    to_import.append(run.id)
        finally:
            db.close()
    except Exception:  # noqa: BLE001 - never stop the server from starting
        logger.exception("run recovery could not read the database")
        return
    for run_id in to_import:
        try:
            _import(run_id)
        except Exception:  # noqa: BLE001
            logger.exception("run recovery could not import run %s", run_id)
