from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import parse_qs, unquote, urlsplit

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import board_finder, job_boards, jsearch
from ..db import get_db
from ..discovery import (
    DiscoveryRunInProgress,
    UnknownDiscoverySource,
    import_postings,
    run_discovery,
)
from ..discovery_settings import get_discovery_filters, set_discovery_filters
from ..models import DiscoveryRun, DiscoverySource, Job, JobCapture
from ..schemas import (
    ChatJobsRequest,
    DiscoveryAlertsOutcome,
    DiscoveryFilters,
    DiscoveryImportRequest,
    DiscoveryRunRead,
    DiscoveryRunRequest,
    DiscoveryRunStarted,
    DiscoverySourceCreate,
    DiscoverySourceRead,
    DiscoverySourceUpdate,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/discovery", tags=["discovery"])


# Board hosts the watchlist accepts, and the provider each one maps to.
_BOARD_HOSTS = {
    "boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.eu.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
}

_WORKDAY_LOCALE = re.compile(r"^[a-z]{2}(-[A-Za-z]{2})?$")

_UNSUPPORTED_URL_MESSAGE = (
    "Unsupported board URL; supported providers: greenhouse "
    "(https://boards.greenhouse.io/<board_token>), lever "
    "(https://jobs.lever.co/<board_token>), ashby "
    "(https://jobs.ashbyhq.com/<board_token>), comeet "
    "(https://www.comeet.com/jobs/<slug>/<company_uid>) and workday "
    "(https://<tenant>.<wdN>.myworkdayjobs.com/<site>); also the careers sites "
    "apply.careers.microsoft.com and jobs.nvidia.com, amazon.jobs searches "
    "(https://www.amazon.jobs/en/search?country=ISR), the Nefesh B'Nefesh "
    "job board (https://www.nbn.org.il/jobboard/), Deloitte Israel's careers "
    "site (https://careers.deloitte.co.il/), Mobileye's "
    "(https://careers.mobileye.com/) and Google's "
    "(https://www.google.com/about/careers/, searched through JSearch)"
)

# Hosts of Comeet's hosted pages. A bare comeet.com is read as www.comeet.com.
_COMEET_HOSTS = frozenset({"www.comeet.com", "comeet.com"})
_COMEET_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_COMEET_URL_MESSAGE = (
    "Unsupported Comeet URL; expected https://www.comeet.com/jobs/<slug>/<company_uid>, "
    "for example https://www.comeet.com/jobs/example-corp/E6.001"
)
_COMEET_BY_HAND = "Enter the company uid and token by hand."


# Employers whose own careers address fronts a board on a supported system.
_CAREERS_FRONTS = {"careers.mobileye.com": ("lever", "mobileye" + job_boards.LEVER_EU_SUFFIX)}
_CAREERS_NAMES = {"mobileye" + job_boards.LEVER_EU_SUFFIX: "Mobileye"}

# Google has no job feed and draws its list with a script, so it is searched
# through JSearch (ADR-016), in Israel.
GOOGLE_SEARCH = "il:@Google"


def _is_google_careers(host: str, path: str) -> bool:
    if host == "careers.google.com":
        return True
    return host in ("www.google.com", "google.com") and path.startswith("/about/careers")


def parse_board_url(url: str) -> tuple[str, str]:
    """Return ``(provider, board_token)`` for a supported board URL.

    Pure string handling: the provider comes from the host and the token from
    the first path segment. Raises ``ValueError`` for any other URL.
    """
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError as exc:
        raise ValueError(_UNSUPPORTED_URL_MESSAGE) from exc
    if parts.scheme.lower() == "https" and host.endswith(".myworkdayjobs.com"):
        # The site is the first path part after an optional locale ("en-US").
        names = [unquote(seg) for seg in parts.path.split("/") if seg]
        if names and _WORKDAY_LOCALE.match(names[0]):
            names = names[1:]
        try:
            return "workday", job_boards.normalize_workday_token(f"{host}/{names[0] if names else ''}")
        except ValueError as exc:
            raise ValueError(f"Unsupported Workday URL: {exc}") from exc
    if parts.scheme.lower() == "https" and host in ("www.amazon.jobs", "amazon.jobs"):
        query = parse_qs(parts.query)
        codes = query.get("country") or query.get("normalized_country_code[]") or query.get(
            "normalized_country_code"
        )
        if not codes:
            raise ValueError(
                "Add the country to an amazon.jobs address, for example "
                "https://www.amazon.jobs/en/search?country=ISR"
            )
        try:
            return "amazon", job_boards.normalize_amazon_token(",".join(codes))
        except ValueError as exc:
            raise ValueError(f"Unsupported amazon.jobs address: {exc}") from exc
    if parts.scheme.lower() == "https" and host.removeprefix("www.") in {
        h.removeprefix("www.") for h in job_boards.WPJM_SITES
    }:
        site = next(h for h in job_boards.WPJM_SITES if h.removeprefix("www.") == host.removeprefix("www."))
        return "wpjobmanager", job_boards.normalize_wpjm_token(f"{site}/{job_boards.WPJM_SITES[site][0]}")
    if parts.scheme.lower() == "https" and host.removeprefix("www.") == job_boards.DELOITTE_SITE:
        return "deloitte", job_boards.DELOITTE_SITE
    if parts.scheme.lower() == "https" and host in job_boards.EIGHTFOLD_SITES:
        return "eightfold", job_boards.normalize_eightfold_token(
            f"{host}/{job_boards.EIGHTFOLD_SITES[host]}"
        )
    if parts.scheme.lower() == "https" and host in _CAREERS_FRONTS:
        return _CAREERS_FRONTS[host]
    if parts.scheme.lower() == "https" and _is_google_careers(host, parts.path):
        return "jsearch", jsearch.normalize_token(GOOGLE_SEARCH)
    provider = _BOARD_HOSTS.get(host)
    if parts.scheme.lower() not in ("http", "https") or provider is None:
        raise ValueError(_UNSUPPORTED_URL_MESSAGE)
    segments = (unquote(seg).strip() for seg in parts.path.split("/"))
    token = next((seg for seg in segments if seg), "")
    if not token:
        raise ValueError(
            "Board URL has no board token after the host; supported providers: "
            "greenhouse, lever, ashby"
        )
    if host == "jobs.eu.lever.co":
        token += job_boards.LEVER_EU_SUFFIX
    return provider, token


def _url_host(url: str) -> str:
    try:
        return (urlsplit(url.strip()).hostname or "").lower()
    except ValueError:
        return ""


def parse_comeet_url(url: str) -> tuple[str, str]:
    """Return ``(slug, company_uid)`` for a Comeet hosted-page URL.

    Pure string handling. The scheme must be https and the host exactly
    ``www.comeet.com`` or ``comeet.com``, with no user info and no port; the
    path is ``/jobs/<slug>/<company_uid>`` optionally followed by a position
    path, which, like a query or fragment, is ignored. The uid is returned in
    upper case. Raises ``ValueError`` for any other URL.
    """
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError as exc:
        raise ValueError(_COMEET_URL_MESSAGE) from exc
    if (
        parts.scheme.lower() != "https"
        or host not in _COMEET_HOSTS
        or parts.username is not None
        or parts.password is not None
        or port is not None
    ):
        raise ValueError(_COMEET_URL_MESSAGE)
    segments = parts.path.split("/")[1:]
    if len(segments) < 3 or segments[0] != "jobs" or not _COMEET_SLUG.match(segments[1]):
        raise ValueError(_COMEET_URL_MESSAGE)
    try:
        uid = job_boards.normalize_comeet_uid(segments[2])
    except ValueError as exc:
        raise ValueError(_COMEET_URL_MESSAGE) from exc
    return segments[1], uid


def _unprocessable(message: str) -> HTTPException:
    return HTTPException(
        status_code=422,
        detail={"message": message},
    )


def _run_in_progress(exc: DiscoveryRunInProgress) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "message": "A discovery run is already in progress",
            "run_id": exc.run_id,
        },
    )


def _clean(value: Optional[str]) -> str:
    return value.strip() if value else ""


def _get_source_or_404(db: Session, source_id: str) -> DiscoverySource:
    source = db.get(DiscoverySource, source_id)
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"message": "Discovery source not found"},
        )
    return source


@router.get("/sources", response_model=list[DiscoverySourceRead])
def list_sources(db: Session = Depends(get_db)) -> list[DiscoverySource]:
    return list(
        db.query(DiscoverySource)
        .order_by(DiscoverySource.created_at, DiscoverySource.id)
        .all()
    )


def get_comeet_lookup():
    """Dependency that supplies the Comeet hosted-page lookup; tests override it."""
    return job_boards.lookup_comeet_company


def _conflict(provider: str, board_token: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "message": "Source already exists for this provider and board_token",
            "provider": provider,
            "board_token": board_token,
        },
    )


def _exists(db: Session, provider: str, board_token: str) -> bool:
    return (
        db.query(DiscoverySource)
        .filter(
            DiscoverySource.provider == provider,
            DiscoverySource.board_token == board_token,
        )
        .first()
        is not None
    )


def _comeet_from_url(
    db: Session, board_url: str, lookup
) -> tuple[str, str, Optional[str]]:
    """Return ``(uid, token, page company name)`` for a Comeet URL.

    One lookup request is made, after the URL and the duplicate check have
    passed, so a rejected or duplicate add sends nothing.
    """
    try:
        slug, uid = parse_comeet_url(board_url)
    except ValueError as exc:
        raise _unprocessable(str(exc)) from exc
    if _exists(db, "comeet", uid):
        raise _conflict("comeet", uid)
    try:
        found = lookup(slug, uid)
    except ValueError as exc:
        raise _unprocessable(f"{_COMEET_URL_MESSAGE}. {_COMEET_BY_HAND}") from exc
    if not found.ok:
        raise _unprocessable(
            f"{found.error or 'The Comeet page could not be read'}. {_COMEET_BY_HAND}"
        )
    return uid, found.token, found.company_name or slug


@router.post(
    "/sources",
    response_model=DiscoverySourceRead,
    status_code=status.HTTP_201_CREATED,
)
def create_source(
    payload: DiscoverySourceCreate,
    db: Session = Depends(get_db),
    lookup=Depends(get_comeet_lookup),
) -> DiscoverySource:
    company_name = _clean(payload.company_name)
    api_token: Optional[str] = None
    from_comeet_url = False
    if payload.board_url is not None:
        if (
            payload.provider is not None
            or payload.board_token is not None
            or payload.api_token is not None
        ):
            raise _unprocessable(
                "Give either board_url or provider and board_token, not both"
            )
        if _url_host(payload.board_url) in _COMEET_HOSTS:
            provider = "comeet"
            from_comeet_url = True
            board_token, api_token, page_name = _comeet_from_url(
                db, payload.board_url, lookup
            )
            company_name = company_name or page_name or board_token
        else:
            try:
                provider, board_token = parse_board_url(payload.board_url)
            except ValueError as exc:
                raise _unprocessable(str(exc)) from exc
            if provider == "workday":
                # "acme.wd5.myworkdayjobs.com/External" is no company name.
                company_name = company_name or board_token.split(".")[0].capitalize()
            elif provider == "eightfold":
                company_name = company_name or board_token.split("/")[1].split(".")[0].capitalize()
            elif provider == "amazon":
                company_name = company_name or "Amazon"
            elif provider == "wpjobmanager":
                company_name = company_name or job_boards.WPJM_NAMES.get(board_token, board_token)
            elif provider == "deloitte":
                company_name = company_name or job_boards.DELOITTE_NAME
            elif provider == "jsearch":
                company_name = company_name or jsearch.company_of(board_token) or board_token
            elif provider == "lever":
                company_name = company_name or _CAREERS_NAMES.get(board_token) or board_token.removesuffix(
                    job_boards.LEVER_EU_SUFFIX
                )
            company_name = company_name or board_token
    else:
        provider = payload.provider
        board_token = _clean(payload.board_token)
        if provider is None or not board_token or (not company_name and provider != "jsearch"):
            raise _unprocessable(
                "provider, board_token and company_name are required "
                "unless board_url is given"
            )
        if provider == "jsearch":
            # ADR-016: a search, "<country>:<query>", named by its query.
            if payload.api_token is not None:
                raise _unprocessable("api_token is only used for comeet sources")
            try:
                board_token = jsearch.normalize_token(board_token)
            except ValueError as exc:
                raise _unprocessable(str(exc)) from exc
            company_name = company_name or jsearch.company_of(board_token) or board_token.partition(":")[2]
        elif provider == "comeet":
            # Checked here, not in the schema, so a rejected token is not echoed.
            try:
                board_token = job_boards.normalize_comeet_uid(board_token)
                api_token = job_boards.normalize_comeet_token(payload.api_token)
            except ValueError as exc:
                raise _unprocessable(str(exc)) from exc
        elif payload.api_token is not None:
            raise _unprocessable("api_token is only used for comeet sources")
        elif provider == "workday":
            try:
                board_token = job_boards.normalize_workday_token(board_token)
            except ValueError as exc:
                raise _unprocessable(str(exc)) from exc
        elif provider == "eightfold":
            try:
                board_token = job_boards.normalize_eightfold_token(board_token)
            except ValueError as exc:
                raise _unprocessable(str(exc)) from exc
        elif provider == "amazon":
            try:
                board_token = job_boards.normalize_amazon_token(board_token)
            except ValueError as exc:
                raise _unprocessable(str(exc)) from exc
        elif provider == "wpjobmanager":
            try:
                board_token = job_boards.normalize_wpjm_token(board_token)
            except ValueError as exc:
                raise _unprocessable(str(exc)) from exc
        elif provider == "deloitte":
            try:
                board_token = job_boards.normalize_deloitte_token(board_token)
            except ValueError as exc:
                raise _unprocessable(str(exc)) from exc

    # The Comeet URL path already checked before its lookup request.
    if not from_comeet_url and _exists(db, provider, board_token):
        raise _conflict(provider, board_token)

    source = DiscoverySource(
        provider=provider,
        board_token=board_token,
        company_name=company_name,
        enabled=payload.enabled,
        api_token=api_token,
    )
    db.add(source)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise _conflict(provider, board_token) from exc
    db.refresh(source)
    return source


@router.patch("/sources/{source_id}", response_model=DiscoverySourceRead)
def update_source(
    source_id: str,
    payload: DiscoverySourceUpdate,
    db: Session = Depends(get_db),
) -> DiscoverySource:
    source = _get_source_or_404(db, source_id)
    if payload.api_token is not None:
        # Rejected here, not by the schema, so the token is not echoed back.
        raise _unprocessable("api_token cannot be changed; delete and re-add the source")
    if payload.company_name is not None:
        company_name = _clean(payload.company_name)
        if not company_name:
            raise _unprocessable("company_name must not be blank")
        source.company_name = company_name
    if payload.enabled is not None:
        source.enabled = payload.enabled
    db.commit()
    db.refresh(source)
    return source


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: str, db: Session = Depends(get_db)) -> Response:
    source = _get_source_or_404(db, source_id)
    db.delete(source)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- Workday and Microsoft, read by the browser extension ----
#
# These sites turn the backend away, so the extension reads them from the
# user's own browser and hands the result over here.

BROWSER_SCAN_MAX_JOBS = 200
BROWSER_SCAN_MAX_DESCRIPTION = 200_000


class BrowserScanResult(BaseModel):
    source_id: str
    jobs: list[dict] = Field(default_factory=list, max_length=BROWSER_SCAN_MAX_JOBS)
    labels: list[str] = Field(default_factory=list, max_length=50)
    # The HTTP status that stopped the browser, when the site turned it away.
    stopped: Optional[int] = None


#: New jobs the extension reads per careers site (MAX_DETAILS in its scans).
BROWSER_SCAN_BATCH = 40


@router.get("/browser-scan/plan")
def browser_scan_plan(db: Session = Depends(get_db)) -> dict:
    """What the extension should read: the enabled sources only a browser can
    read, and the filter.

    ``known_ids`` are postings the app already holds, so the browser does not
    read their descriptions again.
    """
    filters = get_discovery_filters()
    known = {
        row[0]
        for model in (Job, JobCapture)
        for row in db.query(model.external_job_id)
        .filter(model.source_platform.in_(("workday", "eightfold")), model.external_job_id.isnot(None))
        .all()
    }
    now = datetime.now(timezone.utc)
    sources = []
    for source in (
        db.query(DiscoverySource)
        .filter(DiscoverySource.enabled.is_(True))
        .order_by(DiscoverySource.created_at)
    ):
        if jsearch.resting(source, now):
            continue
        how = job_boards.browser_source_plan(source.provider, source.board_token)
        if how is not None:
            sources.append({"id": source.id, "company_name": source.company_name, **how})
    return {
        "locations": list(filters.locations),
        "keywords": list(filters.include_keywords),
        "known_ids": sorted(known),
        "max_new": filters.max_new_per_run,
        "sources": sources,
    }


@router.post("/browser-scan/results")
def browser_scan_results(payload: BrowserScanResult, db: Session = Depends(get_db)) -> dict:
    """File what the extension read for one source.

    The postings go through the same filter, duplicate check and limit as a
    scan the backend made itself; they arrive as pending captures.
    """
    source = db.get(DiscoverySource, payload.source_id)
    if source is None or not job_boards.is_browser_source(source.provider, source.board_token):
        raise HTTPException(status_code=404, detail="no source the browser reads has this id")
    filters = get_discovery_filters()
    jobs = [
        {**job, "description": str(job.get("description") or "")[:BROWSER_SCAN_MAX_DESCRIPTION]}
        for job in payload.jobs
        if isinstance(job, dict)
    ]

    def canned(provider: str, board_token: str, **_: object):
        if payload.stopped:
            return job_boards.BoardFetchResult(
                ok=False,
                postings=[],
                error=f"the site turned the browser away (HTTP {payload.stopped})",
                error_kind=job_boards.ERROR_RATE_LIMITED,
            )
        return job_boards.BoardFetchResult(
            ok=True,
            postings=job_boards.postings_from_browser(
                provider, board_token, jobs, locations=list(filters.locations), labels=payload.labels
            ),
            error=None,
            error_kind=None,
        )

    try:
        run = run_discovery(db, source_ids=[source.id], trigger="manual", fetch=canned)
    except DiscoveryRunInProgress as exc:
        raise HTTPException(status_code=409, detail="A scan is already running. Try again when it finishes.") from exc
    if len(payload.jobs) >= BROWSER_SCAN_BATCH:
        # The browser stopped at its own limit, so more may be waiting.
        source.read_in_full = False
        db.commit()
    results = run.source_results if isinstance(getattr(run, "source_results", None), list) else []
    return {"run_id": run.id, "status": run.status, "result": results[0] if results else None}


@router.get("/filters", response_model=DiscoveryFilters)
def read_filters() -> DiscoveryFilters:
    return get_discovery_filters()


@router.put("/filters", response_model=DiscoveryFilters)
def replace_filters(payload: DiscoveryFilters, db: Session = Depends(get_db)) -> DiscoveryFilters:
    if payload != get_discovery_filters():
        # Other filters let other jobs through, so every board is read again.
        db.query(DiscoverySource).update({"read_in_full": False}, synchronize_session=False)
        db.commit()
    return set_discovery_filters(payload)


def get_board_fetcher():
    """Dependency that supplies the board fetch function; tests override it."""
    return job_boards.fetch_postings


class FindBoard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: str = Field(min_length=1, max_length=256)


@router.get("/unwatched-companies")
def unwatched_companies(db: Session = Depends(get_db)) -> list[dict]:
    """Companies whose jobs came from alerts or searches, with no board here."""
    return board_finder.unwatched_companies(db)


@router.post("/find-board")
def find_board(payload: FindBoard, fetch=Depends(get_board_fetcher)) -> list[dict]:
    """Look for the company's board on Greenhouse, Lever and Ashby. Adds nothing."""
    return board_finder.find_boards(payload.company, get_discovery_filters(), fetch)


def get_alert_mailbox():
    """Dependency that supplies the alert mailbox; tests override it."""
    from .. import gmail_job_alerts

    return gmail_job_alerts.GmailAlertMailbox()


@router.post(
    "/run",
    response_model=DiscoveryRunStarted,
    status_code=status.HTTP_201_CREATED,
)
def start_run(
    payload: Optional[DiscoveryRunRequest] = Body(None),
    db: Session = Depends(get_db),
    fetch=Depends(get_board_fetcher),
    mailbox=Depends(get_alert_mailbox),
) -> DiscoveryRunStarted:
    try:
        run = run_discovery(
            db,
            source_ids=payload.source_ids if payload is not None else None,
            trigger="manual",
            again=payload.again if payload is not None else False,
            fetch=fetch,
        )
    except UnknownDiscoverySource as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "message": "Discovery source not found",
                "source_ids": exc.source_ids,
            },
        ) from exc
    except DiscoveryRunInProgress as exc:
        raise _run_in_progress(exc) from exc
    answer = DiscoveryRunStarted.model_validate(run)
    if payload is not None and payload.alerts and answer.status == "completed":
        # Here and not from the page, so closing the page does not lose it.
        answer.alerts = _alerts_after_run(db, mailbox)
    return answer


def _alerts_after_run(db: Session, mailbox) -> DiscoveryAlertsOutcome:
    """The alert check after a run. Its failure never hides the run's result."""
    try:
        run = check_alerts(db, mailbox)
        return DiscoveryAlertsOutcome(run=DiscoveryRunRead.model_validate(run))
    except HTTPException as exc:
        return DiscoveryAlertsOutcome(error={"status": exc.status_code, "detail": exc.detail})
    except Exception:
        db.rollback()
        logger.exception("the alert check after a discovery run failed")
        return DiscoveryAlertsOutcome(
            error={"status": 500, "detail": {"message": "The emails could not be read."}}
        )


@router.post(
    "/import",
    response_model=DiscoveryRunRead,
    status_code=status.HTTP_201_CREATED,
)
def import_run(
    payload: DiscoveryImportRequest, db: Session = Depends(get_db)
) -> DiscoveryRun:
    """File externally found postings as unconfirmed captures. No outbound request."""
    try:
        return import_postings(
            db, source_label=payload.source_label, items=payload.postings
        )
    except DiscoveryRunInProgress as exc:
        raise _run_in_progress(exc) from exc


@router.post("/chat-jobs")
def chat_jobs(
    payload: ChatJobsRequest, db: Session = Depends(get_db), fetch=Depends(get_board_fetcher)
) -> dict:
    """File the jobs the extension read from the chat or Jobify page the user has open."""
    from ..chat_jobs import file_chat_jobs

    try:
        return file_chat_jobs(db, payload.jobs, fetch, payload.source)
    except DiscoveryRunInProgress as exc:
        raise HTTPException(status_code=409, detail="A search is running. Try again when it finishes.") from exc


@router.post(
    "/alerts/check",
    response_model=DiscoveryRunRead,
    status_code=status.HTTP_201_CREATED,
)
def check_alerts(
    db: Session = Depends(get_db), mailbox=Depends(get_alert_mailbox)
) -> DiscoveryRun:
    """Read the LinkedIn job-alert emails and file their postings. Gmail is read-only."""
    from .. import gmail_client, gmail_job_alerts

    try:
        return gmail_job_alerts.check_job_alerts(db, fetch=mailbox)
    except gmail_client.GmailNotConfiguredError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": (
                    "Gmail is not configured. Set up Gmail in Settings before "
                    "checking job alerts."
                ),
                "missing": exc.missing,
            },
        ) from exc
    except gmail_client.GmailNotConnectedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": (
                    str(exc)
                    if isinstance(exc, gmail_client.GmailLoginExpiredError)
                    else "Gmail is not connected. Connect Gmail in Settings before "
                    "checking job alerts."
                )
            },
        ) from exc
    except DiscoveryRunInProgress as exc:
        raise _run_in_progress(exc) from exc


@router.get("/runs", response_model=list[DiscoveryRunRead])
def list_runs(
    limit: int = Query(20, ge=1, le=200), db: Session = Depends(get_db)
) -> list[DiscoveryRun]:
    return list(
        db.query(DiscoveryRun)
        .order_by(DiscoveryRun.started_at.desc(), DiscoveryRun.id.desc())
        .limit(limit)
        .all()
    )


@router.get("/runs/{run_id}", response_model=DiscoveryRunRead)
def get_run(run_id: str, db: Session = Depends(get_db)) -> DiscoveryRun:
    run = db.get(DiscoveryRun, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"message": "Discovery run not found"},
        )
    return run
