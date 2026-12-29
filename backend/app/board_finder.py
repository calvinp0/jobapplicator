"""Companies seen in alerts and searches that have no board here yet, and a
look for their board on the three applicant systems that publish them openly.
"""

from __future__ import annotations

from typing import Any, Callable

from sqlalchemy.orm import Session

from .discovery import passes_filters
from .introductions import employer_words, same_employer
from .models import DiscoverySource, JobCapture
from .schemas import DiscoveryFilters

SEEN_THROUGH = ("gmail_job_alert", "aggregator_search", "chat_share", "job_site_page", "browser_extension_current_page")
PROVIDERS = ("greenhouse", "lever", "ashby")
MAX_COMPANIES = 30


def unwatched_companies(db: Session) -> list[dict[str, Any]]:
    """``[{company, jobs, example}]``, most jobs first."""
    seen: dict[tuple[str, ...], dict[str, Any]] = {}
    rows = (
        db.query(JobCapture.company, JobCapture.title)
        .filter(JobCapture.capture_method.in_(SEEN_THROUGH), JobCapture.dismissed_at.is_(None))
        .order_by(JobCapture.captured_at.desc())
    )
    for company, title in rows:
        key = tuple(employer_words(company))
        if key:
            row = seen.setdefault(key, {"company": company, "jobs": 0, "example": title or ""})
            row["jobs"] += 1
    watched = [name for (name,) in db.query(DiscoverySource.company_name)]
    found = [r for r in seen.values() if not any(same_employer(name, r["company"]) for name in watched)]
    return sorted(found, key=lambda r: -r["jobs"])[:MAX_COMPANIES]


def find_boards(company: str, filters: DiscoveryFilters, fetch: Callable[..., Any]) -> list[dict[str, Any]]:
    """Boards under the company's own name. The name is only a guess at the
    address, so each comes with examples for the user to recognise."""
    words = employer_words(company)
    if not words:
        return []
    places = filters.model_copy(update={"include_keywords": [], "exclude_keywords": []})
    found = []
    for provider in PROVIDERS:
        for token in dict.fromkeys(("".join(words), "-".join(words))):
            result = fetch(provider, token)
            if not result.ok or not result.postings:
                continue
            near = [p for p in result.postings if passes_filters(p, places)]
            found.append(
                {
                    "provider": provider,
                    "board_token": token,
                    "jobs": len(result.postings),
                    "in_your_places": len(near),
                    "examples": [p.title for p in (near or result.postings)[:3]],
                }
            )
            break
    return found
