"""Discovery: poll the watchlist, or import postings, and file new ones as captures.

The contract is ``docs/contracts/job_discovery.md``. There are two kinds of
run, and both go through one pipeline (``_file_postings``) and one run
wrapper (``_run_locked``): a board run (:func:`run_discovery`) and an intake
(:func:`run_intake`), which :func:`import_postings` uses for the operator
import and ``app.gmail_job_alerts`` uses for the job-alert check. A board run
polls each enabled :class:`~app.models.DiscoverySource` once, in ``created_at``
order, and for every posting applies three steps in this order:

1. filter (``include_keywords``, ``exclude_keywords``, ``locations`` with
   ``remote_ok``);
2. dedupe against existing rows and against what this run already saw;
3. cap: a run files at most ``max_new_per_run`` captures. A board run first
   reads and screens every board, then files the new postings in turns, one
   per board per turn, so the boards added first cannot take the whole cap.
   What is left counts as ``over_limit`` and creates nothing.

Per source, ``fetched = filtered_out + duplicate + created + over_limit``.

Filing
------
Discovered postings are inserted here, server-side, as
:class:`~app.models.JobCapture` rows with ``user_confirmed = False``. A board
run files ``capture_method = "ats_board_poll"`` rows with the posting's URLs
and ``application_method = "external"``. An import files
``capture_method = "operator_import"`` rows with the canonical URL in every URL
column and no ``application_method``. This module never goes through the
capture router, never auto-confirms and never creates a ``Job``: a ``Job``
appears only when the operator confirms a capture.

Missing fields
--------------
An imported or alert posting may lack ``description_text``, ``company`` or
``location``.
A missing description is ``""``, so include and exclude keywords match the
title alone. An intake posting has no ``remote`` flag, so ``remote_ok`` never
admits it: a non-empty ``locations`` filter passes it only when its location text
contains an entry, and a null location fails.

Intake
------
:func:`run_intake` records a run whose single source result has a null
``source_id`` and ``board_token``, the capture method as ``provider`` and the
label as ``company_name``. It files in one commit, so a failure leaves no
capture of that intake behind and the run ``failed``.

Dedupe
------
A posting is a duplicate when its ``canonical_url`` equals
``JobCapture.canonical_url``, ``Job.canonical_url`` or ``Job.external_url`` of
an existing row, or when its ``(provider, external_job_id)`` equals
``(source_platform, external_job_id)`` of an existing ``JobCapture`` or
``Job`` (skipped when the id is null). Captures count in every state. Existing
rows are never modified. The keys of all stored rows are loaded once when the
run starts (the process lock keeps other runs out) and extended with each
capture filed, so a duplicate check is two set lookups.

Errors
------
A source never stops the run. ``BoardFetchResult`` failures keep the fetcher's
``error_kind`` and ``error``. A ``ValueError`` from the fetch function (an
unknown provider or a blank board token in a hand-edited row) is recorded as
``error_kind = "invalid_source"``; any other exception is recorded as
``"unavailable"``. In both cases every count of that source is 0, the message
is written to the source's ``last_error``, and the run goes on. A Comeet source
passes its token to the fetch function as ``api_token=``; its request URL
carries that token, so every error text and log line of a Comeet source has
URLs, ``token=`` queries and the token removed, and a failure is logged without
a traceback. A successful
poll clears ``last_error``. ``last_polled_at`` is set on every attempt.

Overlap and recovery
--------------------
Runs never overlap. A process-wide lock admits one run per process, and the
run row is committed with ``status = "running"`` before any capture is filed.
A new run is refused (:class:`DiscoveryRunInProgress`, HTTP 409) while a
``running`` row younger than :data:`STALE_RUN_AFTER` exists. A ``running`` row
older than that is taken to belong to a process that died: it is marked
``failed`` with ``finished_at`` set, and the new run starts. If something
unexpected breaks a run mid-way, the run is marked ``failed`` (keeping the
results of the sources already finished) instead of being left ``running``.
The lock is per process; one local backend process is the supported setup.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable, Optional

from sqlalchemy.orm import Session

from . import job_boards, jsearch, jsearch_settings
from .discovery_settings import get_discovery_filters
from .job_boards import BoardFetchResult, NormalizedPosting
from .models import (
    DISCOVERY_COUNT_KEYS,
    DISCOVERY_BOARD_RUN_TRIGGERS,
    DISCOVERY_RUN_TRIGGERS,
    DiscoveryRun,
    DiscoverySource,
    Job,
    JobCapture,
)
from .schemas import DiscoveryFilters, DiscoveryImportItem
from .url_canonicalizer import canonicalize_job_url

logger = logging.getLogger(__name__)

CAPTURE_METHOD = "ats_board_poll"
#: A posting from a JSearch search (ADR-016), not from a company's own board.
AGGREGATOR_CAPTURE_METHOD = "aggregator_search"
OPERATOR_IMPORT = "operator_import"

# A ``running`` row older than this is treated as left behind by a crashed
# process and marked ``failed`` by the next run.
STALE_RUN_AFTER = timedelta(hours=1)

# JobCapture column limits (see app.models).
TITLE_MAX = 512
COMPANY_MAX = 512
LOCATION_MAX = 512
EXTERNAL_ID_MAX = 256

ERROR_INVALID_SOURCE = job_boards.ERROR_INVALID_SOURCE
ERROR_UNAVAILABLE = "unavailable"

# One run at a time within this process.
_RUN_LOCK = threading.Lock()

FetchFn = Callable[..., BoardFetchResult]


class UnknownDiscoverySource(Exception):
    """``source_ids`` named sources that do not exist."""

    def __init__(self, source_ids: list[str]):
        self.source_ids = source_ids
        super().__init__(f"unknown discovery source ids: {source_ids}")


class DiscoveryRunInProgress(Exception):
    """Another run is ``running``; nothing was started."""

    def __init__(self, run_id: Optional[str] = None):
        self.run_id = run_id
        super().__init__(f"a discovery run is already running: {run_id}")


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def _contains_any(keywords: Iterable[str], *texts: str) -> bool:
    return any(k in text for k in keywords for text in texts)


def passes_filters(posting: NormalizedPosting, filters: DiscoveryFilters) -> bool:
    """Apply the include, exclude and location rules (case-insensitive substring)."""
    title = (posting.title or "").lower()
    description = (posting.description_text or "").lower()
    include = [k.lower() for k in filters.include_keywords]
    exclude = [k.lower() for k in filters.exclude_keywords]
    locations = [k.lower() for k in filters.locations]

    if include and not _contains_any(include, title, description):
        return False
    if exclude and _contains_any(exclude, title, description):
        return False
    if locations:
        location = (posting.location or "").lower()
        if _contains_any(locations, location):
            return True
        return bool(filters.remote_ok and posting.remote is True)
    return True


def _cut(value: Optional[str], limit: int) -> Optional[str]:
    return value[:limit] if value is not None else None


def capture_from_posting(
    posting: NormalizedPosting,
    source: DiscoverySource,
    run_id: str,
    now: datetime,
) -> JobCapture:
    """Map a posting to an unconfirmed ``JobCapture`` (not yet added to a session)."""
    diagnostics = {
        "provider": posting.provider,
        "board_token": source.board_token,
        "discovery_source_id": source.id,
        "discovery_run_id": run_id,
        "posted_at": posting.posted_at.isoformat() if posting.posted_at else None,
        "remote": posting.remote,
    }
    return JobCapture(
        source_platform=posting.provider,
        capture_method=(
            AGGREGATOR_CAPTURE_METHOD if posting.provider == jsearch.PROVIDER else CAPTURE_METHOD
        ),
        source_url=posting.url,
        canonical_url=posting.canonical_url,
        external_url=posting.canonical_url,
        external_job_id=_cut(posting.external_job_id, EXTERNAL_ID_MAX),
        company=_cut(posting.company_name or source.company_name, COMPANY_MAX),
        title=_cut(posting.title, TITLE_MAX),
        location=_cut(posting.location, LOCATION_MAX),
        description_text=posting.description_text,
        application_method="external",
        raw_text=None,
        page_title=None,
        page_text=None,
        selected_text=None,
        diagnostics_json=json.dumps(diagnostics),
        captured_at=now,
        user_confirmed=False,
        dismissed_at=None,
    )


def capture_from_intake(
    item: IntakePosting,
    *,
    capture_method: str,
    run_id: str,
    now: datetime,
) -> JobCapture:
    """Map an intake posting to an unconfirmed ``JobCapture`` (not yet added).

    Every URL column holds the canonical URL. ``application_method`` is null:
    an intake posting may be an Easy Apply one, so no method is claimed.
    """
    posting = item.posting
    return JobCapture(
        source_platform=posting.provider,
        capture_method=capture_method,
        source_url=posting.canonical_url,
        canonical_url=posting.canonical_url,
        external_url=posting.canonical_url,
        external_job_id=_cut(posting.external_job_id, EXTERNAL_ID_MAX),
        company=_cut(posting.company_name, COMPANY_MAX),
        title=_cut(posting.title, TITLE_MAX),
        location=_cut(posting.location, LOCATION_MAX),
        description_text=posting.description_text or "",
        application_method=None,
        raw_text=None,
        page_title=None,
        page_text=None,
        selected_text=None,
        diagnostics_json=json.dumps({"discovery_run_id": run_id, **item.diagnostics}),
        captured_at=now,
        user_confirmed=False,
        dismissed_at=None,
    )


def _aware(value: datetime) -> datetime:
    """SQLite returns stored datetimes naive; they are UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Intake
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class IntakePosting:
    """A posting entering the pipeline, with what its capture row records beyond it."""

    posting: NormalizedPosting
    diagnostics: dict = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Dedupe
# ---------------------------------------------------------------------------


class _RunState:
    """What is already stored plus what this run has filed, across sources."""

    def __init__(self, db: Session, filters: DiscoveryFilters):
        self.filters = filters
        self.created = 0
        self.seen_urls: set[str] = set()
        self.seen_ids: set[tuple[str, str]] = set()
        for model, columns in (
            (JobCapture, (JobCapture.canonical_url,)),
            (Job, (Job.canonical_url, Job.external_url)),
        ):
            for column in columns:
                self.seen_urls.update(
                    url for (url,) in db.query(column).filter(column.isnot(None))
                )
            self.seen_ids.update(
                (platform, external_id)
                for platform, external_id in db.query(
                    model.source_platform, model.external_job_id
                ).filter(model.external_job_id.isnot(None))
                if platform is not None
            )

    def is_duplicate(self, posting: NormalizedPosting, external_id: str) -> bool:
        if posting.canonical_url in self.seen_urls:
            return True
        if not external_id:
            return False
        if (posting.provider, external_id) in self.seen_ids:
            return True
        # An Eightfold careers site lists the employer's own requisition ids,
        # the ones its Workday site uses: the same job captured from there.
        return posting.provider == "eightfold" and ("workday", external_id) in self.seen_ids

    def mark_seen(self, posting: NormalizedPosting, external_id: str) -> None:
        self.seen_urls.add(posting.canonical_url)
        if external_id:
            self.seen_ids.add((posting.provider, external_id))


# ---------------------------------------------------------------------------
# Polling
# ---------------------------------------------------------------------------


def _fetch_source(
    fetch: FetchFn,
    source: DiscoverySource,
    filters: Optional[DiscoveryFilters] = None,
    *,
    jsearch_key: Optional[str] = None,
    date_posted: str = "month",
):
    """Return ``(postings, error_kind, error, describe)``; never raises for a bad source.

    ``describe`` is set for a board whose list carries no descriptions
    (Workday): it reads one posting's description, at one request each.
    ``jsearch_key`` and ``date_posted`` are for a JSearch search (ADR-016).
    """
    comeet = source.provider == "comeet"

    def clean(text: str) -> str:
        # A Comeet request URL carries the token, and an error text may quote it.
        return job_boards.redact_comeet_text(text, source.api_token) if comeet else text

    if (
        job_boards.is_browser_source(source.provider, source.board_token)
        and fetch is job_boards.fetch_postings
    ):
        # Workday and Microsoft turn a program away. Their sites are read
        # by the browser extension (``/discovery/browser-scan``), so the
        # backend sends nothing and says where to go.
        why = (
            job_boards.WORKDAY_NEEDS_BROWSER
            if source.provider == "workday"
            else job_boards.EIGHTFOLD_NEEDS_BROWSER
        )
        return [], job_boards.ERROR_NEEDS_BROWSER, why, None
    if source.provider == "jsearch" and not jsearch_key:
        # Nothing is sent without the operator's key.
        return [], jsearch.ERROR_NEEDS_KEY, "No JSearch API key: add yours in Settings.", None
    try:
        if source.provider == "jsearch":
            result = fetch(
                source.provider,
                source.board_token,
                jsearch_key=jsearch_key,
                date_posted=date_posted,
            )
        elif source.provider in ("workday", "eightfold"):
            # A large employer's list is narrowed on the site, not here.
            result = fetch(
                source.provider,
                source.board_token,
                locations=list(filters.locations) if filters else [],
                keywords=list(filters.include_keywords) if filters else [],
            )
        elif source.api_token is None:
            result = fetch(source.provider, source.board_token)
        else:
            result = fetch(source.provider, source.board_token, api_token=source.api_token)
    except ValueError as exc:
        return [], ERROR_INVALID_SOURCE, clean(str(exc)) or "invalid discovery source", None
    except Exception as exc:  # a source failure must not stop the run
        if comeet:
            # No traceback: it would carry the exception text and the request URL.
            logger.warning(
                "discovery fetch failed for source %s (%s)", source.id, type(exc).__name__
            )
        else:
            logger.warning("discovery fetch failed for source %s", source.id, exc_info=True)
        return [], ERROR_UNAVAILABLE, clean(f"{type(exc).__name__}: {exc}"), None
    if not result.ok:
        return (
            [],
            result.error_kind or ERROR_UNAVAILABLE,
            clean(result.error or "board could not be read"),
            None,
        )
    return list(result.postings), None, None, getattr(result, "describe", None)


def _usable(posting: NormalizedPosting) -> bool:
    """The fetcher already drops these; the check keeps the counts honest."""
    return (
        len(posting.url) <= job_boards.MAX_URL_LENGTH
        and len(posting.canonical_url) <= job_boards.MAX_URL_LENGTH
    )


def _screen_postings(
    items: Iterable[IntakePosting],
    state: _RunState,
    counts: dict[str, int],
    filters: Optional[DiscoveryFilters] = None,
    passes: Callable[[NormalizedPosting, DiscoveryFilters], bool] = passes_filters,
) -> tuple[list[IntakePosting], list[Optional[str]]]:
    """Filter and dedupe ``items``; return the new ones and one outcome per item.

    The outcome of a new item is ``None`` until it is filed or cut by the cap.
    A new item is marked seen here, so the same posting on a second board in
    this run is a duplicate even if the cap later cuts the first.
    """
    fresh: list[IntakePosting] = []
    outcomes: list[Optional[str]] = []
    for item in items:
        posting = item.posting
        counts["fetched"] += 1
        if not passes(posting, filters or state.filters):
            counts["filtered_out"] += 1
            outcomes.append("filtered_out")
            continue
        external_id = _cut(posting.external_job_id, EXTERNAL_ID_MAX) or ""
        if state.is_duplicate(posting, external_id):
            counts["duplicate"] += 1
            outcomes.append("duplicate")
            continue
        state.mark_seen(posting, external_id)
        fresh.append(item)
        outcomes.append(None)
    return fresh, outcomes


def _file_postings(
    db: Session,
    items: Iterable[IntakePosting],
    state: _RunState,
    make_capture: Callable[[IntakePosting, datetime], JobCapture],
    clock: Callable[[], datetime],
    filters: Optional[DiscoveryFilters] = None,
    passes: Callable[[NormalizedPosting, DiscoveryFilters], bool] = passes_filters,
) -> tuple[dict[str, int], list[str]]:
    """Filter, dedupe, cap and file ``items`` from one intake, in their order.

    ``filters`` replaces the run's filters for these items (the cap stays the
    run's).

    Returns the counts (``DISCOVERY_COUNT_KEYS``) and one outcome per item, in
    order: ``filtered_out``, ``duplicate``, ``created`` or ``over_limit``.
    ``make_capture`` builds the row of a new item; the caller owns the commit.
    A board run, which files from many boards at once, shares the cap out with
    :func:`_share_cap` instead.
    """
    counts = {key: 0 for key in DISCOVERY_COUNT_KEYS}
    fresh, outcomes = _screen_postings(items, state, counts, filters, passes)
    filed = iter(fresh)
    settled: list[str] = []
    for outcome in outcomes:
        if outcome is None:
            item = next(filed)
            if state.created >= state.filters.max_new_per_run:
                outcome = "over_limit"
            else:
                db.add(make_capture(item, clock()))
                state.created += 1
                outcome = "created"
            counts[outcome] += 1
        settled.append(outcome)
    return counts, settled


@dataclass
class _BoardPending:
    """One board's new postings, waiting for their share of the run's cap."""

    entry: dict
    fresh: list[IntakePosting]
    #: ``None`` for a board that could not be read, which has nothing to file.
    make_capture: Optional[Callable[[IntakePosting, datetime], JobCapture]]
    #: Descriptions are read one request at a time while filing.
    describes: bool = False


#: Descriptions read from one careers site per run: they refuse a long burst.
MAX_DESCRIBED = 40


def _share_cap(
    db: Session,
    boards: list[_BoardPending],
    state: _RunState,
    clock: Callable[[], datetime],
) -> None:
    """File the boards' new postings in turns, one per board per turn.

    The cap applies to the whole run. Taking turns means a board added late
    still gets its share, where filing board by board would give the whole cap
    to the boards added first. What is left once the cap is reached counts as
    ``over_limit`` on its own board and is offered again by a later run.
    """
    max_new = state.filters.max_new_per_run
    # A search asks only for what is recent, so what it found may not come
    # round again: it is filed in full and takes no place from the boards.
    for board in boards:
        if board.entry["provider"] == "jsearch" and board.make_capture is not None:
            for item in board.fresh:
                db.add(board.make_capture(item, clock()))
            board.entry["created"] = len(board.fresh)
    turn = 0
    waiting = [
        board for board in boards if board.fresh and board.entry["provider"] != "jsearch"
    ]
    while waiting and state.created < max_new:
        for board in waiting:
            if state.created >= max_new:
                break
            assert board.make_capture is not None
            capture = board.make_capture(board.fresh[turn], clock())
            if board.describes and not capture.description_text:
                # The site refused: a later run offers it again, with its text.
                continue
            db.add(capture)
            state.created += 1
            board.entry["created"] += 1
        turn += 1
        waiting = [
            board
            for board in waiting
            if turn < (min(len(board.fresh), MAX_DESCRIBED) if board.describes else len(board.fresh))
        ]
    for board in boards:
        board.entry["over_limit"] = len(board.fresh) - board.entry["created"]


#: Boards that answer with every open posting at once. The others are searched
#: with the filters or read in pages, so a missing posting proves nothing.
FULL_LIST_PROVIDERS = frozenset({"greenhouse", "lever", "ashby", "comeet"})


def _mark_gone(
    db: Session, source: DiscoverySource, postings: list[NormalizedPosting], now: datetime
) -> None:
    """Take postings this board stopped listing off the review list.

    Only rows this same board filed and you have not decided on. An empty
    answer is ignored: a moved or broken board looks the same as one with no
    openings.
    """
    if source.provider not in FULL_LIST_PROVIDERS or not postings:
        return
    ids = {_cut(p.external_job_id, EXTERNAL_ID_MAX) for p in postings if p.external_job_id}
    urls = {p.canonical_url for p in postings}
    waiting = db.query(JobCapture).filter(
        JobCapture.capture_method == "ats_board_poll",
        JobCapture.source_platform == source.provider,
        JobCapture.user_confirmed.is_(False),
        JobCapture.dismissed_at.is_(None),
    )
    for capture in waiting:
        if (capture.diagnostics or {}).get("board_token") != source.board_token:
            continue
        if capture.external_job_id in ids or capture.canonical_url in urls:
            capture.gone_at = None
        elif capture.gone_at is None:
            capture.gone_at = now


def _poll_source(
    db: Session,
    run: DiscoveryRun,
    source: DiscoverySource,
    fetch: FetchFn,
    state: _RunState,
    clock: Callable[[], datetime],
) -> _BoardPending:
    """Read one board and screen its postings; filing waits for :func:`_share_cap`."""
    # Committed before the fetch so the attempt is recorded even if the run
    # is later aborted and rolled back.
    previous = source.last_polled_at
    polled_at = clock()
    source.last_polled_at = polled_at
    source.read_in_full = False
    db.commit()
    search = (
        {
            # A search asks only for what is new since its last check.
            "jsearch_key": jsearch_settings.get_api_key(db),
            # A company search asks for the month: it is one short page, and
            # one that was missed is worth more than a repeat.
            "date_posted": (
                "month"
                if jsearch.company_of(source.board_token)
                else jsearch.date_posted_since(previous, polled_at)
            ),
        }
        if source.provider == "jsearch"
        else {}
    )
    postings, error_kind, error, describe = _fetch_source(fetch, source, state.filters, **search)

    entry = {
        "source_id": source.id,
        "provider": source.provider,
        "board_token": source.board_token,
        "company_name": source.company_name,
        **{key: 0 for key in DISCOVERY_COUNT_KEYS},
        "error_kind": error_kind,
        "error": error,
    }
    source.last_error = error
    if error_kind is not None:
        return _BoardPending(entry, [], None)

    def make_capture(item: IntakePosting, now: datetime) -> JobCapture:
        posting = item.posting
        if describe is not None:
            # Read only now, for a posting that is new and passed the filters.
            posting = dataclasses.replace(posting, description_text=describe(posting) or "")
        return capture_from_posting(posting, source, run.id, now)

    # A list without descriptions was searched for the keywords on the site,
    # so matching them here against the title alone would drop real matches.
    filters = (
        state.filters.model_copy(update={"include_keywords": []}) if describe is not None else None
    )
    counts = {key: 0 for key in DISCOVERY_COUNT_KEYS}
    fresh, _ = _screen_postings(
        (IntakePosting(p) for p in postings if _usable(p)), state, counts, filters
    )
    entry.update(counts)
    _mark_gone(db, source, postings, polled_at)
    return _BoardPending(entry, fresh, make_capture, describes=describe is not None)


def _recover_stale_runs(db: Session, now: datetime) -> Optional[str]:
    """Fail ``running`` rows older than the stale age; return a live run's id."""
    live: Optional[str] = None
    for row in db.query(DiscoveryRun).filter(DiscoveryRun.status == "running").all():
        if now - _aware(row.started_at) > STALE_RUN_AFTER:
            row.status = "failed"
            row.finished_at = now
        elif live is None:
            live = row.id
    db.commit()
    return live


def _resolve_requested(db: Session, source_ids: Optional[list[str]]) -> Optional[list[str]]:
    if source_ids is None:
        return None
    wanted = list(dict.fromkeys(source_ids))
    found = {
        row[0]
        for row in db.query(DiscoverySource.id).filter(DiscoverySource.id.in_(wanted)).all()
    }
    missing = [sid for sid in wanted if sid not in found]
    if missing:
        raise UnknownDiscoverySource(missing)
    return wanted


def _clock(now: Optional[datetime]) -> Callable[[], datetime]:
    def clock() -> datetime:
        return now if now is not None else datetime.now(timezone.utc)

    return clock


def _mark_failed(db: Session, run_id: str, now: datetime) -> None:
    db.rollback()
    run = db.get(DiscoveryRun, run_id)
    if run is not None:
        run.status = "failed"
        run.finished_at = now
        db.commit()


def _run_locked(
    db: Session,
    *,
    trigger: str,
    filters: DiscoveryFilters,
    clock: Callable[[], datetime],
    work: Callable[[DiscoveryRun, _RunState], None],
) -> DiscoveryRun:
    """Hold the run lock and record one run around ``work``.

    The ``running`` row is committed before ``work(run, state)`` files
    anything. When ``work`` returns the run is marked ``completed`` and
    committed; when it raises, everything it left uncommitted is rolled back
    and the run is marked ``failed``. Raises :class:`DiscoveryRunInProgress`
    while another run is ``running``.
    """
    if not _RUN_LOCK.acquire(blocking=False):
        live = (
            db.query(DiscoveryRun.id).filter(DiscoveryRun.status == "running").first()
        )
        raise DiscoveryRunInProgress(live[0] if live else None)
    try:
        live_id = _recover_stale_runs(db, clock())
        if live_id is not None:
            raise DiscoveryRunInProgress(live_id)

        run = DiscoveryRun(trigger=trigger, status="running", started_at=clock())
        db.add(run)
        db.commit()
        run_id = run.id

        try:
            work(run, _RunState(db, filters))
            run.status = "completed"
            run.finished_at = clock()
            db.commit()
        except Exception:
            logger.exception("discovery run %s failed", run_id)
            _mark_failed(db, run_id, clock())
        run = db.get(DiscoveryRun, run_id)
        db.refresh(run)
        return run
    finally:
        _RUN_LOCK.release()


def run_discovery(
    db: Session,
    *,
    source_ids: Optional[list[str]] = None,
    trigger: str = "manual",
    again: bool = False,
    fetch: Optional[FetchFn] = None,
    now: Optional[datetime] = None,
) -> DiscoveryRun:
    """Poll the watchlist once and file new postings as unconfirmed captures.

    ``source_ids`` limits the run to those sources (disabled ones are still
    skipped). Without it, sources read recently are passed over; ``again``
    reads those boards too, but not searches, which cost requests. Unknown
    ids raise :class:`UnknownDiscoverySource` before anything is written. ``fetch`` defaults to ``job_boards.fetch_postings``, looked up
    at call time, and is called as ``fetch(provider, board_token)``. ``now``
    pins the clock for tests. Raises :class:`DiscoveryRunInProgress` while
    another run is ``running`` and ``ValueError`` for a ``trigger`` other than
    ``manual`` or ``scheduled``.
    """
    if trigger not in DISCOVERY_BOARD_RUN_TRIGGERS:
        raise ValueError(
            f"trigger must be one of {DISCOVERY_BOARD_RUN_TRIGGERS}, got {trigger!r}"
        )
    if fetch is None:
        fetch = job_boards.fetch_postings
    clock = _clock(now)

    wanted = _resolve_requested(db, source_ids)
    # Reads through its own session, so do it before this session writes.
    filters = get_discovery_filters()

    def work(run: DiscoveryRun, state: _RunState) -> None:
        query = db.query(DiscoverySource).filter(DiscoverySource.enabled.is_(True))
        if wanted is not None:
            query = query.filter(DiscoverySource.id.in_(wanted))
        sources = query.order_by(DiscoverySource.created_at, DiscoverySource.id).all()
        if wanted is None:
            at = clock()
            sources = [
                s
                for s in sources
                if not jsearch.resting(s, at) or (again and s.provider != jsearch.PROVIDER)
            ]

        # First every board is read, filtered and deduped; then the cap is
        # shared out across the boards (``_share_cap``).
        boards: list[_BoardPending] = []
        for source in sources:
            boards.append(_poll_source(db, run, source, fetch, state, clock))
            run.source_results_json = json.dumps([board.entry for board in boards])
            db.commit()
        _share_cap(db, boards, state, clock)
        for source, board in zip(sources, boards):
            source.read_in_full = board.make_capture is not None and not board.entry["over_limit"]
        run.source_results_json = json.dumps([board.entry for board in boards])
        db.commit()

    return _run_locked(db, trigger=trigger, filters=filters, clock=clock, work=work)


# ---------------------------------------------------------------------------
# Intake runs (operator import)
# ---------------------------------------------------------------------------


def run_intake(
    db: Session,
    *,
    trigger: str,
    capture_method: str,
    label: str,
    collect: Callable[[], Iterable[IntakePosting]],
    now: Optional[datetime] = None,
    on_filed: Optional[Callable[[list[str]], None]] = None,
    result_extra: Optional[Callable[[], dict]] = None,
    passes: Callable[[NormalizedPosting, DiscoveryFilters], bool] = passes_filters,
) -> DiscoveryRun:
    """Record one intake run: ``collect()`` the postings, then file the new ones.

    The postings go through the same filter, dedupe and cap as a board run and
    are filed with ``capture_method``. The run has one source result, with a
    null ``source_id`` and ``board_token``, ``provider`` set to
    ``capture_method`` and ``label`` as ``company_name``.

    ``collect`` is called inside the run lock, so an exception from it gives a
    ``failed`` run. ``on_filed`` receives one outcome per posting (see
    ``_file_postings``) before the run is committed, so whatever it writes
    lands in the same transaction as the captures. The whole intake is one
    commit: a failure rolls back every capture it filed. ``result_extra`` is
    called after ``collect`` and the filing, and its keys are added to the
    source result; a key that is already part of the result raises
    ``ValueError``. ``passes`` decides whether a posting meets the filters.
    ``trigger`` must be a non-board trigger. Raises
    :class:`DiscoveryRunInProgress` while another run is ``running``.
    """
    if trigger not in DISCOVERY_RUN_TRIGGERS or trigger in DISCOVERY_BOARD_RUN_TRIGGERS:
        raise ValueError(f"trigger {trigger!r} is not an intake trigger")
    clock = _clock(now)
    # Reads through its own session, so do it before this session writes.
    filters = get_discovery_filters()

    def work(run: DiscoveryRun, state: _RunState) -> None:
        counts, outcomes = _file_postings(
            db,
            collect(),
            state,
            lambda item, at: capture_from_intake(
                item, capture_method=capture_method, run_id=run.id, now=at
            ),
            clock,
            passes=passes,
        )
        entry = {
            "source_id": None,
            "provider": capture_method,
            "board_token": None,
            "company_name": label,
            **counts,
            "error_kind": None,
            "error": None,
        }
        if result_extra is not None:
            extra = result_extra()
            clash = sorted(set(extra) & set(entry))
            if clash:
                raise ValueError(f"result_extra may not set {clash}")
            entry.update(extra)
        run.source_results_json = json.dumps([entry])
        if on_filed is not None:
            on_filed(outcomes)

    return _run_locked(db, trigger=trigger, filters=filters, clock=clock, work=work)


def _intake_from_item(item: DiscoveryImportItem, label: str) -> IntakePosting:
    canonical = canonicalize_job_url(item.external_url).canonical_url
    posted_at = item.posted_at
    return IntakePosting(
        posting=NormalizedPosting(
            provider=item.source_platform,
            external_job_id=item.external_job_id,
            title=item.title,
            company_name=item.company,
            location=item.location,
            remote=None,
            url=canonical,
            canonical_url=canonical,
            description_text=item.description_text or "",
            posted_at=posted_at,
        ),
        diagnostics={
            "source_label": label,
            "posted_at": posted_at.astimezone(timezone.utc).isoformat()
            if posted_at is not None
            else None,
        },
    )


def import_postings(
    db: Session,
    *,
    source_label: str,
    items: Iterable[DiscoveryImportItem],
    now: Optional[datetime] = None,
) -> DiscoveryRun:
    """File validated import items as ``operator_import`` captures.

    Makes no outbound request. ``items`` are already validated and canonical
    URLs are derived here. Raises :class:`DiscoveryRunInProgress` while
    another run is ``running``.
    """
    return run_intake(
        db,
        trigger="import",
        capture_method=OPERATOR_IMPORT,
        label=source_label,
        collect=lambda: [_intake_from_item(i, source_label) for i in items],
        now=now,
    )
