"""Jobs shared in a chat the user has open (ADR-020).

The extension sends only a title and a link per job, read from the page on a
press of its button; for a Workday job it adds what the site told the user's
own browser. This module reads the full posting from the boards that publish
theirs openly (Greenhouse, Lever, Ashby) and files the new ones for review.
"""

from __future__ import annotations

import dataclasses
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from .discovery import IntakePosting, passes_filters, run_intake
from .job_boards import LEVER_EU_SUFFIX, BoardFetchResult, NormalizedPosting, html_to_text
from .models import DiscoverySource
from .schemas import ChatJob, DiscoveryFilters
from .url_canonicalizer import canonicalize_job_url

CAPTURE_METHOD = "chat_share"
LABEL = "WhatsApp group"

_GREENHOUSE_HOSTS = ("job-boards.greenhouse.io", "boards.greenhouse.io", "job-boards.eu.greenhouse.io")
_LEVER_HOSTS = {"jobs.lever.co": "", "jobs.eu.lever.co": LEVER_EU_SUFFIX}
_SITE_WORDS = frozenset({"www", "jobs", "job", "careers", "career", "apply", "boards", "join", "work"})


def board_of(url: str) -> Optional[tuple[str, str, str]]:
    """``(provider, board token, posting id as that board's postings carry it)``."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    path = [s for s in parts.path.split("/") if s]
    if host in _GREENHOUSE_HOSTS and len(path) >= 3 and path[1] == "jobs" and path[2].isdigit():
        return "greenhouse", path[0], f"{path[0]}:{path[2]}"
    if host in _LEVER_HOSTS and len(path) >= 2:
        return "lever", path[0] + _LEVER_HOSTS[host], f"{path[0]}:{path[1]}"
    if host == "jobs.ashbyhq.com" and len(path) >= 2:
        return "ashby", path[0], f"{path[0]}:{path[0]}/{path[1]}"
    return None


def company_from_address(url: str) -> Optional[str]:
    """A readable guess: ``jobs.intuit.com`` is Intuit, ``kla.wd1...`` is KLA."""
    board = board_of(url)
    if board is not None:
        word = board[1].removesuffix(LEVER_EU_SUFFIX)
    else:
        labels = [l for l in (urlsplit(url).hostname or "").lower().split(".") if l not in _SITE_WORDS]
        word = labels[0] if labels else ""
    word = re.sub(r"[-_]+", " ", word).strip()
    if not word or word in ("linkedin", "lnkd"):
        return None
    return word.upper() if len(word) <= 3 else word.title()


def passes(posting: NormalizedPosting, filters: DiscoveryFilters) -> bool:
    """The user's filters, but nothing is ruled out by what is not known: a
    bare title is not held to the keywords, nor an unnamed place to the places."""
    unknown: dict[str, Any] = {}
    if not posting.description_text:
        unknown["include_keywords"] = []
    if not posting.location:
        unknown["locations"] = []
    return passes_filters(posting, filters.model_copy(update=unknown))


def _as_posting(job: ChatJob) -> Optional[NormalizedPosting]:
    if not job.title:
        return None
    canonical = canonicalize_job_url(job.url)
    workday = (urlsplit(job.url).hostname or "").lower().endswith(".myworkdayjobs.com")
    return NormalizedPosting(
        provider="workday" if workday else canonical.source_platform,
        external_job_id=(job.external_job_id if workday else canonical.external_job_id) or "",
        title=job.title,
        company_name=None,
        location=job.location or None,
        remote=None,
        url=canonical.canonical_url,
        canonical_url=canonical.canonical_url,
        description_text=html_to_text(job.description) if job.description else "",
        posted_at=None,
    )


def file_chat_jobs(
    db: Session, jobs: list[ChatJob], fetch: Callable[..., BoardFetchResult]
) -> dict[str, Any]:
    """File the new jobs; how many were new, known, filtered, closed or unreadable."""
    names = {(s.provider, s.board_token): s.company_name for s in db.query(DiscoverySource)}
    closed = unreadable = 0

    def collect() -> list[IntakePosting]:
        nonlocal closed, unreadable
        boards = sorted({b[:2] for b in (board_of(job.url) for job in jobs) if b})
        with ThreadPoolExecutor(max_workers=4) as pool:
            read = dict(zip(boards, pool.map(lambda b: fetch(*b), boards)))
        items = []
        for job in jobs:
            board = board_of(job.url)
            result = read[board[:2]] if board else None
            if board and result is not None and result.ok:
                posting = next((p for p in result.postings if p.external_job_id == board[2]), None)
                if posting is None:
                    closed += 1  # its own board no longer lists it
                    continue
            else:
                posting = _as_posting(job)
            if posting is None:
                unreadable += 1
                continue
            company = (names.get(board[:2]) if board else None) or posting.company_name
            company = company or job.company or company_from_address(job.url)
            items.append(IntakePosting(posting=dataclasses.replace(posting, company_name=company)))
        return items

    run = run_intake(
        db, trigger="import", capture_method=CAPTURE_METHOD, label=LABEL, collect=collect, passes=passes
    )
    entry = run.source_results[0] if run.source_results else {}
    counts = {key: entry.get(key, 0) for key in ("created", "duplicate", "filtered_out", "over_limit")}
    return {"status": run.status, **counts, "closed": closed, "unreadable": unreadable}
