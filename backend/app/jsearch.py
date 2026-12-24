"""JSearch searches as a discovery source (ADR-016).

A search is a :class:`~app.models.DiscoverySource` with provider ``jsearch``
whose ``board_token`` is ``<country>:<query>``, for example
``il:python developer in Haifa``. A run sends one ``GET`` to JSearch's
``/search-v2`` for one page of postings, with the operator's key in the
``x-api-key`` header. JSearch collects its listings from Google for Jobs; the
app sends nothing to LinkedIn or the other sites, and never fetches a
posting's link.

A query that starts with ``@`` is a company search: ``il:@Google`` keeps only
the postings Google itself is the employer of.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import urlencode

from . import job_boards
from .job_boards import (
    ERROR_BAD_PAYLOAD,
    ERROR_RATE_LIMITED,
    ERROR_UNAVAILABLE,
    MAX_EXTERNAL_ID_LENGTH,
    BoardFetchResult,
    NormalizedPosting,
)
from .url_canonicalizer import canonicalize_job_url

PROVIDER = "jsearch"
SEARCH_URL = "https://api.openwebninja.com/jsearch/search-v2"
MAX_QUERY_LENGTH = 200

#: No key is saved or set in the environment.
ERROR_NEEDS_KEY = "needs_key"
#: JSearch refused the key (HTTP 401 or 403).
ERROR_KEY_REJECTED = "key_rejected"

_COUNTRY = re.compile(r"^[a-z]{2}$")
_SPACES = re.compile(r"\s+")


def normalize_token(value: Any) -> str:
    """``<country>:<query>`` with a lower-case country and single spaces.

    Raises :class:`ValueError` with a message fit to show the operator.
    """
    text = value.strip() if isinstance(value, str) else ""
    country, sep, query = text.partition(":")
    country = country.strip().lower()
    query = _SPACES.sub(" ", query).strip()
    if not sep or not _COUNTRY.match(country):
        raise ValueError("A JSearch search needs a two-letter country code, for example il or us.")
    if query.startswith("@"):
        query = "@" + query[1:].strip()
        if len(query) < 3:
            raise ValueError("Name the company after the @, for example il:@Google.")
    if len(query) < 2 or len(query) > MAX_QUERY_LENGTH:
        raise ValueError(f"A JSearch query must be 2 to {MAX_QUERY_LENGTH} characters long.")
    return f"{country}:{query}"


def split_token(token: str) -> tuple[str, str]:
    country, _, query = normalize_token(token).partition(":")
    return country, query


def company_of(token: str) -> Optional[str]:
    """The employer of a company search (``il:@Google``), or ``None``."""
    query = token.partition(":")[2].strip()
    return (query[1:].strip() or None) if query.startswith("@") else None


def _from_company(posting: NormalizedPosting, company: str) -> bool:
    """The employer's name holds the company's as whole words ("Google Israel")."""
    pattern = rf"(?<!\w){re.escape(company)}(?!\w)"
    return re.search(pattern, posting.company_name or "", re.IGNORECASE) is not None


#: Each search is sent on about every third day: the free plan has few requests.
SEARCH_EVERY = timedelta(hours=60)


#: A board read in full is passed over for about a day. A little less than 24
#: hours, so that a daily run at a slightly earlier time still reads it.
BOARD_EVERY = timedelta(hours=20)


def resting(source, now: datetime) -> bool:
    """Whether a run passes over this source because it was read recently.

    One whose last read failed is read again, and so is a board that still had
    matching jobs waiting."""
    at = source.last_polled_at
    if at is None or source.last_error:
        return False
    search = source.provider == PROVIDER
    if not search and not source.read_in_full:
        return False
    age = now - (at if at.tzinfo else at.replace(tzinfo=timezone.utc))
    return age < (SEARCH_EVERY if search else BOARD_EVERY)


def date_posted_since(last_checked: Optional[datetime], now: datetime) -> str:
    """JSearch's ``date_posted`` window that covers the time since the last check."""
    if last_checked is None:
        return "month"
    # SQLite returns stored times without a zone; they are UTC.
    if last_checked.tzinfo is None:
        last_checked = last_checked.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    age = now - last_checked
    if age <= timedelta(days=1):
        return "today"
    if age <= timedelta(days=3):
        return "3days"
    if age <= timedelta(days=7):
        return "week"
    return "month"


def search_url(token: str, date_posted: str) -> str:
    country, query = split_token(token)
    company = company_of(token)
    if company:
        query = f"jobs at {company}"
    params = {
        "query": query,
        "country": country,
        "date_posted": date_posted,
        "num_pages": "1",
    }
    return f"{SEARCH_URL}?{urlencode(params)}"


def _status_failure(code: int) -> BoardFetchResult:
    if code in (401, 403):
        return job_boards._fail(
            ERROR_KEY_REJECTED,
            f"JSearch refused the API key (HTTP {code}). Check it in Settings.",
        )
    if code == 429:
        return job_boards._fail(
            ERROR_RATE_LIMITED,
            "JSearch's request limit is used up for now (HTTP 429).",
        )
    return job_boards._fail(ERROR_UNAVAILABLE, f"JSearch returned HTTP {code}")


def _jobs(payload: Any) -> Optional[list]:
    """The postings: ``data.jobs`` on ``/search-v2``, or a list in ``data``."""
    if not isinstance(payload, dict):
        return None
    data = payload.get("data")
    if isinstance(data, dict):
        jobs = data.get("jobs")
        return jobs if isinstance(jobs, list) else None
    return data if isinstance(data, list) else None


def _link(job: dict) -> Optional[str]:
    """The employer's own apply link when there is one, then JSearch's choices."""
    options = job.get("apply_options")
    options = [o for o in options if isinstance(o, dict)] if isinstance(options, list) else []
    for option in options:
        if option.get("is_direct") is True:
            url = job_boards._usable_url(option.get("apply_link"))
            if url:
                return url
    for candidate in (
        job.get("job_apply_link"),
        *(o.get("apply_link") for o in options),
        job.get("job_google_link"),
    ):
        url = job_boards._usable_url(candidate)
        if url:
            return url
    return None


def _location(job: dict) -> Optional[str]:
    text = job_boards._clean_str(job.get("job_location"))
    if text:
        return text
    parts = [job_boards._clean_str(job.get(key)) for key in ("job_city", "job_state", "job_country")]
    return ", ".join(p for p in parts if p) or None


def _posted_at(job: dict) -> Optional[datetime]:
    parsed = job_boards._parse_dt(job.get("job_posted_at_datetime_utc"))
    if parsed is not None:
        return parsed
    stamp = job.get("job_posted_at_timestamp")
    if isinstance(stamp, (int, float)) and not isinstance(stamp, bool) and stamp > 0:
        try:
            return datetime.fromtimestamp(stamp, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    return None


def to_posting(job: dict) -> Optional[NormalizedPosting]:
    job_id = job_boards._vendor_id(job.get("job_id"))
    title = job_boards._clean_str(job.get("job_title"))
    url = _link(job)
    if not job_id or not title or not url or len(job_id) > MAX_EXTERNAL_ID_LENGTH:
        return None
    remote = job.get("job_is_remote")
    return NormalizedPosting(
        provider=PROVIDER,
        # JSearch's own id, not tied to the query, so two searches that find
        # the same posting file it once.
        external_job_id=job_id,
        title=title,
        company_name=job_boards._clean_str(job.get("employer_name")),
        location=_location(job),
        remote=remote if isinstance(remote, bool) else None,
        url=url,
        canonical_url=canonicalize_job_url(url).canonical_url,
        description_text=job_boards._clean_str(job.get("job_description")) or "",
        posted_at=_posted_at(job),
    )


def fetch(
    token: str,
    *,
    key: Optional[str],
    date_posted: str = "month",
    opener=None,
    timeout: float = 30,
) -> BoardFetchResult:
    """One page of postings for one search. Never raises for a network failure."""
    if not key:
        return job_boards._fail(
            ERROR_NEEDS_KEY, "No JSearch API key: add yours in Settings to run JSearch searches."
        )
    url = search_url(token, date_posted)
    if opener is None:
        opener = job_boards._default_opener()
    body, failure = job_boards._get_bytes(
        url,
        opener,
        timeout,
        accept="application/json",
        status_failure=_status_failure,
        # The key is in a header; quiet keeps exception text out of errors.
        quiet=True,
        headers={"x-api-key": key},
    )
    payload, failure = job_boards._decode_json(body, failure)
    if failure is not None:
        return failure
    jobs = _jobs(payload)
    if jobs is None:
        return job_boards._fail(ERROR_BAD_PAYLOAD, "unexpected JSearch response shape")
    postings = job_boards._collect(jobs, to_posting)
    company = company_of(token)
    if company:
        # The search also finds other employers' jobs that mention the name.
        postings = [p for p in postings if _from_company(p, company)]
    return job_boards._ok(postings)
