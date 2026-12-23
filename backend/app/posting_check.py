"""Whether a job's posting is still open on the site it came from.

Greenhouse and Lever answer a plain, unauthenticated request for one posting:
found means open, "not found" means the posting was taken down. Workday
refuses programs, so the extension asks it from the applicant's browser and
reports the answer (``from_browser``). Anything
else (the site is down, it redirects, the link is on a site not known here)
is ``unknown``: a job is only called closed when the site itself said so.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any, Optional
from urllib.parse import quote, urlsplit

from .job_boards import USER_AGENT, _default_opener, lever_api_host

OPEN = "open"
CLOSED = "closed"
UNKNOWN = "unknown"
POSTING_STATES = (OPEN, CLOSED, UNKNOWN)

_TIMEOUT = 10.0
_MAX_BYTES = 2_000_000
_LOCALE_RE = re.compile(r"^[a-z]{2}(-[A-Za-z]{2})?$")


def _workday_api(url: str) -> Optional[str]:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if not host.endswith(".myworkdayjobs.com"):
        return None
    segments = [s for s in parts.path.split("/") if s]
    if segments and _LOCALE_RE.match(segments[0]):
        segments = segments[1:]
    if len(segments) < 3 or segments[1] != "job":
        return None
    rest = segments[2:]
    if "apply" in rest:
        rest = rest[: rest.index("apply")]
    if not rest:
        return None
    tenant = host.split(".")[0]
    path = "/".join(quote(s, safe="") for s in rest)
    return f"https://{host}/wday/cxs/{quote(tenant, safe='')}/{quote(segments[0], safe='')}/job/{path}"


def _board_api(platform: str, external_job_id: Optional[str], url: str = "") -> Optional[str]:
    board, _, posting = (external_job_id or "").partition(":")
    if not board or not posting:
        return None
    board, posting = quote(board, safe=""), quote(posting, safe="")
    if platform == "greenhouse":
        return f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{posting}"
    if platform == "lever":
        host = lever_api_host((urlsplit(url).hostname or "").lower() == "jobs.eu.lever.co")
        return f"https://{host}/v0/postings/{board}/{posting}"
    return None


def api_url(url: Optional[str], external_job_id: Optional[str], platform: Optional[str]) -> Optional[str]:
    """The address that answers for this one posting, or ``None`` if not known."""
    if platform in ("greenhouse", "lever"):
        return _board_api(platform, external_job_id, url or "")
    return _workday_api(url or "")


def needs_browser(url: Optional[str], platform: Optional[str]) -> bool:
    """Workday answers a program with a security check (HTTP 429), so its
    postings are asked about from the applicant's own browser, by the
    extension, and never from here."""
    return platform not in ("greenhouse", "lever") and _workday_api(url or "") is not None


NEEDS_BROWSER_NOTE = "Workday is checked from your browser: use the extension's Check Workday postings."


def from_browser(status: int, has_posting: bool, can_apply: Optional[bool]) -> tuple[str, str]:
    """``(state, note)`` from what the site answered the applicant's browser."""
    if status in (404, 410):
        return CLOSED, "The site no longer has this posting."
    if 200 <= status < 300 and has_posting:
        if can_apply is False:
            return CLOSED, "The posting no longer takes applications."
        return OPEN, ""
    return UNKNOWN, f"The site answered HTTP {status}."


def check(
    url: Optional[str],
    external_job_id: Optional[str],
    platform: Optional[str],
    *,
    opener: Any = None,
    timeout: float = _TIMEOUT,
) -> tuple[str, str]:
    """``(state, note)`` for one posting. Never raises."""
    if needs_browser(url, platform):
        return UNKNOWN, NEEDS_BROWSER_NOTE
    address = api_url(url, external_job_id, platform)
    if address is None:
        return UNKNOWN, "This site cannot be checked. Open the posting to see."
    opener = opener or _default_opener()
    request = urllib.request.Request(
        address, method="GET", headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    try:
        with opener.open(request, timeout=timeout) as response:
            body = response.read(_MAX_BYTES)
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 410):
            return CLOSED, "The site no longer has this posting."
        return UNKNOWN, f"The site answered HTTP {exc.code}."
    except Exception as exc:  # network down, timeout, bad TLS: not the job's fault
        return UNKNOWN, f"The site could not be reached ({type(exc).__name__})."
    try:
        payload = json.loads(body)
    except ValueError:
        return UNKNOWN, "The site's answer could not be read."
    if not isinstance(payload, (dict, list)):
        return UNKNOWN, "The site's answer could not be read."
    return OPEN, ""
