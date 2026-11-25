from __future__ import annotations

from typing import Optional
from urllib.parse import unquote, urlsplit

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import job_boards
from ..db import get_db
from ..discovery import (
    DiscoveryRunInProgress,
    UnknownDiscoverySource,
    import_postings,
    run_discovery,
)
from ..discovery_settings import get_discovery_filters, set_discovery_filters
from ..models import DiscoveryRun, DiscoverySource
from ..schemas import (
    DiscoveryFilters,
    DiscoveryImportRequest,
    DiscoveryRunRead,
    DiscoveryRunRequest,
    DiscoverySourceCreate,
    DiscoverySourceRead,
    DiscoverySourceUpdate,
)

router = APIRouter(prefix="/discovery", tags=["discovery"])


# Board hosts the watchlist accepts, and the provider each one maps to.
_BOARD_HOSTS = {
    "boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
}

_UNSUPPORTED_URL_MESSAGE = (
    "Unsupported board URL; supported providers: greenhouse "
    "(https://boards.greenhouse.io/<board_token>), lever "
    "(https://jobs.lever.co/<board_token>) and ashby "
    "(https://jobs.ashbyhq.com/<board_token>)"
)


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
    return provider, token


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


@router.post(
    "/sources",
    response_model=DiscoverySourceRead,
    status_code=status.HTTP_201_CREATED,
)
def create_source(
    payload: DiscoverySourceCreate, db: Session = Depends(get_db)
) -> DiscoverySource:
    company_name = _clean(payload.company_name)
    if payload.board_url is not None:
        if payload.provider is not None or payload.board_token is not None:
            raise _unprocessable(
                "Give either board_url or provider and board_token, not both"
            )
        try:
            provider, board_token = parse_board_url(payload.board_url)
        except ValueError as exc:
            raise _unprocessable(str(exc)) from exc
        company_name = company_name or board_token
    else:
        provider = payload.provider
        board_token = _clean(payload.board_token)
        if provider is None or not board_token or not company_name:
            raise _unprocessable(
                "provider, board_token and company_name are required "
                "unless board_url is given"
            )

    duplicate = (
        db.query(DiscoverySource)
        .filter(
            DiscoverySource.provider == provider,
            DiscoverySource.board_token == board_token,
        )
        .first()
    )
    conflict = HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "message": "Source already exists for this provider and board_token",
            "provider": provider,
            "board_token": board_token,
        },
    )
    if duplicate is not None:
        raise conflict

    source = DiscoverySource(
        provider=provider,
        board_token=board_token,
        company_name=company_name,
        enabled=payload.enabled,
    )
    db.add(source)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise conflict from exc
    db.refresh(source)
    return source


@router.patch("/sources/{source_id}", response_model=DiscoverySourceRead)
def update_source(
    source_id: str,
    payload: DiscoverySourceUpdate,
    db: Session = Depends(get_db),
) -> DiscoverySource:
    source = _get_source_or_404(db, source_id)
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


@router.get("/filters", response_model=DiscoveryFilters)
def read_filters() -> DiscoveryFilters:
    return get_discovery_filters()


@router.put("/filters", response_model=DiscoveryFilters)
def replace_filters(payload: DiscoveryFilters) -> DiscoveryFilters:
    return set_discovery_filters(payload)


def get_board_fetcher():
    """Dependency that supplies the board fetch function; tests override it."""
    return job_boards.fetch_postings


@router.post(
    "/run",
    response_model=DiscoveryRunRead,
    status_code=status.HTTP_201_CREATED,
)
def start_run(
    payload: Optional[DiscoveryRunRequest] = Body(None),
    db: Session = Depends(get_db),
    fetch=Depends(get_board_fetcher),
) -> DiscoveryRun:
    try:
        return run_discovery(
            db,
            source_ids=payload.source_ids if payload is not None else None,
            trigger="manual",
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


def get_alert_mailbox():
    """Dependency that supplies the alert mailbox; tests override it."""
    from .. import gmail_job_alerts

    return gmail_job_alerts.GmailAlertMailbox()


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
                    "Gmail is not connected. Connect Gmail in Settings before "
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
