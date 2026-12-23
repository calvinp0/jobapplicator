"""Fetch public job boards from Greenhouse, Lever, Ashby, Comeet and Workday.

``fetch_postings(provider, board_token, *, api_token=None, opener=None,
timeout=20)`` makes the list request(s) for one company board and returns a
``BoardFetchResult`` whose postings use the normalized shape of
``docs/contracts/job_discovery.md``. The module is pure: no database access, no
filtering, no scheduling. It uses only the standard library.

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
  derived from the whole ``jobUrl`` path as
  ``<board_token>:<path segments joined with "/">``, because no single
  segment is documented as unique per job. A job whose ``jobUrl`` has no path
  segment is dropped.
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

Comeet
------
* Documentation: Comeet's Careers API (company positions list).
* List endpoint: ``GET https://www.comeet.co/careers-api/2.0/company/{company_uid}/positions?token={token}&details=true``.
  The ``company_uid`` (for example ``E6.001``) is the source's ``board_token``;
  the ``token`` is a hex string issued to the company and passed as
  ``api_token``. Both are public: Comeet's own embed script puts them in the
  company's careers page.
* One list response carries descriptions: yes, with ``details=true``. The
  response is a JSON list of positions.
* ``external_job_id``: the position ``uid`` (for example ``CC.372``), prefixed
  as ``<company_uid>:<uid>``.
* ``title``: ``name``.
* ``company_name``: ``company_name``.
* ``location``: ``location.name``.
* ``remote``: ``True`` when ``location.is_remote`` is true or ``workplace_type``
  is ``Remote`` (any case). Otherwise ``False`` when ``location.is_remote`` is
  false or ``workplace_type`` is ``Hybrid`` or ``On-site``; ``None`` when
  neither says anything. ``Hybrid`` is never ``True``.
* ``url``: ``url_active_page``, else ``url_comeet_hosted_page`` (http or https
  only).
* ``description_text``: each ``details`` section that is an object with a
  non-empty ``value`` (HTML), as its ``name`` (when it has one) followed by the
  ``value`` converted to text. Any other entry is skipped.
* ``posted_at``: ``time_updated``.
* Fields never read, so never stored or shown: the application e-mail alias,
  street address fields, arrival instructions and referral reward fields.
* Error codes: HTTP 400 (a wrong uid or token) is ``invalid_source``; 404 and
  410 are ``not_found``; every other status, throttling included, is
  ``unavailable``. The 400 body is never read.
* Token handling: the token is in the request URL, so no failure text carries
  an exception message, a URL or the token. ``fetch_postings`` validates the uid
  (``^[A-Z0-9]{1,4}\\.[A-Z0-9]{1,4}$``, upper-cased) and the token (16 to 64
  hex characters, upper-cased) before any request and raises ``ValueError``
  without echoing either.
* Add-time lookup: ``lookup_comeet_company(slug, company_uid)`` makes one ``GET``
  to ``https://www.comeet.com/jobs/{slug}/{company_uid}``, rebuilt from its
  arguments, and reads the uid, token and company name from the page text with
  tolerant patterns. The page is third-party text: it is neither stored nor
  shown. The uid on the page must equal the requested one, and the token must
  sit next to it.

Workday
-------
* Documentation: none is published. The endpoints are the ones a Workday
  careers page calls itself; the request shape was checked against two
  open-source readers of them (eosphor/ats-jobs-mcp and amikai/openings-mcp).
* ``board_token``: ``<tenant>.<wdN>.myworkdayjobs.com/<site>``, for example
  ``acme.wd5.myworkdayjobs.com/External``.
* List endpoint: ``POST https://{host}/wday/cxs/{tenant}/{site}/jobs`` with
  ``{"appliedFacets": {...}, "limit": 20, "offset": n, "searchText": "..."}``.
  20 is the largest page Workday serves.
* A large employer lists thousands of postings, so the list is narrowed on
  the site: ``locations`` are matched (substring, any case) against the
  labels of the site's location filters and the filter with the most matches
  is applied; each of ``keywords`` is then one site search. With locations
  given and none matching a filter, nothing is listed. At most
  ``WORKDAY_MAX_LIST_REQUESTS`` list requests are made per fetch.
* One list response carries descriptions: no. ``description_text`` is ``""``
  and ``BoardFetchResult.describe`` reads one posting's description
  (``GET .../wday/cxs/{tenant}/{site}{externalPath}``). The caller calls it
  only for a posting it is about to file. This is the one per-posting request
  in the module.
* ``external_job_id``: the requisition id, the first of ``bulletFields`` (for
  example ``JR2029070``), without a prefix: it is what the posting's own URL
  ends with and what the application form is matched by.
* ``title``: ``title``. ``location``: ``locationsText``; when the matched
  location is not in that text ("2 Locations"), the matched filter labels are
  added in brackets. ``remote``: GAP, ``None``.
* ``url``: ``https://{host}/{site}{externalPath}``.
* ``posted_at``: from the ``postedOn`` label ("Posted Today", "Posted 3 Days
  Ago"); ``None`` for "Posted 30+ Days Ago" or any other text.
* Pacing: requests go one at a time with ``WORKDAY_PAUSE_SECONDS`` between
  them. Workday answers a burst with a security check (HTTP 429), which is
  ``rate_limited``; no request follows one.

Not handled: other host variants of the vendors' boards (for example a
regional Lever host or a newer Greenhouse board host). Only the endpoints
above are used.

Transport rules
===============

* One ``GET`` per board, never a per-posting request (Workday differs, see
  its section). ``User-Agent`` is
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
  and an oversized body are ``bad_payload``. JSON nested too deeply to parse
  is ``bad_payload`` too. Comeet has its own mapping, given in its section.
* An unknown provider, a blank board token, an invalid Comeet uid or token, or
  an ``api_token`` for another provider is a caller error and raises
  ``ValueError`` before any request.

Normalization rules
===================

A posting without an id, a title or a usable http(s) URL is left out, as is
one whose URL is longer than 2048 characters or whose ``external_job_id`` is
longer than 256. Items of a jobs list that are not objects are left out.
``posted_at`` is timezone-aware UTC or ``None``; a naive value is read as UTC.
"""

from __future__ import annotations

import dataclasses
import html
import http.client
import json
import logging
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any, Callable, Optional
from urllib.parse import quote, urlsplit, urlencode

from .url_canonicalizer import canonicalize_job_url

logger = logging.getLogger(__name__)

ERROR_NOT_FOUND = "not_found"
ERROR_RATE_LIMITED = "rate_limited"
ERROR_UNAVAILABLE = "unavailable"
ERROR_BAD_PAYLOAD = "bad_payload"
# The vendor rejected the company identifier or credential it was given.
ERROR_INVALID_SOURCE = "invalid_source"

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
    # Set when the list carries no descriptions (Workday): reads one posting's
    # description, ``""`` when it cannot. Costs one request per call.
    describe: Optional[Callable[[NormalizedPosting], str]] = None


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
_CELL_TAGS = frozenset({"td", "th"})
_INDENT = "\x01"
# Deeper nesting is indented as at this depth, which bounds the output size.
_MAX_INDENT_DEPTH = 6
_WS = re.compile(r"\s+")


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip = 0
        self._list_depth = 0
        # True from a bullet marker until the first text after it.
        self._bullet_pending = False

    def _block_break(self) -> None:
        if self._bullet_pending:
            return
        if self._list_depth > 0:
            # Inside a list a block ends the line, and consecutive blocks share one break.
            if not (self._parts and self._parts[-1] == "\n"):
                self._parts.append("\n")
        else:
            self._parts.append("\n\n")

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif self._skip:
            return
        elif tag in _BLOCK_TAGS:
            self._block_break()
        elif tag in _CELL_TAGS:
            self._parts.append(" ")
        elif tag == "br":
            self._parts.append("\n")
        elif tag in _LIST_TAGS:
            if self._list_depth == 0:
                self._parts.append("\n\n")
            self._list_depth += 1
        elif tag == "li":
            # Drop the line break a block inside the previous item left behind.
            while self._parts and self._parts[-1] == "\n":
                self._parts.pop()
            depth = min(max(self._list_depth - 1, 0), _MAX_INDENT_DEPTH)
            self._parts.append("\n" + _INDENT * (2 * depth) + "- ")
            self._bullet_pending = True

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            if self._skip:
                self._skip -= 1
        elif self._skip:
            return
        elif tag in _BLOCK_TAGS:
            self._block_break()
        elif tag in _LIST_TAGS:
            self._list_depth = max(self._list_depth - 1, 0)
            self._parts.append("\n\n" if self._list_depth == 0 else "\n")

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if data.strip():
            self._bullet_pending = False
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


def _html_or_plain(markup: Any, plain: Any) -> str:
    """Text of ``markup``; the stripped ``plain`` text when that is empty."""
    text = html_to_text(markup) if isinstance(markup, str) else ""
    return text or _clean_str(plain) or ""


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


def _get_bytes(
    url: str,
    opener,
    timeout: float,
    *,
    accept: str,
    status_failure: Callable[[int], BoardFetchResult] = _status_failure,
    quiet: bool = False,
    json_body: Any = None,
    headers: Optional[dict[str, str]] = None,
) -> tuple[Optional[bytes], Optional[BoardFetchResult]]:
    """Return ``(body, None)`` on success or ``(None, failure_result)``.

    With ``json_body`` the request is a ``POST`` of that value as JSON.
    ``headers`` are added to the request (JSearch's key).

    ``quiet`` is for a URL that carries a credential: no failure text then
    contains an exception message, only its type, and an unexpected exception
    becomes ``unavailable`` instead of propagating.
    """
    try:
        sent = {"User-Agent": USER_AGENT, "Accept": accept, **(headers or {})}
        data = None
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            sent["Content-Type"] = "application/json"
        request = urllib.request.Request(
            url,
            data=data,
            method="GET" if data is None else "POST",
            headers=sent,
        )
        with opener.open(request, timeout=timeout) as response:
            status = getattr(response, "status", None)
            if isinstance(status, int) and not 200 <= status < 300:
                return None, status_failure(status)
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
            return b"".join(chunks), None
    except urllib.error.HTTPError as exc:
        return None, status_failure(exc.code)
    except urllib.error.URLError as exc:
        detail = type(exc).__name__ if quiet else exc.reason
        return None, _fail(ERROR_UNAVAILABLE, f"connection failed: {detail}")
    except (OSError, http.client.HTTPException) as exc:
        detail = type(exc).__name__ if quiet else f"{type(exc).__name__}: {exc}"
        return None, _fail(ERROR_UNAVAILABLE, f"connection failed: {detail}")
    except Exception as exc:
        if not quiet:
            raise
        return None, _fail(ERROR_UNAVAILABLE, f"request failed: {type(exc).__name__}")


def _get_json(url: str, opener, timeout: float) -> tuple[Any, Optional[BoardFetchResult]]:
    """Return ``(payload, None)`` on success or ``(None, failure_result)``."""
    return _decode_json(*_get_bytes(url, opener, timeout, accept="application/json"))


def _decode_json(
    body: Optional[bytes], failure: Optional[BoardFetchResult]
) -> tuple[Any, Optional[BoardFetchResult]]:
    if failure is not None or body is None:
        return None, failure
    try:
        return json.loads(body), None
    except (ValueError, RecursionError):
        # Invalid or undecodable JSON, or nesting too deep for the parser.
        return None, _fail(ERROR_BAD_PAYLOAD, "response is not valid JSON")


def _collect(jobs: list, to_posting: Callable[[dict], Optional[NormalizedPosting]]) -> list[NormalizedPosting]:
    """Map the object items of ``jobs`` and keep the postings that are usable."""
    postings = []
    for job in jobs:
        posting = to_posting(job) if isinstance(job, dict) else None
        if posting is not None:
            postings.append(posting)
    return postings


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------


def _greenhouse_url(token: str) -> str:
    return f"https://boards-api.greenhouse.io/v1/boards/{_quote_token(token)}/jobs?content=true"


def _jobs_key_list(payload: Any) -> Optional[list]:
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    return jobs if isinstance(jobs, list) else None


def _greenhouse_posting(job: dict, token: str) -> Optional[NormalizedPosting]:
    location = job.get("location")
    content = job.get("content")
    return _build(
        "greenhouse",
        token,
        _vendor_id(job.get("id")),
        job.get("title"),
        job.get("absolute_url"),
        location=_clean_str(location.get("name")) if isinstance(location, dict) else None,
        description_text=_greenhouse_html(content) if isinstance(content, str) else "",
        posted_at=_parse_dt(job.get("updated_at")),
    )


# Lever keeps some employers on a European server (Mobileye). Their boards are
# at jobs.eu.lever.co, and their ``board_token`` is the board's name with this
# suffix. The posting ids do not carry it: they match the ones read from a page.
LEVER_EU_SUFFIX = "@eu"


def lever_api_host(eu: bool) -> str:
    return "api.eu.lever.co" if eu else "api.lever.co"


def _lever_url(token: str) -> str:
    eu = token.endswith(LEVER_EU_SUFFIX)
    board = token.removesuffix(LEVER_EU_SUFFIX)
    return f"https://{lever_api_host(eu)}/v0/postings/{_quote_token(board)}?mode=json"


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
    return _html_or_plain("".join(parts), job.get("descriptionPlain"))


def _lever_jobs(payload: Any) -> Optional[list]:
    return payload if isinstance(payload, list) else None


def _lever_posting(job: dict, token: str) -> Optional[NormalizedPosting]:
    categories = job.get("categories")
    workplace = job.get("workplaceType")
    return _build(
        "lever",
        token.removesuffix(LEVER_EU_SUFFIX),
        _vendor_id(job.get("id")),
        job.get("text"),
        job.get("hostedUrl"),
        location=_clean_str(categories.get("location")) if isinstance(categories, dict) else None,
        remote=_LEVER_REMOTE.get(workplace) if isinstance(workplace, str) else None,
        description_text=_lever_description(job),
    )


def _ashby_url(token: str) -> str:
    return f"https://api.ashbyhq.com/posting-api/job-board/{_quote_token(token)}"


_ASHBY_REMOTE = {"Remote": True, "OnSite": False, "Hybrid": False}


def _ashby_id(job_url: Any) -> Optional[str]:
    url = _usable_url(job_url)
    if url is None:
        return None
    segments = [s for s in urlsplit(url).path.split("/") if s]
    return "/".join(segments) or None


def _ashby_remote(job: dict) -> Optional[bool]:
    workplace = job.get("workplaceType")
    if isinstance(workplace, str) and workplace in _ASHBY_REMOTE:
        return _ASHBY_REMOTE[workplace]
    if workplace is None and job.get("isRemote") is False:
        return False
    return None


def _ashby_posting(job: dict, token: str) -> Optional[NormalizedPosting]:
    if job.get("isListed") is False:
        return None
    return _build(
        "ashby",
        token,
        _ashby_id(job.get("jobUrl")),
        job.get("title"),
        job.get("jobUrl"),
        location=_clean_str(job.get("location")),
        remote=_ashby_remote(job),
        description_text=_html_or_plain(job.get("descriptionHtml"), job.get("descriptionPlain")),
        posted_at=_parse_dt(job.get("publishedAt")),
    )


# ---------------------------------------------------------------------------
# Comeet
# ---------------------------------------------------------------------------

_COMEET_UID = re.compile(r"^[A-Z0-9]{1,4}\.[A-Z0-9]{1,4}$")
_COMEET_TOKEN = re.compile(r"^[0-9A-Fa-f]{16,64}$")
COMEET_PAGE_HOST = "www.comeet.com"
MAX_COMEET_NAME_LENGTH = 512
# How far from the uid on the hosted page its token and name may sit.
_COMEET_PAGE_WINDOW = 1000


def normalize_comeet_uid(value: Any) -> str:
    """Upper-case company uid such as ``E6.001``; ``ValueError`` otherwise."""
    uid = value.strip().upper() if isinstance(value, str) else ""
    if not _COMEET_UID.match(uid):
        raise ValueError("Comeet company uid must look like E6.001")
    return uid


def normalize_comeet_token(value: Any) -> str:
    """Upper-case Comeet token; ``ValueError`` (never echoing it) otherwise."""
    token = value.strip() if isinstance(value, str) else ""
    if not _COMEET_TOKEN.match(token):
        raise ValueError("Comeet token must be 16 to 64 hexadecimal characters")
    return token.upper()


def mask_token(token: str) -> str:
    """The form of a token that may be shown: its last four characters."""
    return "…" + token[-4:]


_REMOVED = "[removed]"
_COMEET_URL_TEXT = re.compile(r"https?://[^\s'\"<>]*comeet\.co[^\s'\"<>]*", re.IGNORECASE)
_TOKEN_QUERY_TEXT = re.compile(r"token=[^\s&'\"<>]*", re.IGNORECASE)


def redact_comeet_text(text: str, token: Optional[str] = None) -> str:
    """Remove Comeet request URLs, ``token=`` queries and ``token`` from ``text``."""
    text = _COMEET_URL_TEXT.sub(_REMOVED, text)
    text = _TOKEN_QUERY_TEXT.sub(_REMOVED, text)
    if token:
        text = re.sub(re.escape(token), _REMOVED, text, flags=re.IGNORECASE)
    return text


def _comeet_url(uid: str, token: str) -> str:
    return (
        f"https://www.comeet.co/careers-api/2.0/company/{_quote_token(uid)}"
        f"/positions?token={token}&details=true"
    )


def _comeet_status_failure(code: int) -> BoardFetchResult:
    if code == 400:
        return _fail(ERROR_INVALID_SOURCE, "Comeet rejected the company uid or token (HTTP 400)")
    if code in (404, 410):
        return _fail(ERROR_NOT_FOUND, f"board not found (HTTP {code})")
    if code == 429:
        return _fail(ERROR_UNAVAILABLE, "rate limited by the vendor (HTTP 429)")
    return _fail(ERROR_UNAVAILABLE, f"vendor returned HTTP {code}")


_COMEET_NOT_REMOTE = frozenset({"hybrid", "on-site", "onsite", "on site"})


def _comeet_remote(job: dict) -> Optional[bool]:
    location = job.get("location")
    is_remote = location.get("is_remote") if isinstance(location, dict) else None
    workplace = job.get("workplace_type")
    workplace = workplace.strip().lower() if isinstance(workplace, str) else None
    if is_remote is True or workplace == "remote":
        return True
    if is_remote is False or workplace in _COMEET_NOT_REMOTE:
        return False
    return None


def _comeet_description(job: dict) -> str:
    details = job.get("details")
    if not isinstance(details, list):
        return ""
    sections = []
    for section in details:
        if not isinstance(section, dict):
            continue
        body = html_to_text(section.get("value"))
        if not body:
            continue
        name = _clean_str(section.get("name"))
        sections.append(f"{_WS.sub(' ', name)}\n\n{body}" if name else body)
    return "\n\n".join(sections)


def _comeet_posting(job: dict, uid: str) -> Optional[NormalizedPosting]:
    location = job.get("location")
    return _build(
        "comeet",
        uid,
        _vendor_id(job.get("uid")),
        job.get("name"),
        _usable_url(job.get("url_active_page")) or job.get("url_comeet_hosted_page"),
        company_name=_clean_str(job.get("company_name")),
        location=_clean_str(location.get("name")) if isinstance(location, dict) else None,
        remote=_comeet_remote(job),
        description_text=_comeet_description(job),
        posted_at=_parse_dt(job.get("time_updated")),
    )


def _fetch_comeet(uid: str, token: str, opener, timeout: float) -> BoardFetchResult:
    body, failure = _get_bytes(
        _comeet_url(uid, token),
        opener,
        timeout,
        accept="application/json",
        status_failure=_comeet_status_failure,
        quiet=True,
    )
    payload, failure = _decode_json(body, failure)
    if failure is not None:
        return _fail(
            failure.error_kind or ERROR_UNAVAILABLE,
            redact_comeet_text(failure.error or "", token),
        )
    if not isinstance(payload, list):
        return _fail(ERROR_BAD_PAYLOAD, "unexpected comeet response shape")
    return _ok(_collect(payload, lambda job: _comeet_posting(job, uid)))


@dataclass(frozen=True)
class ComeetLookup:
    """What the hosted page of a Comeet company yielded."""

    ok: bool
    token: Optional[str] = None
    company_name: Optional[str] = None
    error: Optional[str] = None


_PAGE_UID = re.compile(
    r"""["']?company[_-]uid["']?\s*[:=]\s*["']([^"'\s]{1,16})["']""", re.IGNORECASE
)
_PAGE_TOKEN = re.compile(r"""["']token["']\s*[:=]\s*["']([0-9A-Fa-f]{16,64})["']""")
_PAGE_NAME = re.compile(
    r"""["']?company[_-]name["']?\s*[:=]\s*"((?:[^"\\]|\\.){1,2000})\"""", re.IGNORECASE
)


def _lookup_failure(message: str) -> ComeetLookup:
    return ComeetLookup(ok=False, error=message)


def _page_name(raw: str) -> Optional[str]:
    try:
        decoded = json.loads(f'"{raw}"')
    except ValueError:
        decoded = raw
    text = _WS.sub(" ", "".join(ch for ch in decoded if ch.isprintable() or ch.isspace())).strip()
    return text[:MAX_COMEET_NAME_LENGTH] or None


def _near(matches: list, anchor: re.Match) -> Optional[re.Match]:
    """The first match within the page window of ``anchor``."""
    for match in matches:
        if max(match.start() - anchor.end(), anchor.start() - match.end(), 0) <= _COMEET_PAGE_WINDOW:
            return match
    return None


def _read_hosted_page(text: str, uid: str) -> ComeetLookup:
    uid_matches = list(_PAGE_UID.finditer(text))
    if not uid_matches:
        return _lookup_failure("The Comeet page does not show a company uid")
    if {m.group(1).strip().upper() for m in uid_matches} != {uid}:
        return _lookup_failure("The Comeet page belongs to a different company uid")
    tokens = list(_PAGE_TOKEN.finditer(text))
    names = list(_PAGE_NAME.finditer(text))
    for anchor in uid_matches:
        token_match = _near(tokens, anchor)
        if token_match is not None:
            name_match = _near(names, anchor)
            return ComeetLookup(
                ok=True,
                token=token_match.group(1).upper(),
                company_name=_page_name(name_match.group(1)) if name_match else None,
            )
    return _lookup_failure("The Comeet page does not show a token")


def lookup_comeet_company(
    slug: str,
    company_uid: str,
    *,
    opener=None,
    timeout: float = 20,
) -> ComeetLookup:
    """Read a company's uid, token and name from its hosted page on comeet.com.

    One ``GET`` to ``https://www.comeet.com/jobs/{slug}/{company_uid}``, built
    from the arguments and never from a caller-supplied URL. Redirects are not
    followed. The page is untrusted text: only the three values are taken from
    it, and a failure carries a fixed message, never page content.
    """
    uid = normalize_comeet_uid(company_uid)
    clean_slug = slug.strip() if isinstance(slug, str) else ""
    if not clean_slug:
        raise ValueError("Comeet company slug must be a non-empty string")
    if opener is None:
        opener = _default_opener()
    body, failure = _get_bytes(
        f"https://{COMEET_PAGE_HOST}/jobs/{_quote_token(clean_slug)}/{uid}",
        opener,
        timeout,
        accept="text/html,application/xhtml+xml",
        status_failure=lambda code: _fail(ERROR_UNAVAILABLE, f"Comeet page returned HTTP {code}"),
        quiet=True,
    )
    if failure is not None or body is None:
        return _lookup_failure(failure.error if failure else "The Comeet page could not be read")
    return _read_hosted_page(html.unescape(body.decode("utf-8", errors="replace")), uid)


# ---------------------------------------------------------------------------
# Workday
# ---------------------------------------------------------------------------

WORKDAY_PAGE_SIZE = 20
WORKDAY_MAX_LIST_REQUESTS = 40
WORKDAY_PAUSE_SECONDS = 1.0
_WORKDAY_TOKEN = re.compile(r"^([a-z0-9-]{1,63})\.(wd\d{1,3})\.myworkdayjobs\.com/([A-Za-z0-9_-]{1,128})$")
_WORKDAY_PATH = re.compile(r"^/job(/[^/?#\\]+)+$")
_WORKDAY_POSTED = re.compile(r"^posted\s+(today|yesterday|(\d+)\s+days?\s+ago)$", re.IGNORECASE)
_WORKDAY_MAX_LABELS = 3


def normalize_workday_token(value: Any) -> str:
    """``<tenant>.<wdN>.myworkdayjobs.com/<site>``, host in lower case."""
    text = value.strip() if isinstance(value, str) else ""
    host, _, site = text.partition("/")
    token = f"{host.lower()}/{site}"
    if not _WORKDAY_TOKEN.match(token):
        raise ValueError(
            "a Workday board is <tenant>.<wdN>.myworkdayjobs.com/<site>, "
            "for example acme.wd5.myworkdayjobs.com/External"
        )
    return token


def _workday_bases(token: str) -> tuple[str, str]:
    """``(public site address, data address)`` for a validated token."""
    host, _, site = token.partition("/")
    tenant = host.split(".")[0]
    return f"https://{host}/{site}", f"https://{host}/wday/cxs/{tenant}/{site}"


def _is_place_filter(name: str) -> bool:
    """True for a site filter that is about where the job is.

    Sites name it differently: ``locations``, ``locationMainGroup``,
    ``Location_Country``, ``Country``, or a long generated name that ends in
    ``..._Country_from_Job_Posting_Location_Extended``.
    """
    lowered = name.lower()
    return "location" in lowered or "country" in lowered


def _workday_location_facets(facets: Any, wanted: list[str]) -> tuple[Optional[str], list[str], list[str]]:
    """``(filter name, value ids, labels)`` of the location filter matching most."""
    hits: dict[str, list[tuple[str, str]]] = {}

    def walk(node: Any, depth: int) -> None:
        if not isinstance(node, dict) or depth > 4:
            return
        name = node.get("facetParameter")
        for value in node.get("values") or []:
            if not isinstance(value, dict):
                continue
            if isinstance(value.get("values"), list):
                walk(value, depth + 1)
                continue
            label, ident = value.get("descriptor"), value.get("id")
            if (
                isinstance(name, str)
                and _is_place_filter(name)
                and isinstance(label, str)
                and isinstance(ident, str)
                and any(w in label.lower() for w in wanted)
            ):
                hits.setdefault(name, []).append((ident, label))

    for facet in facets if isinstance(facets, list) else []:
        walk(facet, 0)
    if not hits:
        return None, [], []
    name = max(hits, key=lambda key: len(hits[key]))
    return name, [ident for ident, _ in hits[name]], [label for _, label in hits[name]]


def _workday_posted(label: Any, now: datetime) -> Optional[datetime]:
    match = _WORKDAY_POSTED.match(label.strip()) if isinstance(label, str) else None
    if match is None:
        return None
    word = match.group(1).lower()
    days = 0 if word == "today" else 1 if word == "yesterday" else int(match.group(2))
    day = (now - timedelta(days=days)).astimezone(timezone.utc)
    return day.replace(hour=0, minute=0, second=0, microsecond=0)


def _workday_posting(
    job: dict, site_url: str, wanted: list[str], labels: list[str], now: datetime
) -> Optional[NormalizedPosting]:
    path = job.get("externalPath")
    bullets = job.get("bulletFields")
    raw_id = _clean_str(bullets[0]) if isinstance(bullets, list) and bullets else None
    title = _clean_str(job.get("title"))
    if not isinstance(path, str) or not _WORKDAY_PATH.match(path) or ".." in path:
        return None
    url = _usable_url(site_url + path)
    if raw_id is None or title is None or url is None or len(raw_id) > MAX_EXTERNAL_ID_LENGTH:
        return None
    location = _clean_str(job.get("locationsText"))
    if labels and not any(w in (location or "").lower() for w in wanted):
        # "2 Locations": say which wanted location the site matched it by.
        matched = ", ".join(labels[:_WORKDAY_MAX_LABELS])
        location = f"{location} ({matched})" if location else matched
    return NormalizedPosting(
        provider="workday",
        external_job_id=raw_id,
        title=title,
        company_name=None,
        location=location,
        remote=None,
        url=url,
        canonical_url=canonicalize_job_url(url).canonical_url,
        description_text="",
        posted_at=_workday_posted(job.get("postedOn"), now),
    )


def _fetch_workday(
    token: str,
    opener,
    timeout: float,
    locations: Optional[list[str]],
    keywords: Optional[list[str]],
    sleep: Callable[[float], None],
) -> BoardFetchResult:
    site_url, api = _workday_bases(token)
    wanted = [w.strip().lower() for w in locations or [] if isinstance(w, str) and w.strip()]
    searches = [k.strip() for k in keywords or [] if isinstance(k, str) and k.strip()] or [""]
    now = datetime.now(timezone.utc)
    # One budget for the whole fetch, the description requests included only
    # in the pause: every request after the first waits first.
    state = {"requests": 0, "stopped": False}

    def ask(url: str, body: Any = None) -> tuple[Any, Optional[BoardFetchResult]]:
        if state["requests"]:
            sleep(WORKDAY_PAUSE_SECONDS)
        state["requests"] += 1
        payload, failure = _decode_json(
            *_get_bytes(url, opener, timeout, accept="application/json", json_body=body)
        )
        if failure is not None and failure.error_kind == ERROR_RATE_LIMITED:
            state["stopped"] = True
        return payload, failure

    def page(applied: dict, text: str, offset: int):
        return ask(
            f"{api}/jobs",
            {"appliedFacets": applied, "limit": WORKDAY_PAGE_SIZE, "offset": offset, "searchText": text},
        )

    applied: dict[str, list[str]] = {}
    labels: list[str] = []
    first: Any = None
    if wanted:
        probe, failure = page({}, "", 0)
        if failure is not None:
            return failure
        if not isinstance(probe, dict):
            return _fail(ERROR_BAD_PAYLOAD, "unexpected workday response shape")
        name, ids, labels = _workday_location_facets(probe.get("facets"), wanted)
        if name is None:
            # None of the wanted places is one this employer lists jobs in.
            return _ok([])
        applied = {name: ids}
    found: dict[str, NormalizedPosting] = {}
    list_requests = 1 if wanted else 0
    for text in searches:
        offset = 0
        total: Optional[int] = None
        while list_requests < WORKDAY_MAX_LIST_REQUESTS:
            payload, failure = page(applied, text, offset)
            list_requests += 1
            if failure is not None:
                # What was already listed is lost with the failure: a partial
                # list would read as "these are all the jobs".
                return failure
            jobs = payload.get("jobPostings") if isinstance(payload, dict) else None
            if not isinstance(jobs, list):
                return _fail(ERROR_BAD_PAYLOAD, "unexpected workday response shape")
            if total is None and isinstance(payload.get("total"), int):
                total = payload["total"]  # only the first page is sure to carry it
            for job in jobs:
                posting = _workday_posting(job, site_url, wanted, labels, now) if isinstance(job, dict) else None
                if posting is not None:
                    found.setdefault(posting.external_job_id, posting)
            offset += WORKDAY_PAGE_SIZE
            if not jobs or len(jobs) < WORKDAY_PAGE_SIZE or (total is not None and offset >= total):
                break

    def describe(posting: NormalizedPosting) -> str:
        path = posting.url[len(site_url):]
        if state["stopped"] or not posting.url.startswith(site_url) or not _WORKDAY_PATH.match(path):
            return ""
        payload, failure = ask(api + quote(path, safe="/"))
        info = payload.get("jobPostingInfo") if failure is None and isinstance(payload, dict) else None
        return _html_or_plain(info.get("jobDescription"), None) if isinstance(info, dict) else ""

    result = _ok(list(found.values()))
    result.describe = describe
    return result


ERROR_NEEDS_BROWSER = "needs_browser"
WORKDAY_NEEDS_BROWSER = (
    "Workday turns programs away. The browser extension reads it: use Find "
    "new jobs, or the button in the extension's popup."
)


EIGHTFOLD_NEEDS_BROWSER = (
    "This careers site turns programs away. The browser extension reads it "
    "along with the Workday companies."
)


def workday_site(token: str) -> tuple[str, str]:
    """``(public site address, data address)`` of a Workday source."""
    return _workday_bases(normalize_workday_token(token))


def workday_postings_from_browser(
    token: str,
    jobs: Any,
    *,
    locations: Optional[list[str]] = None,
    labels: Optional[list[str]] = None,
    now: Optional[datetime] = None,
) -> list[NormalizedPosting]:
    """Postings a browser read from a Workday site, as this module's own.

    ``jobs`` are the site's list items (``title``, ``externalPath``,
    ``locationsText``, ``postedOn``, ``bulletFields``), each with the
    ``description`` the browser read for it. Nothing here is trusted: every
    item goes through the same checks as one this module fetched itself.
    """
    site_url, _ = workday_site(token)
    wanted = [w.strip().lower() for w in locations or [] if isinstance(w, str) and w.strip()]
    clean_labels = [l for l in labels or [] if isinstance(l, str)][:50]
    moment = now or datetime.now(timezone.utc)
    found: dict[str, NormalizedPosting] = {}
    for job in jobs if isinstance(jobs, list) else []:
        if not isinstance(job, dict):
            continue
        posting = _workday_posting(job, site_url, wanted, clean_labels, moment)
        if posting is None:
            continue
        description = job.get("description")
        text = _html_or_plain(description, None) if isinstance(description, str) else ""
        found.setdefault(posting.external_job_id, dataclasses.replace(posting, description_text=text))
    return list(found.values())


# ---- Eightfold (employer-branded careers sites: Microsoft, NVIDIA, ...) ----
#
# The site's own search feed, the one its careers page reads:
#   GET https://<host>/api/pcsx/search?domain=<domain>&query=&location=&start=
#   GET https://<host>/api/pcsx/position_details?position_id=<id>&domain=<domain>
# Ten postings a page, no descriptions in the list. ``board_token`` is
# ``<host>/<domain>``, for example ``apply.careers.microsoft.com/microsoft.com``.

EIGHTFOLD_PAGE_SIZE = 10
EIGHTFOLD_MAX_LIST_REQUESTS = 40
EIGHTFOLD_PAUSE_SECONDS = 1.0
_EIGHTFOLD_TOKEN = re.compile(
    r"^((?:[a-z0-9-]{1,63}\.){1,5}[a-z]{2,24})/((?:[a-z0-9-]{1,63}\.){1,4}[a-z]{2,24})$"
)
# Careers sites known to be Eightfold, and the ``domain`` each one expects.
EIGHTFOLD_SITES = {
    "apply.careers.microsoft.com": "microsoft.com",
    "jobs.nvidia.com": "nvidia.com",
}


# Sites that refuse this program (HTTP 429 to its first request), read by the
# browser extension instead. Its manifest lists the same hosts.
EIGHTFOLD_BROWSER_HOSTS = frozenset({"apply.careers.microsoft.com"})


def normalize_eightfold_token(value: Any) -> str:
    """``<host>/<domain>`` in lower case."""
    token = value.strip().lower() if isinstance(value, str) else ""
    if not _EIGHTFOLD_TOKEN.match(token):
        raise ValueError(
            "an Eightfold careers site is <host>/<domain>, for example "
            "apply.careers.microsoft.com/microsoft.com"
        )
    return token


def _eightfold_posting(job: dict, host: str, domain: str) -> Optional[NormalizedPosting]:
    position = job.get("id")
    if isinstance(position, bool) or not isinstance(position, (int, str)) or not re.fullmatch(r"\d{1,24}", str(position)):
        return None
    title = _clean_str(job.get("name"))
    raw_id = _clean_str(job.get("displayJobId")) or _clean_str(job.get("atsJobId")) or str(position)
    url = _usable_url(f"https://{host}/careers?pid={position}&domain={domain}")
    if title is None or url is None or len(raw_id) > MAX_EXTERNAL_ID_LENGTH:
        return None
    places = job.get("locations")
    location = "; ".join(p.strip() for p in places if isinstance(p, str) and p.strip()) if isinstance(places, list) else ""
    stamp = job.get("postedTs")
    posted = None
    if isinstance(stamp, (int, float)) and not isinstance(stamp, bool) and 0 < stamp < 4_102_444_800:
        posted = datetime.fromtimestamp(stamp, tz=timezone.utc)
    return NormalizedPosting(
        provider="eightfold",
        external_job_id=raw_id,
        title=title,
        company_name=None,
        location=location or None,
        remote=None,
        url=url,
        canonical_url=canonicalize_job_url(url).canonical_url,
        description_text="",
        posted_at=posted,
    )


def _fetch_eightfold(
    token: str,
    opener,
    timeout: float,
    locations: Optional[list[str]],
    keywords: Optional[list[str]],
    sleep: Callable[[float], None],
) -> BoardFetchResult:
    host, _, domain = token.partition("/")
    base = f"https://{host}/api/pcsx"
    places = [w.strip() for w in locations or [] if isinstance(w, str) and w.strip()]
    searches = [k.strip() for k in keywords or [] if isinstance(k, str) and k.strip()] or [""]
    state = {"requests": 0, "stopped": False}

    def ask(path: str, params: dict) -> tuple[Any, Optional[BoardFetchResult]]:
        if state["requests"]:
            sleep(EIGHTFOLD_PAUSE_SECONDS)
        state["requests"] += 1
        payload, failure = _decode_json(
            *_get_bytes(f"{base}/{path}?{urlencode(params)}", opener, timeout, accept="application/json")
        )
        if failure is not None and failure.error_kind == ERROR_RATE_LIMITED:
            state["stopped"] = True
        if failure is None:
            payload = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else payload
        return payload, failure

    def page(text: str, place: str, start: int):
        return ask("search", {"domain": domain, "query": text, "location": place, "start": start})

    def count_of(payload: Any) -> Optional[int]:
        value = payload.get("count") if isinstance(payload, dict) else None
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    list_requests = 0
    place = ""
    if places:
        # The wanted place the site lists most jobs under (the country, as a
        # rule) is the one searched: its results hold the cities' too.
        best = 0
        for candidate in places:
            if list_requests >= EIGHTFOLD_MAX_LIST_REQUESTS // 2:
                break
            payload, failure = page("", candidate, 0)
            list_requests += 1
            if failure is not None:
                return failure
            if not isinstance(payload, dict) or not isinstance(payload.get("positions"), list):
                return _fail(ERROR_BAD_PAYLOAD, "unexpected eightfold response shape")
            shown = [p for p in payload["positions"] if isinstance(p, dict)]
            named = sum(candidate.lower() in " ".join(map(str, p.get("locations") or [])).lower() for p in shown)
            if named * 2 < len(shown) or not shown:
                # The site did not know the place ("worldwide") and answered
                # with jobs from anywhere.
                continue
            found_here = count_of(payload) or len(shown)
            if found_here > best:
                best, place = found_here, candidate
        if not best:
            return _ok([])
    found: dict[str, NormalizedPosting] = {}
    position_ids: dict[str, str] = {}
    for text in searches:
        start = 0
        total: Optional[int] = None
        while list_requests < EIGHTFOLD_MAX_LIST_REQUESTS:
            payload, failure = page(text, place, start)
            list_requests += 1
            if failure is not None:
                return failure
            jobs = payload.get("positions") if isinstance(payload, dict) else None
            if not isinstance(jobs, list):
                return _fail(ERROR_BAD_PAYLOAD, "unexpected eightfold response shape")
            if total is None:
                total = count_of(payload)
            for job in jobs:
                posting = _eightfold_posting(job, host, domain) if isinstance(job, dict) else None
                if posting is not None and posting.external_job_id not in found:
                    found[posting.external_job_id] = posting
                    position_ids[posting.external_job_id] = str(job["id"])
            start += EIGHTFOLD_PAGE_SIZE
            if len(jobs) < EIGHTFOLD_PAGE_SIZE or (total is not None and start >= total):
                break

    def describe(posting: NormalizedPosting) -> str:
        position = position_ids.get(posting.external_job_id)
        if state["stopped"] or position is None:
            return ""
        payload, failure = ask("position_details", {"position_id": position, "domain": domain, "hl": "en"})
        text = payload.get("jobDescription") if failure is None and isinstance(payload, dict) else None
        return _html_or_plain(text, None) if isinstance(text, str) else ""

    result = _ok(list(found.values()))
    result.describe = describe
    return result


def eightfold_postings_from_browser(token: str, jobs: Any) -> list[NormalizedPosting]:
    """Postings a browser read from an Eightfold site, checked like our own."""
    host, _, domain = normalize_eightfold_token(token).partition("/")
    found: dict[str, NormalizedPosting] = {}
    for job in jobs if isinstance(jobs, list) else []:
        posting = _eightfold_posting(job, host, domain) if isinstance(job, dict) else None
        if posting is None:
            continue
        description = job.get("description")
        text = _html_or_plain(description, None) if isinstance(description, str) else ""
        found.setdefault(posting.external_job_id, dataclasses.replace(posting, description_text=text))
    return list(found.values())


# ---- Sources the browser extension reads ----


def is_browser_source(provider: str, board_token: str) -> bool:
    """True for a site that turns programs away, so only a browser reads it."""
    if provider == "workday":
        return True
    return provider == "eightfold" and board_token.partition("/")[0].lower() in EIGHTFOLD_BROWSER_HOSTS


def browser_source_plan(provider: str, board_token: str) -> Optional[dict[str, str]]:
    """How the extension reads this source, or ``None`` if it does not."""
    if not is_browser_source(provider, board_token):
        return None
    try:
        if provider == "workday":
            site_url, api_url = workday_site(board_token)
            return {"kind": "workday", "site_url": site_url, "api_url": api_url}
        host, _, domain = normalize_eightfold_token(board_token).partition("/")
    except ValueError:
        return None
    return {
        "kind": "eightfold",
        "site_url": f"https://{host}/careers",
        "api_url": f"https://{host}/api/pcsx",
        "domain": domain,
    }


def postings_from_browser(
    provider: str,
    board_token: str,
    jobs: Any,
    *,
    locations: Optional[list[str]] = None,
    labels: Optional[list[str]] = None,
) -> list[NormalizedPosting]:
    if provider == "eightfold":
        return eightfold_postings_from_browser(board_token, jobs)
    return workday_postings_from_browser(board_token, jobs, locations=locations, labels=labels)


# provider -> (list URL builder, jobs extractor, per-job mapper)
_FETCHERS: dict[str, tuple[Callable, Callable, Callable]] = {
    "greenhouse": (_greenhouse_url, _jobs_key_list, _greenhouse_posting),
    "lever": (_lever_url, _lever_jobs, _lever_posting),
    "ashby": (_ashby_url, _jobs_key_list, _ashby_posting),
}
# ---- Amazon (amazon.jobs, Amazon's own careers site) ----
#
# The search feed the careers site itself reads:
#   GET https://www.amazon.jobs/en/search.json?normalized_country_code[]=ISR
#       &result_limit=100&offset=<n>&sort=recent
# A hundred postings a page, each with its description and qualifications.
# ``board_token`` is one or more three-letter country codes, for example
# ``ISR`` or ``ISR,AUS``: Amazon lists tens of thousands of jobs, so a board
# is the countries you want, and your filter's places narrow it further.

AMAZON_SEARCH_URL = "https://www.amazon.jobs/en/search.json"
AMAZON_SITE = "https://www.amazon.jobs"
AMAZON_PAGE_SIZE = 100
AMAZON_MAX_LIST_REQUESTS = 10
AMAZON_PAUSE_SECONDS = 1.0
_AMAZON_TOKEN = re.compile(r"^[A-Z]{3}(?:,[A-Z]{3}){0,9}$")
# Amazon writes a place as "Haifa, Haifa, ISR": the country's name is added
# for the common codes, so a filter place such as "israel" still matches.
_AMAZON_COUNTRY_NAMES = {
    "ISR": "Israel", "AUS": "Australia", "USA": "United States", "CAN": "Canada",
    "GBR": "United Kingdom", "IRL": "Ireland", "DEU": "Germany", "FRA": "France",
    "NLD": "Netherlands", "ESP": "Spain", "ITA": "Italy", "POL": "Poland",
    "LUX": "Luxembourg", "IND": "India", "SGP": "Singapore", "JPN": "Japan",
    "NZL": "New Zealand", "ZAF": "South Africa", "ROU": "Romania", "CZE": "Czechia",
}
_AMAZON_JOB_PATH = re.compile(r"^/[a-z]{2}(?:-[a-z]{2})?/jobs/\d{1,12}(?:/[A-Za-z0-9._~%-]{0,200})?$")


def normalize_amazon_token(value: Any) -> str:
    """Country codes in upper case, comma-separated, no spaces."""
    text = value if isinstance(value, str) else ""
    token = ",".join(part.strip().upper() for part in text.split(",") if part.strip())
    if not _AMAZON_TOKEN.match(token):
        raise ValueError(
            "an Amazon board is one or more three-letter country codes, "
            "for example ISR or ISR,AUS"
        )
    return token


def _amazon_section(title: str, markup: Any) -> str:
    text = _html_or_plain(markup, None) if isinstance(markup, str) else ""
    return f"{title}\n{text}" if text.strip() else ""


def _amazon_location(job: dict) -> Optional[str]:
    place = _clean_str(job.get("normalized_location")) or _clean_str(job.get("location"))
    code = _clean_str(job.get("country_code"))
    name = _AMAZON_COUNTRY_NAMES.get(code.upper()) if code else None
    if name is None or (place and name.lower() in place.lower()):
        return place
    return f"{place} ({name})" if place else name


def _amazon_posting(job: dict) -> Optional[NormalizedPosting]:
    raw_id = _clean_str(job.get("id_icims"))
    title = _clean_str(job.get("title"))
    path = job.get("job_path")
    if (
        raw_id is None
        or title is None
        or not re.fullmatch(r"\d{1,12}", raw_id)
        or not isinstance(path, str)
        or not _AMAZON_JOB_PATH.match(path)
    ):
        return None
    url = _usable_url(AMAZON_SITE + path)
    if url is None:
        return None
    parts = [
        _amazon_section("", job.get("description")).strip(),
        _amazon_section("Basic qualifications", job.get("basic_qualifications")),
        _amazon_section("Preferred qualifications", job.get("preferred_qualifications")),
    ]
    posted = None
    stamp = _clean_str(job.get("posted_date"))
    if stamp:
        try:
            posted = datetime.strptime(stamp, "%B %d, %Y").replace(tzinfo=timezone.utc)
        except ValueError:
            posted = None
    return NormalizedPosting(
        provider="amazon",
        external_job_id=raw_id,
        title=title,
        company_name=_clean_str(job.get("company_name")),
        location=_amazon_location(job),
        remote=None,
        url=url,
        canonical_url=canonicalize_job_url(url).canonical_url,
        description_text="\n\n".join(p for p in parts if p),
        posted_at=posted,
    )


def _fetch_amazon(
    token: str,
    opener,
    timeout: float,
    sleep: Callable[[float], None],
) -> BoardFetchResult:
    countries = token.split(",")
    found: dict[str, NormalizedPosting] = {}
    requests = 0
    offset = 0
    total: Optional[int] = None
    while requests < AMAZON_MAX_LIST_REQUESTS:
        if requests:
            sleep(AMAZON_PAUSE_SECONDS)
        requests += 1
        query = urlencode(
            [("normalized_country_code[]", c) for c in countries]
            + [("result_limit", AMAZON_PAGE_SIZE), ("offset", offset), ("sort", "recent")]
        )
        payload, failure = _get_json(f"{AMAZON_SEARCH_URL}?{query}", opener, timeout)
        if failure is not None:
            return failure if not found else _ok(list(found.values()))
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(jobs, list):
            return _fail(ERROR_BAD_PAYLOAD, "unexpected amazon response shape")
        if total is None:
            hits = payload.get("hits")
            total = hits if isinstance(hits, int) and not isinstance(hits, bool) else None
        for job in jobs:
            posting = _amazon_posting(job) if isinstance(job, dict) else None
            if posting is not None:
                found.setdefault(posting.external_job_id, posting)
        offset += AMAZON_PAGE_SIZE
        if len(jobs) < AMAZON_PAGE_SIZE or (total is not None and offset >= total):
            break
    return _ok(list(found.values()))


# ---- WP Job Manager (WordPress job boards) ----
#
# Job boards built on WordPress's WP Job Manager plugin publish their
# listings through the WordPress REST API:
#   GET https://<site>/wp-json/wp/v2/job-listings?per_page=100&page=<n>
#       &_fields=id,date_gmt,link,title,content,meta,job_listing_region
#   GET https://<site>/wp-json/wp/v2/job_listing_region?per_page=100
# The site is any WordPress install, so it must be on WPJM_SITES: the app
# never reads a host you typed that is not listed. A board lists many
# employers; each posting's company is its ``_company_name``.
# Not kept: ``_application``, the apply contact, often a private email.

#: Host -> (path of the WordPress install, the country every job is in or
#: None). The country is added to a location that does not name it, so a
#: filter place such as "israel" matches "Jerusalem, Jerusalem Area".
WPJM_SITES: dict[str, tuple[str, Optional[str]]] = {
    "www.nbn.org.il": ("jobboard", "Israel"),
}
#: The watchlist name a site gets when you add it without one. Its jobs carry
#: their own employers' names; the note says this one is a board.
WPJM_NAMES = {
    "www.nbn.org.il/jobboard": "Nefesh B'Nefesh (job board)",
}
WPJM_PAGE_SIZE = 100
WPJM_MAX_LIST_REQUESTS = 10
WPJM_PAUSE_SECONDS = 1.0
_WPJM_FIELDS = "id,date_gmt,link,title,content,meta,job_listing_region"


def normalize_wpjm_token(value: Any) -> str:
    """``<host>/<path>`` of a site on WPJM_SITES, in lower case."""
    token = value.strip().strip("/").lower() if isinstance(value, str) else ""
    host, _, path = token.partition("/")
    if host not in WPJM_SITES or WPJM_SITES[host][0] != path:
        sites = ", ".join(f"{h}/{p}" for h, (p, _) in WPJM_SITES.items())
        raise ValueError(f"not a WP Job Manager board the app reads; the boards are: {sites}")
    return token


def _wpjm_regions(site: str, opener, timeout: float) -> dict[int, tuple[str, int]]:
    """Region id -> (name, parent id); empty when the site has no regions."""
    payload, failure = _get_json(
        f"https://{site}/wp-json/wp/v2/job_listing_region?per_page=100&_fields=id,name,parent",
        opener,
        timeout,
    )
    regions: dict[int, tuple[str, int]] = {}
    if failure is None and isinstance(payload, list):
        for term in payload:
            if not isinstance(term, dict):
                continue
            term_id, parent = term.get("id"), term.get("parent")
            name = html.unescape(_clean_str(term.get("name")) or "")
            if isinstance(term_id, int) and not isinstance(term_id, bool) and name:
                regions[term_id] = (name, parent if isinstance(parent, int) and not isinstance(parent, bool) else 0)
    return regions


def _wpjm_location(
    meta: dict, region_ids: Any, regions: dict[int, tuple[str, int]], country: Optional[str]
) -> Optional[str]:
    """The posting's own location, else its regions (each place before its
    parent), with the site's country added when the text does not name it."""
    place = _clean_str(meta.get("_job_location")) or _wpjm_region_names(region_ids, regions)
    if country is None or (place and country.lower() in place.lower()):
        return place
    return f"{place}, {country}" if place else None


def _wpjm_region_names(region_ids: Any, regions: dict[int, tuple[str, int]]) -> Optional[str]:
    ids = [i for i in region_ids if isinstance(i, int) and not isinstance(i, bool)] if isinstance(region_ids, list) else []
    parents = {regions[i][1] for i in ids if i in regions}
    # Leaves first ("Tel Aviv"), then the regions they sit in.
    ordered = [i for i in ids if i not in parents] + [i for i in ids if i in parents]
    names = [regions[i][0] for i in ordered if i in regions]
    return ", ".join(dict.fromkeys(names)) or None


def _wpjm_posting(job: dict, site: str, regions: dict[int, tuple[str, int]]) -> Optional[NormalizedPosting]:
    job_id = job.get("id")
    title_obj = job.get("title")
    title = html.unescape(_clean_str(title_obj.get("rendered")) or "") if isinstance(title_obj, dict) else ""
    url = _usable_url(job.get("link"))
    meta = job.get("meta") if isinstance(job.get("meta"), dict) else {}
    if isinstance(job_id, bool) or not isinstance(job_id, int) or not title or url is None:
        return None
    if (urlsplit(url).hostname or "").lower() != site.split("/")[0]:
        return None
    if meta.get("_filled") in (1, "1", True):
        return None
    content = job.get("content")
    remote = meta.get("_remote_position")
    return NormalizedPosting(
        provider="wpjobmanager",
        external_job_id=f"{site}:{job_id}",
        title=title,
        company_name=html.unescape(_clean_str(meta.get("_company_name")) or "") or None,
        location=_wpjm_location(meta, job.get("job_listing_region"), regions, WPJM_SITES[site.split("/")[0]][1]),
        remote=True if remote in (1, "1", True) else None,
        url=url,
        canonical_url=canonicalize_job_url(url).canonical_url,
        description_text=_html_or_plain(content.get("rendered"), None) if isinstance(content, dict) else "",
        posted_at=_parse_dt(job.get("date_gmt")),
    )


def _wpjm_page_failure(code: int) -> BoardFetchResult:
    # WordPress answers 400 for a page past the last one.
    if code == 400:
        return _fail(ERROR_NOT_FOUND, "past the last page")
    return _status_failure(code)


def _fetch_wpjm(token: str, opener, timeout: float, sleep: Callable[[float], None]) -> BoardFetchResult:
    regions = _wpjm_regions(token, opener, timeout)
    found: dict[str, NormalizedPosting] = {}
    for page in range(1, WPJM_MAX_LIST_REQUESTS + 1):
        sleep(WPJM_PAUSE_SECONDS)
        query = urlencode({"per_page": WPJM_PAGE_SIZE, "page": page, "_fields": _WPJM_FIELDS})
        payload, failure = _decode_json(
            *_get_bytes(
                f"https://{token}/wp-json/wp/v2/job-listings?{query}",
                opener,
                timeout,
                accept="application/json",
                status_failure=_wpjm_page_failure,
            )
        )
        if failure is not None:
            if page > 1 and failure.error == "past the last page":
                break
            return failure if not found else _ok(list(found.values()))
        if not isinstance(payload, list):
            return _fail(ERROR_BAD_PAYLOAD, "unexpected WP Job Manager response shape")
        if not payload:
            break
        for job in payload:
            posting = _wpjm_posting(job, token, regions) if isinstance(job, dict) else None
            if posting is not None:
                found.setdefault(posting.external_job_id, posting)
    return _ok(list(found.values()))


# ---------------------------------------------------------------------------
# Deloitte Israel's careers site (ADR-017)
# ---------------------------------------------------------------------------
# The site has no job list as data, only a sitemap of its job pages, so a
# read takes the sitemap and then each English job page, one a second. Only
# this one host is read this way.

DELOITTE_SITE = "careers.deloitte.co.il"
DELOITTE_NAME = "Deloitte Israel"
DELOITTE_SITEMAP = f"https://{DELOITTE_SITE}/wp-sitemap-posts-deloitte_careers-1.xml"
DELOITTE_MAX_PAGES = 120
DELOITTE_PAUSE_SECONDS = 1.0
#: A page read this recently is taken from memory instead of being read again.
DELOITTE_PAGE_MEMORY_SECONDS = 24 * 3600
_DELOITTE_PAGE = re.compile(r"^https://careers\.deloitte\.co\.il/position/([a-z0-9-]+?)-en/$")
# url -> (monotonic time read, posting or None when the page did not parse)
_deloitte_pages: dict[str, tuple[float, Optional[NormalizedPosting]]] = {}


def normalize_deloitte_token(value: Any) -> str:
    token = value.strip().strip("/").lower() if isinstance(value, str) else ""
    token = token.removeprefix("https://").removeprefix("www.")
    if token != DELOITTE_SITE:
        raise ValueError(f"not a careers site the app reads; the site is {DELOITTE_SITE}")
    return token


def _deloitte_page_urls(xml_text: str) -> list[str]:
    """The English job pages in the sitemap, in its order, without repeats."""
    urls = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml_text)
    return list(dict.fromkeys(html.unescape(u) for u in urls if _DELOITTE_PAGE.match(html.unescape(u))))


class _DeloitteHeadReader(HTMLParser):
    """The page's ``<h1>``, and the separate bits of text after it up to the next heading."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_title = 0
        self.title_parts: list[str] = []
        self.after_title = False
        self.labels: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _SKIP_TAGS:
            self._skip += 1
        elif tag == "h1" and not self.after_title:
            self.in_title += 1
        elif tag in ("h2", "h3", "h4") and self.after_title:
            self.after_title = None  # the labels end at the next heading

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self._skip:
            self._skip -= 1
        elif tag == "h1" and self.in_title:
            self.in_title -= 1
            if not self.in_title:
                self.after_title = True

    def handle_data(self, data: str) -> None:
        text = " ".join(data.split())
        if self._skip or not text:
            return
        if self.in_title:
            self.title_parts.append(text)
        elif self.after_title:
            self.labels.append(text)


def _deloitte_posting(url: str, markup: str) -> Optional[NormalizedPosting]:
    """A job page as a posting, or None when it does not have the expected parts.

    The page text runs: the title, a location and an area line, "Description",
    the description, and "Share this job".
    """
    reader = _DeloitteHeadReader()
    reader.feed(markup)
    reader.close()
    title = " ".join(reader.title_parts)
    lines = [line.strip() for line in html_to_text(markup).splitlines()]
    lines = [line for line in lines if line]
    try:
        start = lines.index(title)
        heading = lines.index("Description", start + 1)
    except ValueError:
        return None
    end = next((i for i in range(heading + 1, len(lines)) if lines[i].lower() == "share this job"), None)
    if not title or end is None or end == heading + 1:
        return None
    labels = [text for text in reader.labels if text.lower() not in ("apply", "< back")]
    location = next((line for line in labels if "israel" in line.lower()), labels[0] if labels else None)
    if location and "israel" not in location.lower():
        location = f"{location}, Israel"
    match = _DELOITTE_PAGE.match(url)
    return NormalizedPosting(
        provider="deloitte",
        external_job_id=match.group(1) if match else url,
        title=title,
        company_name=DELOITTE_NAME,
        location=location,
        remote=None,
        url=url,
        canonical_url=canonicalize_job_url(url).canonical_url,
        description_text="\n".join(lines[heading + 1 : end]),
        posted_at=None,
    )


def _fetch_deloitte(opener, timeout: float, sleep: Callable[[float], None], now: Callable[[], float]) -> BoardFetchResult:
    body, failure = _get_bytes(DELOITTE_SITEMAP, opener, timeout, accept="application/xml,text/xml")
    if failure is not None:
        return failure
    urls = _deloitte_page_urls(body.decode("utf-8", "replace"))
    if not urls:
        return _fail(ERROR_BAD_PAYLOAD, "the careers site's sitemap lists no job pages")
    postings: list[NormalizedPosting] = []
    unread = 0
    for url in urls[:DELOITTE_MAX_PAGES]:
        held = _deloitte_pages.get(url)
        if held is not None and now() - held[0] < DELOITTE_PAGE_MEMORY_SECONDS:
            posting = held[1]
        else:
            sleep(DELOITTE_PAUSE_SECONDS)
            page, failure = _get_bytes(url, opener, timeout, accept="text/html")
            if failure is not None:
                if failure.error_kind == ERROR_NOT_FOUND:
                    continue  # taken down since the sitemap was built
                # Rate limited or down: keep what was read, unless nothing was.
                return failure if not postings else _ok(postings)
            posting = _deloitte_posting(url, page.decode("utf-8", "replace"))
            _deloitte_pages[url] = (now(), posting)
        if posting is None:
            unread += 1
        else:
            postings.append(posting)
    if not postings:
        return _fail(
            ERROR_BAD_PAYLOAD,
            f"none of the {unread} job pages could be read; the page layout may have changed",
        )
    if unread:
        logger.warning("Deloitte careers site: %d of %d job pages could not be read", unread, unread + len(postings))
    return _ok(postings)


PROVIDERS = (*_FETCHERS, "comeet", "workday", "eightfold", "amazon", "jsearch", "wpjobmanager", "deloitte")


def fetch_postings(
    provider: str,
    board_token: str,
    *,
    api_token: Optional[str] = None,
    opener=None,
    timeout: float = 20,
    locations: Optional[list[str]] = None,
    keywords: Optional[list[str]] = None,
    sleep: Callable[[float], None] = time.sleep,
    jsearch_key: Optional[str] = None,
    date_posted: str = "month",
) -> BoardFetchResult:
    """Fetch and normalize one company board. See the module docstring.

    ``api_token`` is the Comeet token; it is required for ``comeet`` and
    rejected for every other provider. ``locations`` and ``keywords`` narrow a
    Workday list on the site and are ignored by the other providers, whose
    one response is the whole board. ``sleep`` is the pause between Workday
    requests. ``jsearch_key`` and ``date_posted`` are for a JSearch search
    (``app.jsearch``), whose ``board_token`` is ``<country>:<query>``.
    """
    if not isinstance(provider, str) or provider not in PROVIDERS:
        raise ValueError(f"unsupported provider {provider!r}; expected one of {PROVIDERS}")
    token = board_token.strip() if isinstance(board_token, str) else ""
    if not token:
        raise ValueError("board_token must be a non-empty string")
    if provider == "comeet":
        uid = normalize_comeet_uid(token)
        comeet_token = normalize_comeet_token(api_token)
        if opener is None:
            opener = _default_opener()
        return _fetch_comeet(uid, comeet_token, opener, timeout)
    if api_token is not None:
        raise ValueError(f"api_token is not used by the {provider} provider")
    if provider == "jsearch":
        from . import jsearch  # imports this module

        return jsearch.fetch(
            jsearch.normalize_token(token),
            key=jsearch_key,
            date_posted=date_posted,
            opener=opener,
            timeout=max(timeout, 30),
        )
    if provider == "workday":
        workday_token = normalize_workday_token(token)
        if opener is None:
            opener = _default_opener()
        return _fetch_workday(workday_token, opener, timeout, locations, keywords, sleep)
    if provider == "eightfold":
        eightfold_token = normalize_eightfold_token(token)
        if opener is None:
            opener = _default_opener()
        return _fetch_eightfold(eightfold_token, opener, timeout, locations, keywords, sleep)
    if provider == "amazon":
        amazon_token = normalize_amazon_token(token)
        if opener is None:
            opener = _default_opener()
        return _fetch_amazon(amazon_token, opener, timeout, sleep)
    if provider == "deloitte":
        normalize_deloitte_token(token)
        if opener is None:
            opener = _default_opener()
        return _fetch_deloitte(opener, timeout, sleep, time.monotonic)
    if provider == "wpjobmanager":
        wpjm_token = normalize_wpjm_token(token)
        if opener is None:
            opener = _default_opener()
        return _fetch_wpjm(wpjm_token, opener, timeout, sleep)
    build_url, extract_jobs, to_posting = _FETCHERS[provider]
    if opener is None:
        opener = _default_opener()
    payload, failure = _get_json(build_url(token), opener, timeout)
    if failure is not None:
        return failure
    jobs = extract_jobs(payload)
    if jobs is None:
        return _fail(ERROR_BAD_PAYLOAD, f"unexpected {provider} response shape")
    return _ok(_collect(jobs, lambda job: to_posting(job, token)))
