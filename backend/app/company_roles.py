"""A company's open roles, scanned and scored for a referral shortlist.

A company scan reads every role a watched company lists in your places,
without the keyword filter, and keeps them apart from the To review inbox:
nothing becomes a job until you add one. A quick title screen
(:data:`TITLE_SCREEN`) sets aside roles plainly outside software work, so
only the rest are read in full and scored. A role a later full scan no
longer finds is marked gone.

Boards the backend may read (Eightfold, Amazon, Greenhouse, ...) are scanned
here; a Workday board is read by the browser extension, which asks for
:func:`browser_plan` and sends back what it read to
:func:`record_browser_result`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from . import job_boards, job_fit
from .discovery import passes_filters
from .discovery_settings import get_discovery_filters
from .models import CompanyRole, DiscoverySource, Job
from .url_canonicalizer import canonicalize_job_url
from .schemas import JobFit

#: The longest description kept for a role, as for a filed posting.
MAX_DESCRIPTION_CHARS = 30_000
#: Descriptions read per scan from a board whose list has none (Eightfold).
MAX_DESCRIBE_PER_SCAN = 80
#: Descriptions the browser reads per Workday board in one scan.
BROWSER_MAX_DETAILS = 150
#: A role's scoring flag older than this is taken to be a crashed call.
SCORING_STALE_AFTER = timedelta(minutes=15)

# Roles set aside before anything is read in full: lower-case words that
# start a word in the title, and the reason shown for them. Students and
# interns stay in. A role set aside here can be put back on the shortlist.
TITLE_SCREEN: tuple[tuple[str, str], ...] = (
    ("physical design", "chip design"),
    ("chip design", "chip design"),
    ("design verification", "chip verification"),
    ("formal verification", "chip verification"),
    ("dft", "chip design"),
    ("analog", "chip design"),
    ("asic", "chip design"),
    ("soc power", "chip design"),
    ("post silicon", "hardware"),
    ("hardware", "hardware"),
    ("hw", "hardware"),
    ("ic", "hardware"),
    ("foundry", "hardware"),
    ("packaging", "hardware"),
    ("si/pi", "hardware"),
    ("thermal", "hardware"),
    ("mechanical", "hardware"),
    ("manufacturing", "hardware"),
    ("equipment", "hardware"),
    ("q&r", "hardware"),
    ("technician", "hardware"),
    ("procurement", "not engineering"),
    ("recruit", "not engineering"),
    ("legal", "not engineering"),
    ("finance", "not engineering"),
    ("logistics", "not engineering"),
    ("facility", "not engineering"),
    ("account manager", "sales"),
    ("sales", "sales"),
    ("business develop", "sales"),
    ("marketplace specialist", "sales"),
    ("program manager", "program management"),
    ("manager", "people manager"),
    ("director", "people manager"),
)


def screen_title(title: Optional[str]) -> Optional[str]:
    """The reason a role is set aside by its title, or ``None`` to keep it."""
    text = (title or "").lower()
    for words, reason in TITLE_SCREEN:
        # Short words match only whole ("ic", not "icon"); longer ones also
        # start a longer word ("recruit" in "recruiter").
        end = r"(?![a-z0-9])" if len(words) <= 4 else ""
        if re.search(r"(?<![a-z0-9])" + re.escape(words) + end, text):
            return reason
    return None


_TRAILING_NOTE = re.compile(r"\s*\([^()]*\)\s*$")


def company_key(name: Optional[str]) -> str:
    """The name a company's roles are grouped under: lower case, single spaces.

    A note in brackets at the end is dropped, so "NVIDIA (careers site)" and
    "Nvidia" are one company.
    """
    text = " ".join((name or "").lower().split())
    return _TRAILING_NOTE.sub("", text) or text


def display_name(name: Optional[str]) -> str:
    """The company's name as written, without a note in brackets at the end."""
    text = " ".join((name or "").split())
    return _TRAILING_NOTE.sub("", text) or text


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def is_scoring(role: CompanyRole, now: Optional[datetime] = None) -> bool:
    started = _utc(role.fit_scoring_started_at)
    return started is not None and (now or _now()) - started < SCORING_STALE_AFTER


# ---- Recording what a scan found ------------------------------------------


@dataclass
class ListingCounts:
    listed: int = 0
    new: int = 0
    gone: int = 0
    set_aside: int = 0

    def as_dict(self) -> dict[str, int]:
        return {"listed": self.listed, "new": self.new, "gone": self.gone, "set_aside": self.set_aside}


def record_listing(
    db: Session,
    source: DiscoverySource,
    postings: list[job_boards.NormalizedPosting],
    *,
    complete: bool,
    now: Optional[datetime] = None,
) -> ListingCounts:
    """Store the roles one board lists; return what changed.

    ``complete`` says the list is the board's whole list for your places, so
    a role of this board's kind that is missing from it is marked gone. A
    posting with no description keeps the one already stored.
    """
    moment = now or _now()
    key = company_key(source.company_name)
    existing = {
        role.external_job_id: role
        for role in db.query(CompanyRole).filter(CompanyRole.company_key == key)
    }
    counts = ListingCounts()
    seen: set[str] = set()
    for posting in postings:
        external_id = (posting.external_job_id or "").strip()
        if not external_id or external_id in seen:
            continue
        seen.add(external_id)
        counts.listed += 1
        role = existing.get(external_id)
        if role is None:
            role = CompanyRole(
                company_key=key,
                company=source.company_name,
                external_job_id=external_id,
                first_seen_at=moment,
            )
            db.add(role)
            existing[external_id] = role
            counts.new += 1
        role.source_id = source.id
        role.provider = posting.provider
        role.title = posting.title[:512]
        role.location = (posting.location or "")[:512] or None
        role.url = posting.url[:2048]
        role.posted_at = posting.posted_at
        text = (posting.description_text or "").strip()
        if text:
            role.description_text = text[:MAX_DESCRIPTION_CHARS]
        role.last_seen_at = moment
        role.gone_at = None
        role.screen_reason = screen_title(posting.title)
        if role.screen_reason and not role.included:
            counts.set_aside += 1
    if complete:
        for external_id, role in existing.items():
            if external_id not in seen and role.provider == source.provider and role.gone_at is None:
                role.gone_at = moment
                counts.gone += 1
    db.commit()
    return counts


def is_kept(role: CompanyRole) -> bool:
    """On the shortlist: the title screen kept it, or you put it back."""
    return role.screen_reason is None or bool(role.included)


def needs_description(role: CompanyRole) -> bool:
    return role.gone_at is None and not (role.description_text or "").strip() and is_kept(role)


def scan_source(
    db: Session,
    source: DiscoverySource,
    *,
    fetch: Optional[Callable[..., job_boards.BoardFetchResult]] = None,
) -> dict[str, Any]:
    """Scan one board the backend may read; return its counts or its error."""
    fetch = fetch or job_boards.fetch_postings
    filters = get_discovery_filters()
    everything = filters.model_copy(update={"include_keywords": []})
    try:
        kwargs: dict[str, Any] = {}
        if source.provider in ("workday", "eightfold", "amazon"):
            kwargs = {"locations": list(filters.locations), "keywords": []}
        elif source.api_token is not None:
            kwargs = {"api_token": source.api_token}
        result = fetch(source.provider, source.board_token, **kwargs)
    except ValueError as exc:
        return {"source_id": source.id, "error": str(exc)[:300]}
    except Exception as exc:  # a board failure must not stop the scan
        return {"source_id": source.id, "error": f"{type(exc).__name__}: {exc}"[:300]}
    if not result.ok:
        return {"source_id": source.id, "error": (result.error or "board could not be read")[:300]}
    wanted = [p for p in result.postings if passes_filters(p, everything)]
    counts = record_listing(db, source, wanted, complete=True)
    described = 0
    describe = getattr(result, "describe", None)
    if describe is not None:
        by_id = {p.external_job_id: p for p in wanted}
        roles = (
            db.query(CompanyRole)
            .filter(CompanyRole.company_key == company_key(source.company_name))
            .all()
        )
        for role in roles:
            if described >= MAX_DESCRIBE_PER_SCAN:
                break
            posting = by_id.get(role.external_job_id)
            if posting is None or not needs_description(role):
                continue
            text = (describe(posting) or "").strip()
            described += 1
            if text:
                role.description_text = text[:MAX_DESCRIPTION_CHARS]
        db.commit()
    return {"source_id": source.id, "error": None, **counts.as_dict(), "described": described}


def browser_plan(db: Session, key: str) -> dict[str, Any]:
    """What the extension reads for a company's Workday boards.

    Every role in your places (no keyword search); descriptions only for
    roles the title screen keeps and the app does not yet hold in full.
    """
    filters = get_discovery_filters()
    sources = []
    for source in (
        db.query(DiscoverySource)
        .filter(DiscoverySource.provider == "workday", DiscoverySource.enabled.is_(True))
        .order_by(DiscoverySource.created_at)
    ):
        if company_key(source.company_name) != key:
            continue
        try:
            site_url, api_url = job_boards.workday_site(source.board_token)
        except ValueError:
            continue
        sources.append({"id": source.id, "company_name": source.company_name, "site_url": site_url, "api_url": api_url})
    known = [
        role.external_job_id
        for role in db.query(CompanyRole).filter(CompanyRole.company_key == key)
        if (role.description_text or "").strip()
    ]
    return {
        "locations": list(filters.locations),
        "keywords": [],
        "known_ids": sorted(known),
        "max_details": BROWSER_MAX_DETAILS,
        "title_exclude": [words for words, _ in TITLE_SCREEN],
        "report_all": True,
        "sources": sources,
    }


def record_browser_result(
    db: Session,
    source: DiscoverySource,
    *,
    listed: list[dict],
    jobs: list[dict],
    labels: list[str],
    stopped: Optional[int],
) -> dict[str, Any]:
    """Store what the extension read from one Workday board.

    ``listed`` is every role the site listed (no descriptions), ``jobs`` the
    ones it also read in full. A board that turned the browser away is not
    taken as a full list, so nothing is marked gone.
    """
    filters = get_discovery_filters()
    places = list(filters.locations)
    detailed = job_boards.workday_postings_from_browser(
        source.board_token, jobs, locations=places, labels=labels
    )
    everyone = job_boards.workday_postings_from_browser(
        source.board_token, listed, locations=places, labels=labels
    )
    by_id = {p.external_job_id: p for p in everyone}
    for posting in detailed:
        by_id[posting.external_job_id] = posting
    counts = record_listing(
        db, source, list(by_id.values()), complete=not stopped and bool(listed)
    )
    return {
        "source_id": source.id,
        "error": f"the site turned the browser away (HTTP {stopped})" if stopped else None,
        **counts.as_dict(),
        "described": sum(1 for p in detailed if p.description_text),
    }


# ---- Scoring one role -------------------------------------------------------


class RoleNotFound(LookupError):
    pass


class RoleBusy(Exception):
    message = "This role is already being scored."


def _claim(db: Session, role_id: str) -> datetime:
    now = _now()
    result = db.execute(
        update(CompanyRole)
        .where(
            CompanyRole.id == role_id,
            or_(
                CompanyRole.fit_scoring_started_at.is_(None),
                CompanyRole.fit_scoring_started_at < now - SCORING_STALE_AFTER,
            ),
        )
        .values(fit_scoring_started_at=now, fit_scoring_error=None)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    if result.rowcount == 0:
        if db.get(CompanyRole, role_id, populate_existing=True) is None:
            raise RoleNotFound(role_id)
        raise RoleBusy(role_id)
    return now


def score_role(db: Session, role_id: str) -> JobFit:
    """Score one role against the candidate files and store the result."""
    role = db.get(CompanyRole, role_id)
    if role is None:
        raise RoleNotFound(role_id)
    token = _claim(db, role_id)
    error: Optional[str] = None
    try:
        role = db.get(CompanyRole, role_id, populate_existing=True)
        if role is None:
            raise RoleNotFound(role_id)
        fit = job_fit.evaluate_posting(db, role)
        role.fit_json = fit.model_dump_json()
        role.fit_score = fit.score
        role.fit_verdict = fit.verdict
        role.fit_scored_at = fit.scored_at
        role.fit_scoring_started_at = None
        role.fit_scoring_error = None
        db.commit()
        return fit
    except (job_fit.JobFitInputError, job_fit.JobFitCallError) as exc:
        error = exc.message
        raise
    except RoleNotFound:
        raise
    except Exception:
        error = "Scoring stopped unexpectedly."
        raise
    finally:
        try:
            db.rollback()
            db.execute(
                update(CompanyRole)
                .where(CompanyRole.id == role_id, CompanyRole.fit_scoring_started_at == token)
                .values(fit_scoring_started_at=None, fit_scoring_error=error)
                .execution_options(synchronize_session=False)
            )
            db.commit()
        except Exception:  # noqa: BLE001 - never mask the call's own outcome
            db.rollback()


# ---- Your history with each role --------------------------------------------


def _title_key(title: Optional[str]) -> str:
    return " ".join(re.sub(r"[^a-z0-9+#]+", " ", (title or "").lower()).split())


def history(db: Session, key: str) -> dict[str, dict[str, Any]]:
    """Your jobs at this company, keyed by role id they match.

    A job matches a role by the posting id, or by the same title when the
    ids differ (a job filed from another of the company's sites).
    """
    jobs = [
        job
        for job in db.query(Job)
        if key and (company_key(job.company) == key or company_key(job.company).startswith(key + " "))
    ]
    by_id = {job.external_job_id: job for job in jobs if job.external_job_id}
    by_title: dict[str, list[Job]] = {}
    for job in jobs:
        by_title.setdefault(_title_key(job.title), []).append(job)
    out: dict[str, dict[str, Any]] = {}
    for role in db.query(CompanyRole).filter(CompanyRole.company_key == key):
        job = by_id.get(role.external_job_id)
        if job is None:
            same = by_title.get(_title_key(role.title)) or []
            job = same[0] if len(same) == 1 else None
        if job is None:
            continue
        latest = max(job.applications, key=lambda a: a.created_at, default=None)
        out[role.id] = {
            "job_id": job.id,
            "application_status": latest.status if latest is not None else None,
            "applied_at": job.applied_at,
        }
    return out


class RoleNotReady(ValueError):
    """The role cannot become a job yet: its description was not read."""


def job_for_role(db: Session, role: CompanyRole) -> tuple[Job, bool]:
    """The job for this role, made from it when you have none: ``(job, made)``.

    A role you want a referral for goes through the same steps as any job
    (tailoring, drafts, tracking), so it becomes one. It is the job
    ``history`` already matches (by posting id, or the one job with the
    same title), else the job with the same address, else a new job with
    the role's description and its fit score, so it need not be scored again.
    """
    matched = history(db, role.company_key).get(role.id)
    if matched is not None:
        return db.get(Job, matched["job_id"]), False
    canonical = canonicalize_job_url(role.url).canonical_url if role.url else None
    for url in (canonical, role.url):
        if url:
            same = db.query(Job).filter(or_(Job.canonical_url == url, Job.external_url == url)).first()
            if same is not None:
                return same, False
    description = (role.description_text or "").strip()
    if not description:
        raise RoleNotReady("its description has not been read yet; scan the company again first")
    job = Job(
        source_platform=role.provider or "company_scan",
        external_url=role.url or None,
        source_url=role.url or None,
        canonical_url=canonical,
        external_job_id=role.external_job_id,
        company=display_name(role.company),
        title=role.title,
        location=role.location,
        description_text=description,
        fit_json=role.fit_json,
        fit_score=role.fit_score,
        fit_verdict=role.fit_verdict,
        fit_scored_at=role.fit_scored_at,
    )
    db.add(job)
    db.flush()
    return job, True
