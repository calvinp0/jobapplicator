"""Find applications the user made but never recorded, from hiring mail.

The applicant applied to some jobs outside the app and did not mark them
applied, so the per-application Gmail sync never looked for their replies.
This module matches hiring mail to jobs that have no application yet and
proposes each match; nothing is recorded until the user confirms one.

Only metadata is read (subject, sender, date, the preview snippet), with the
read-only Gmail scope. Matching is pure and needs no Gmail, so it is tested
on plain dicts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Optional, Sequence

from .gmail_application_classifier import (
    LABEL_TO_EMAIL_LINK_STATUS,
    candidate_from_metadata,
    classify_candidate,
)
from .gmail_application_search import ATS_DOMAINS, _parse_gmail_date, _quote_phrase

#: Companies named in one Gmail query; more are searched in further queries.
COMPANIES_PER_QUERY = 25
#: Messages read per query, newest first.
MESSAGES_PER_QUERY = 100
DEFAULT_WINDOW_DAYS = 365
MAX_WINDOW_DAYS = 730

_DASHES = re.compile(r"[\u2010-\u2015\u2212]")
_SPACES = re.compile(r"\s+")


def _norm(text: Any) -> str:
    """Lower case, one kind of dash, single spaces: titles are written loosely."""
    value = _DASHES.sub("-", str(text or "").lower())
    return _SPACES.sub(" ", value).strip()


def _slug(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def _sender_domain(sender: str) -> str:
    match = re.search(r"<([^>]+)>", sender or "")
    address = match.group(1) if match else (sender or "")
    return address.rsplit("@", 1)[1].lower() if "@" in address else ""


def _from_hiring_system(message: dict[str, Any]) -> bool:
    domain = _sender_domain(str(message.get("from") or ""))
    return any(domain == d or domain.endswith("." + d) for d in ATS_DOMAINS)


@dataclass(frozen=True)
class OpenJob:
    """A job with no application yet."""

    id: str
    company: str
    title: str


@dataclass
class FoundEmail:
    message_id: str
    thread_id: Optional[str]
    subject: Optional[str]
    sender: Optional[str]
    snippet: Optional[str]
    received_at: Optional[datetime]
    classification: str


@dataclass
class Proposal:
    """Mail that points at one job, or at a company whose job is unclear."""

    company: str
    #: Set when the mail names the job, or the company has one open job.
    job_id: Optional[str]
    job_title: Optional[str]
    #: The company's open jobs, for the user to choose from when unclear.
    candidate_jobs: list[OpenJob] = field(default_factory=list)
    emails: list[FoundEmail] = field(default_factory=list)

    @property
    def applied_on(self) -> Optional[datetime]:
        """The confirmation's date, else the first reply's: when they applied."""
        dated = [e for e in self.emails if e.received_at is not None]
        confirmations = [e for e in dated if e.classification == "submission_confirmation"]
        pool = confirmations or dated
        return min((e.received_at for e in pool), default=None)

    @property
    def latest(self) -> Optional[datetime]:
        return max((e.received_at for e in self.emails if e.received_at), default=None)


def _companies(jobs: Iterable[OpenJob]) -> list[str]:
    seen: dict[str, str] = {}
    for job in jobs:
        key = _norm(job.company)
        if len(_slug(job.company)) >= 3 and key not in seen:
            seen[key] = job.company.strip()
    return sorted(seen.values(), key=str.lower)


def build_queries(jobs: Sequence[OpenJob], window_days: int) -> list[str]:
    """One query per batch of companies: hiring mail that names one of them.

    Mail must come from a hiring system or from the company itself, so a
    newsletter or a LinkedIn alert that mentions the company is not read.
    """
    companies = _companies(jobs)
    queries = []
    for start in range(0, len(companies), COMPANIES_PER_QUERY):
        batch = companies[start : start + COMPANIES_PER_QUERY]
        names = [_quote_phrase(c) for c in batch]
        senders = [f"from:{d}" for d in ATS_DOMAINS] + [f"from:{_slug(c)}" for c in batch]
        queries.append(
            f"({' OR '.join(n for n in names if n)}) newer_than:{window_days}d "
            f"({' OR '.join(senders)})"
        )
    return queries


def _company_of(message: dict[str, Any], companies: Sequence[str]) -> Optional[str]:
    """The company the mail is about; the longest name wins a tie."""
    text = _norm(f"{message.get('subject') or ''} {message.get('snippet') or ''} {message.get('from') or ''}")
    domain = _sender_domain(str(message.get("from") or "")).replace(".", "")
    hits = [c for c in companies if _norm(c) in text or (_slug(c) and _slug(c) in domain)]
    return max(hits, key=len) if hits else None


def match_messages(
    messages: Iterable[dict[str, Any]],
    jobs: Sequence[OpenJob],
    already_linked: Iterable[str] = (),
) -> list[Proposal]:
    """Group hiring mail into proposals, newest first, named jobs before unclear ones.

    Mail the classifier calls unrelated or cannot place is left out, and so is
    mail already linked to an application.
    """
    linked = set(already_linked)
    by_company: dict[str, list[OpenJob]] = {}
    for job in jobs:
        if len(_slug(job.company)) >= 3:
            by_company.setdefault(_norm(job.company), []).append(job)
    companies = [group[0].company for group in by_company.values()]

    proposals: dict[str, Proposal] = {}
    seen: set[str] = set()
    for message in messages:
        message_id = message.get("id")
        if not isinstance(message_id, str) or message_id in linked or message_id in seen:
            continue
        seen.add(message_id)
        company = _company_of(message, companies)
        if company is None:
            continue
        label = classify_candidate(candidate_from_metadata(message)).classification
        if LABEL_TO_EMAIL_LINK_STATUS.get(label) is None:
            continue
        open_jobs = by_company[_norm(company)]
        text = _norm(f"{message.get('subject') or ''} {message.get('snippet') or ''}")
        named = [j for j in open_jobs if _norm(j.title) and _norm(j.title) in text]
        # The company's own address also sends receipts, rewards and course
        # replies; such mail counts only when it names one of the jobs.
        if not named and not _from_hiring_system(message):
            continue
        # The longest title wins: "Senior HPC AI Engineer" over "AI Engineer".
        job = max(named, key=lambda j: len(j.title)) if named else (
            open_jobs[0] if len(open_jobs) == 1 else None
        )
        key = f"job:{job.id}" if job else f"company:{_norm(company)}"
        proposal = proposals.get(key)
        if proposal is None:
            proposal = proposals[key] = Proposal(
                company=company,
                job_id=job.id if job else None,
                job_title=job.title if job else None,
                candidate_jobs=[] if job else sorted(open_jobs, key=lambda j: j.title.lower()),
            )
        proposal.emails.append(
            FoundEmail(
                message_id=message_id,
                thread_id=message.get("thread_id"),
                subject=message.get("subject"),
                sender=message.get("from"),
                snippet=message.get("snippet"),
                received_at=_parse_gmail_date(str(message.get("date") or "")),
                classification=label,
            )
        )

    for proposal in proposals.values():
        proposal.emails.sort(key=lambda e: (e.received_at is None, e.received_at))
    return sorted(
        proposals.values(),
        key=lambda p: (p.job_id is None, -(p.latest.timestamp() if p.latest else 0)),
    )
