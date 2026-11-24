"""Fetch public job boards from Greenhouse, Lever and Ashby.

``fetch_postings(provider, board_token, *, opener=None, timeout=20)`` makes the
list request(s) for one company board and returns a ``BoardFetchResult`` whose
postings use the normalized shape of ``docs/contracts/job_discovery.md``. The
module is pure: no database access, no filtering, no scheduling. It uses only
the standard library.

Vendor facts
============

Each section below records the public documentation page consulted, the list
endpoint, and the response field behind each normalized field. ``GAP`` marks
something the documentation does not state; the fetcher then returns a safe
value (``None``, ``""`` or a derived id) rather than guessing.

Greenhouse
----------
* Documentation: https://developers.greenhouse.io/job-board.html (served at
  https://docs.greenhouse.io/job-board.html), "List Jobs".
* List endpoint: ``GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true``.
* One list response carries descriptions: yes, with ``content=true`` (the
  ``content`` field; departments and offices come with it).
* ``external_job_id``: ``id``, prefixed as ``<board_token>:<id>``.
* ``title``: ``title``.
* ``company_name``: GAP, the list response has no company name. ``None``.
* ``location``: ``location.name``.
* ``remote``: GAP, no remote field is documented. Always ``None``.
* ``url``: ``absolute_url``.
* ``description_text``: ``content``, which is entity-escaped HTML. It is
  unescaped once, then converted to text. ``""`` when absent.
* ``posted_at``: ``updated_at``. The list response has no first-published
  date (GAP); the contract allows "published or updated".
* Ids unique across boards: not documented (GAP), so the prefix is applied.
* Error codes: not documented; the documentation only says requests may be
  rate limited.

Lever
-----
* Documentation: https://github.com/lever/postings-api (README), "Get a list
  of job postings".
* List endpoint: ``GET https://api.lever.co/v0/postings/{board_token}?mode=json``.
  No ``limit`` or ``skip`` is sent. The documentation states no default page
  size (GAP), so a board larger than a default page, if one exists, would be
  read only in part.
* One list response carries descriptions: yes (``description``, ``lists``,
  ``additional`` as HTML and ``descriptionPlain`` as text).
* ``external_job_id``: ``id`` ("Unique job posting ID"), prefixed as
  ``<board_token>:<id>``.
* ``title``: ``text``.
* ``company_name``: GAP, not in the posting. ``None``.
* ``location``: ``categories.location``.
* ``remote``: ``workplaceType``. ``remote`` is ``True``; ``on-site`` and
  ``hybrid`` are ``False``; ``unspecified`` or missing is ``None``.
* ``url``: ``hostedUrl``.
* ``description_text``: ``description``, then each ``lists`` entry (``text``
  as a heading, ``content`` as list items), then ``additional``. When these
  give no text, ``descriptionPlain``; otherwise ``""``.
* ``posted_at``: GAP, no timestamp field is documented. Always ``None``.
* Ids unique across boards: not documented beyond "unique job posting ID"
  (GAP), so the prefix is applied.
* Error codes: not documented. The EU host (``api.eu.lever.co``) mentioned in
  the documentation is not used.

Ashby
-----
* Documentation: https://developers.ashbyhq.com/docs/public-job-posting-api.
* List endpoint: ``GET https://api.ashbyhq.com/posting-api/job-board/{board_token}``.
  ``includeCompensation`` is not sent.
* One list response carries descriptions: yes (``descriptionHtml`` and
  ``descriptionPlain``).
* ``external_job_id``: GAP, no per-job id field is documented. The id is
  derived from ``jobUrl`` as ``<board_token>:<last path segment of jobUrl>``.
  A job whose ``jobUrl`` has no path segment is dropped.
* ``title``: ``title``.
* ``company_name``: GAP, not in the posting. ``None``.
* ``location``: ``location`` (a string).
* ``remote``: ``workplaceType``: ``Remote`` is ``True``; ``OnSite`` and
  ``Hybrid`` are ``False``. Without ``workplaceType``, ``isRemote`` false is
  ``False`` and ``isRemote`` true is ``None``, because the documentation says
  ``isRemote`` is true for both Remote and Hybrid.
* ``url``: ``jobUrl``.
* ``description_text``: ``descriptionHtml``; when that gives no text,
  ``descriptionPlain``; otherwise ``""``.
* ``posted_at``: ``publishedAt`` (ISO datetime of the last publish).
* Jobs with ``isListed`` false are skipped: the documentation says they are
  reachable by direct link only.
* Ids unique across boards: not documented (GAP), so the prefix is applied.
* Error codes: not documented.

Not handled: other host variants of the vendors' boards (for example a
regional Lever host or a newer Greenhouse board host). Only the endpoints
above are used.

Transport rules
===============

* One ``GET`` per board, never a per-posting request. ``User-Agent`` is
  ``jobapply-local/1``; no cookies, no ``Authorization`` header, nothing
  personal. The board token is percent-encoded as a single path segment on a
  fixed https host, so a hostile token cannot change the host or the path.
* Redirects are not followed, so a request cannot leave the vendor host. A
  redirect response is ``unavailable``.
* At most ``MAX_RESPONSE_BYTES`` (16 MiB) of a body are read. A longer body
  is ``bad_payload``.
* Failures never raise. Status mapping: 404 and 410 are ``not_found``; 429 is
  ``rate_limited``; 5xx, every other 4xx and any 3xx are ``unavailable`` (the
  status code is in ``error``); connection errors, timeouts and read errors
  are ``unavailable``; undecodable or invalid JSON, a wrong top-level shape
  and an oversized body are ``bad_payload``.
* An unknown provider or a blank board token is a caller error and raises
  ``ValueError`` before any request.

Normalization rules
===================

A posting without an id, a title or a usable http(s) URL is left out, as is
one whose URL is longer than 2048 characters or whose ``external_job_id`` is
longer than 256. Items of a jobs list that are not objects are left out.
``posted_at`` is timezone-aware UTC or ``None``; a naive value is read as UTC.
"""

from __future__ import annotations

import html
import http.client
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Callable, Optional
from urllib.parse import quote, urlsplit

from .url_canonicalizer import canonicalize_job_url

PROVIDERS = ("greenhouse", "lever", "ashby")

ERROR_NOT_FOUND = "not_found"
ERROR_RATE_LIMITED = "rate_limited"
ERROR_UNAVAILABLE = "unavailable"
ERROR_BAD_PAYLOAD = "bad_payload"

USER_AGENT = "jobapply-local/1"
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_URL_LENGTH = 2048
MAX_EXTERNAL_ID_LENGTH = 256

_READ_CHUNK = 64 * 1024


@dataclass(frozen=True)
class NormalizedPosting:
    provider: str
    external_job_id: str
    title: str
    company_name: Optional[str]
    location: Optional[str]
    remote: Optional[bool]
    url: str
    canonical_url: str
    description_text: str
    posted_at: Optional[datetime]


@dataclass
class BoardFetchResult:
    ok: bool
    postings: list[NormalizedPosting] = field(default_factory=list)
    error: Optional[str] = None
    error_kind: Optional[str] = None


def _ok(postings: list[NormalizedPosting]) -> BoardFetchResult:
    return BoardFetchResult(ok=True, postings=postings, error=None, error_kind=None)


def _fail(kind: str, message: str) -> BoardFetchResult:
    return BoardFetchResult(ok=False, postings=[], error=message, error_kind=kind)


# ---------------------------------------------------------------------------
# HTML to text
# ---------------------------------------------------------------------------

_SKIP_TAGS = frozenset({"script", "style", "noscript", "template"})
_BLOCK_TAGS = frozenset(
    {
        "p", "div", "section", "article", "header", "footer", "aside", "nav",
        "main", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre",
        "table", "tr", "hr", "figure", "form", "fieldset", "dl", "dt", "dd",
    }
)
_LIST_TAGS = frozenset({"ul", "ol"})
_INDENT = "\x01"
_WS = re.compile(r"\s+")


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip = 0
        self._list_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif self._skip:
            return
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n\n")
        elif tag == "br":
            self._parts.append("\n")
        elif tag in _LIST_TAGS:
            if self._list_depth == 0:
                self._parts.append("\n\n")
            self._list_depth += 1
        elif tag == "li":
            depth = max(self._list_depth - 1, 0)
            self._parts.append("\n" + _INDENT * (2 * depth) + "- ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            if self._skip:
                self._skip -= 1
        elif self._skip:
            return
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n\n")
        elif tag in _LIST_TAGS:
            self._list_depth = max(self._list_depth - 1, 0)
            self._parts.append("\n\n" if self._list_depth == 0 else "\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        self._parts.append(data.replace(_INDENT, "").replace("\n", " "))

    def text(self) -> str:
        lines = []
        for raw in "".join(self._parts).split("\n"):
            indent = len(raw) - len(raw.lstrip(_INDENT))
            body = _WS.sub(" ", raw[indent:]).strip()
            lines.append(_INDENT * indent + body if body else "")
        text = "\n".join(lines).replace(_INDENT, " ")
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


def html_to_text(markup: str) -> str:
    """Convert HTML to readable text, keeping paragraph and bullet breaks."""
    if not isinstance(markup, str) or not markup:
        return ""
    parser = _TextExtractor()
    parser.feed(markup)
    parser.close()
    return parser.text()


def _greenhouse_html(content: str) -> str:
    """Greenhouse ``content`` is entity-escaped HTML: unescape once, then parse."""
    return html_to_text(html.unescape(content))


# ---------------------------------------------------------------------------
# Value helpers
# ---------------------------------------------------------------------------


def _clean_str(value: Any) -> Optional[str]:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return None


def _usable_url(value: Any) -> Optional[str]:
    url = _clean_str(value)
    if url is None or len(url) > MAX_URL_LENGTH:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host:
        return None
    return url


def _parse_dt(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _vendor_id(value: Any) -> Optional[str]:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    return _clean_str(value)


def _build(
    provider: str,
    board_token: str,
    raw_id: Optional[str],
    title: Any,
    url: Any,
    *,
    company_name: Optional[str] = None,
    location: Optional[str] = None,
    remote: Optional[bool] = None,
    description_text: str = "",
    posted_at: Optional[datetime] = None,
) -> Optional[NormalizedPosting]:
    clean_title = _clean_str(title)
    clean_url = _usable_url(url)
    if raw_id is None or clean_title is None or clean_url is None:
        return None
    external_job_id = f"{board_token}:{raw_id}"
    if len(external_job_id) > MAX_EXTERNAL_ID_LENGTH:
        return None
    return NormalizedPosting(
        provider=provider,
        external_job_id=external_job_id,
        title=clean_title,
        company_name=company_name,
        location=location,
        remote=remote,
        url=clean_url,
        canonical_url=canonicalize_job_url(clean_url).canonical_url,
        description_text=description_text,
        posted_at=posted_at,
    )


# ---------------------------------------------------------------------------
# Transport
# ---------------------------------------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Surface a 3xx as an ``HTTPError`` instead of following it."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _default_opener() -> urllib.request.OpenerDirector:
    # build_opener adds no cookie processor.
    return urllib.request.build_opener(_NoRedirect)


def _quote_token(board_token: str) -> str:
    encoded = quote(board_token, safe="")
    # "." and ".." survive quote() and would act as dot segments.
    if encoded in (".", ".."):
        encoded = encoded.replace(".", "%2E")
    return encoded


def _status_failure(code: int) -> BoardFetchResult:
    if code in (404, 410):
        return _fail(ERROR_NOT_FOUND, f"board not found (HTTP {code})")
    if code == 429:
        return _fail(ERROR_RATE_LIMITED, "rate limited by the vendor (HTTP 429)")
    return _fail(ERROR_UNAVAILABLE, f"vendor returned HTTP {code}")


def _get_json(url: str, opener, timeout: float) -> tuple[Any, Optional[BoardFetchResult]]:
    """Return ``(payload, None)`` on success or ``(None, failure_result)``."""
    request = urllib.request.Request(
        url,
        method="GET",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    response = None
    try:
        response = opener.open(request, timeout=timeout)
        status = getattr(response, "status", None)
        if isinstance(status, int) and not 200 <= status < 300:
            return None, _status_failure(status)
        chunks: list[bytes] = []
        total = 0
        while total <= MAX_RESPONSE_BYTES:
            chunk = response.read(min(_READ_CHUNK, MAX_RESPONSE_BYTES + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > MAX_RESPONSE_BYTES:
            return None, _fail(
                ERROR_BAD_PAYLOAD, f"response exceeds {MAX_RESPONSE_BYTES} bytes"
            )
        body = b"".join(chunks)
    except urllib.error.HTTPError as exc:
        return None, _status_failure(exc.code)
    except urllib.error.URLError as exc:
        return None, _fail(ERROR_UNAVAILABLE, f"connection failed: {exc.reason}")
    except (OSError, http.client.HTTPException) as exc:
        return None, _fail(
            ERROR_UNAVAILABLE, f"connection failed: {type(exc).__name__}: {exc}"
        )
    finally:
        close = getattr(response, "close", None)
        if close is not None:
            close()
    try:
        return json.loads(body.decode("utf-8")), None
    except (UnicodeDecodeError, ValueError):
        return None, _fail(ERROR_BAD_PAYLOAD, "response is not valid JSON")


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------


def _greenhouse_url(token: str) -> str:
    return f"https://boards-api.greenhouse.io/v1/boards/{_quote_token(token)}/jobs?content=true"


def _greenhouse_parse(payload: Any, token: str) -> Optional[list[NormalizedPosting]]:
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        return None
    postings = []
    for job in jobs:
        if not isinstance(job, dict):
            continue
        location = job.get("location")
        content = job.get("content")
        posting = _build(
            "greenhouse",
            token,
            _vendor_id(job.get("id")),
            job.get("title"),
            job.get("absolute_url"),
            location=_clean_str(location.get("name")) if isinstance(location, dict) else None,
            description_text=_greenhouse_html(content) if isinstance(content, str) else "",
            posted_at=_parse_dt(job.get("updated_at")),
        )
        if posting is not None:
            postings.append(posting)
    return postings


def _lever_url(token: str) -> str:
    return f"https://api.lever.co/v0/postings/{_quote_token(token)}?mode=json"


_LEVER_REMOTE = {"remote": True, "on-site": False, "hybrid": False}


def _lever_description(job: dict) -> str:
    parts = []
    description = job.get("description")
    if isinstance(description, str):
        parts.append(description)
    lists = job.get("lists")
    if isinstance(lists, list):
        for entry in lists:
            if not isinstance(entry, dict):
                continue
            heading = entry.get("text")
            content = entry.get("content")
            if isinstance(heading, str) and heading.strip():
                parts.append(f"<h3>{html.escape(heading)}</h3>")
            if isinstance(content, str):
                parts.append(f"<ul>{content}</ul>")
    additional = job.get("additional")
    if isinstance(additional, str):
        parts.append(additional)
    text = html_to_text("".join(parts))
    if text:
        return text
    plain = job.get("descriptionPlain")
    return plain.strip() if isinstance(plain, str) else ""


def _lever_parse(payload: Any, token: str) -> Optional[list[NormalizedPosting]]:
    if not isinstance(payload, list):
        return None
    postings = []
    for job in payload:
        if not isinstance(job, dict):
            continue
        categories = job.get("categories")
        workplace = job.get("workplaceType")
        posting = _build(
            "lever",
            token,
            _vendor_id(job.get("id")),
            job.get("text"),
            job.get("hostedUrl"),
            location=_clean_str(categories.get("location")) if isinstance(categories, dict) else None,
            remote=_LEVER_REMOTE.get(workplace) if isinstance(workplace, str) else None,
            description_text=_lever_description(job),
        )
        if posting is not None:
            postings.append(posting)
    return postings


def _ashby_url(token: str) -> str:
    return f"https://api.ashbyhq.com/posting-api/job-board/{_quote_token(token)}"


_ASHBY_REMOTE = {"Remote": True, "OnSite": False, "Hybrid": False}


def _ashby_id(job_url: Any) -> Optional[str]:
    url = _usable_url(job_url)
    if url is None:
        return None
    segments = [s for s in urlsplit(url).path.split("/") if s]
    return segments[-1] if segments else None


def _ashby_remote(job: dict) -> Optional[bool]:
    workplace = job.get("workplaceType")
    if isinstance(workplace, str) and workplace in _ASHBY_REMOTE:
        return _ASHBY_REMOTE[workplace]
    if workplace is None and job.get("isRemote") is False:
        return False
    return None


def _ashby_parse(payload: Any, token: str) -> Optional[list[NormalizedPosting]]:
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        return None
    postings = []
    for job in jobs:
        if not isinstance(job, dict) or job.get("isListed") is False:
            continue
        description = job.get("descriptionHtml")
        text = html_to_text(description) if isinstance(description, str) else ""
        if not text:
            plain = job.get("descriptionPlain")
            text = plain.strip() if isinstance(plain, str) else ""
        posting = _build(
            "ashby",
            token,
            _ashby_id(job.get("jobUrl")),
            job.get("title"),
            job.get("jobUrl"),
            location=_clean_str(job.get("location")),
            remote=_ashby_remote(job),
            description_text=text,
            posted_at=_parse_dt(job.get("publishedAt")),
        )
        if posting is not None:
            postings.append(posting)
    return postings


_FETCHERS: dict[str, tuple[Callable[[str], str], Callable[[Any, str], Optional[list[NormalizedPosting]]]]] = {
    "greenhouse": (_greenhouse_url, _greenhouse_parse),
    "lever": (_lever_url, _lever_parse),
    "ashby": (_ashby_url, _ashby_parse),
}


def fetch_postings(
    provider: str,
    board_token: str,
    *,
    opener=None,
    timeout: float = 20,
) -> BoardFetchResult:
    """Fetch and normalize one company board. See the module docstring."""
    fetcher = _FETCHERS.get(provider) if isinstance(provider, str) else None
    if fetcher is None:
        raise ValueError(f"unsupported provider {provider!r}; expected one of {PROVIDERS}")
    token = board_token.strip() if isinstance(board_token, str) else ""
    if not token:
        raise ValueError("board_token must be a non-empty string")
    build_url, parse = fetcher
    if opener is None:
        opener = _default_opener()
    payload, failure = _get_json(build_url(token), opener, timeout)
    if failure is not None:
        return failure
    postings = parse(payload, token)
    if postings is None:
        return _fail(ERROR_BAD_PAYLOAD, f"unexpected {provider} response shape")
    return _ok(postings)
