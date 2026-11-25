"""Read LinkedIn job-alert emails and file their postings as unconfirmed captures.

The contracts are ``docs/contracts/job_discovery.md`` (the endpoint, the
mapping to a ``JobCapture`` and the run record) and
``docs/contracts/gmail_integration.md`` (what may be read from the mailbox).

:func:`check_job_alerts` lists the messages from the sender allowlist inside
the look-back window, fetches those it has not processed yet (at most
:data:`MAX_MESSAGES_PER_CHECK`), parses each one for LinkedIn job links and
hands the postings to :func:`app.discovery.run_intake`, the pipeline an import
uses. Filters, dedupe, the per-run cap and the run lock are that pipeline's.

An alert email is untrusted input. The parser is pure: it reads a body already
in memory, cuts it to :data:`MAX_BODY_CHARS`, uses the stdlib HTML parser, takes
only a job id from a link and never fetches or follows anything. Nothing from a
message is kept except the posting fields and the message id (table
``gmail_alert_messages``), and nothing from a message is logged.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parseaddr
from html.parser import HTMLParser
from typing import Optional, Protocol
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from . import gmail_client
from .discovery import IntakePosting, run_intake
from .job_boards import NormalizedPosting
from .models import DiscoveryRun, ProcessedAlertMessage
from .url_canonicalizer import canonicalize_job_url

logger = logging.getLogger(__name__)

# The LinkedIn job-alert sender addresses. This is the one place that lists
# them: the Gmail query and the check of each fetched ``From`` header both read
# it. The addresses are the ones commonly documented for LinkedIn job alerts and
# have not been checked against a live alert. If a check files nothing although
# alerts are arriving, compare this list with the ``From`` address of a real
# alert. Entries are lower case and compared by exact match.
ALERT_SENDERS: tuple[str, ...] = (
    "jobalerts-noreply@linkedin.com",
    "jobs-listings@linkedin.com",
    "jobs-noreply@linkedin.com",
)

LOOKBACK_DAYS = 14
# Message ids requested from Gmail, then at most MAX_MESSAGES_PER_CHECK of the
# unprocessed ones are fetched. Listing more than are fetched keeps processed
# messages from pushing older unprocessed ones out of the window.
MAX_LISTED_IDS = 200
MAX_MESSAGES_PER_CHECK = 50
MAX_MESSAGE_ID_CHARS = 128

# Parser limits.
MAX_BODY_CHARS = 500_000
MAX_POSTINGS_PER_MESSAGE = 100
MAX_HREF_CHARS = 2048
FIELD_MAX = 512
MAX_JOB_ID_DIGITS = 19

CAPTURE_METHOD = "gmail_job_alert"
TRIGGER = "alert_check"
LABEL = "LinkedIn job alerts"
PROVIDER = "linkedin"

_ALLOWED_SENDERS = frozenset(ALERT_SENDERS)


# ---------------------------------------------------------------------------
# Query and sender
# ---------------------------------------------------------------------------


def build_query() -> str:
    """The Gmail search: the allowlisted senders inside the look-back window."""
    return f"from:({' OR '.join(ALERT_SENDERS)}) newer_than:{LOOKBACK_DAYS}d"


def sender_allowed(from_header: Optional[str]) -> bool:
    """True when the address in ``from_header`` is on the allowlist.

    The address is parsed with ``email.utils.parseaddr`` and compared in lower
    case by exact match, so an allowlisted address in a display name does not
    pass.
    """
    if not isinstance(from_header, str) or not from_header:
        return False
    _, address = parseaddr(from_header)
    return address.strip().lower() in _ALLOWED_SENDERS


# ---------------------------------------------------------------------------
# Links
# ---------------------------------------------------------------------------

# ``[0-9]``, not ``\d``: ``\d`` also matches digits of other scripts.
_JOB_PATH_RE = re.compile(r"(?:^|/)jobs/view/([0-9]{1,%d})(?:/|$)" % MAX_JOB_ID_DIGITS)


def job_id_from_link(href: object) -> Optional[str]:
    """The numeric job id of a LinkedIn job link, or ``None``.

    The link must be ``http`` or ``https``, its host ``linkedin.com`` or a
    subdomain (an exact suffix match on the parsed host, with no userinfo and no
    backslash anywhere in the link), and its path must
    contain ``jobs/view/<digits>``, which includes the ``/comm/jobs/view/``
    form. Anything else, including a redirect wrapper on another host that
    carries a LinkedIn URL in its query, gives ``None``. Nothing is fetched.
    """
    if not isinstance(href, str):
        return None
    href = href.strip()
    if not href or len(href) > MAX_HREF_CHARS or "\\" in href:
        return None
    try:
        parts = urlsplit(href)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or "@" in parts.netloc:
        return None
    if host != "linkedin.com" and not host.endswith(".linkedin.com"):
        return None
    match = _JOB_PATH_RE.search(parts.path)
    return match.group(1) if match else None


def canonical_job_url(job_id: str) -> str:
    """``https://www.linkedin.com/jobs/view/<id>``, built from the clean URL."""
    return canonicalize_job_url(f"https://www.linkedin.com/jobs/view/{job_id}").canonical_url


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AlertPosting:
    """One posting found in an alert email."""

    external_job_id: str
    canonical_url: str
    title: str
    company: Optional[str] = None
    location: Optional[str] = None


@dataclass(frozen=True)
class ParseResult:
    """The postings of one message, and how many job links had no title."""

    postings: list[AlertPosting] = field(default_factory=list)
    untitled: int = 0


# Anchor and line texts that label a link or a section instead of naming a
# posting. Compared lower case, without surrounding punctuation.
_GENERIC_LINES = frozenset(
    {
        "view job",
        "view jobs",
        "view",
        "view details",
        "see job",
        "see details",
        "apply",
        "apply now",
        "easy apply",
        "see all jobs",
        "see all jobs on linkedin",
        "see more jobs",
        "view all jobs",
        "view more jobs",
        "unsubscribe",
        "manage alerts",
        "manage job alerts",
        "edit alert",
        "learn more",
        "actively recruiting",
        "be an early applicant",
        "promoted",
        "new",
    }
)

_SKIP_TAGS = frozenset({"script", "style", "title", "template", "noscript"})
_BLOCK_TAGS = frozenset(
    {
        "address", "article", "aside", "blockquote", "br", "caption", "center",
        "dd", "div", "dl", "dt", "figcaption", "footer", "h1", "h2", "h3",
        "h4", "h5", "h6", "header", "hr", "li", "main", "ol", "p", "section",
        "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
    }
)  # fmt: skip

_URL_RE = re.compile(r"https?://[^\s<>\"'\\]{1,%d}" % MAX_HREF_CHARS)


def _clean(value: str) -> str:
    """Collapse whitespace and drop control and invisible format characters."""
    value = " ".join(value.split())
    value = "".join(ch for ch in value if unicodedata.category(ch) not in ("Cc", "Cf"))
    return " ".join(value.split())


# A line with an e-mail address, or one that opens a footer, belongs to the
# recipient or the sender's boilerplate, not to a posting. Such a line is never
# kept as a title, company or location.
_EMAIL_RE = re.compile(r"[^\s@<>]{1,64}@[^\s@<>]{1,255}\.[A-Za-z]{2,24}")
_FOOTER_PREFIXES = (
    "this email was intended for",
    "this email was sent to",
    "you are receiving",
    "you're receiving",
    "you received this",
)


_GREETING_RE = re.compile(r"^(hi|hello|dear)\b", re.IGNORECASE)


def _is_footer(line: str) -> bool:
    return bool(_EMAIL_RE.search(line)) or line.lower().startswith(_FOOTER_PREFIXES)


def _is_generic(line: str) -> bool:
    return line.lower().strip(" :.-|·>") in _GENERIC_LINES or _is_footer(line)


def _cut(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    return value[:FIELD_MAX].strip() or None


class _AlertHTMLParser(HTMLParser):
    """Turn alert HTML into a stream of text lines and job-link markers.

    Tokens are ``("text", line)`` and ``("link", job_id, anchor_text)``. Text
    inside script, style, head, title, template and noscript is dropped; block
    tags and ``br`` end a line. A link whose ``href`` is not a LinkedIn job link
    is plain text. The parser keys on links only, never on class names.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tokens: list[tuple] = []
        self._skip = 0
        self._in_head = False
        self._line: list[str] = []
        self._anchor_id: Optional[str] = None
        self._anchor_lines: list[str] = []

    # -- helpers ---------------------------------------------------------

    def _flush(self) -> None:
        text = _clean("".join(self._line))
        self._line = []
        if not text:
            return
        if self._anchor_id is not None:
            self._anchor_lines.append(text)
        else:
            self.tokens.append(("text", text))

    def _close_anchor(self) -> None:
        if self._anchor_id is None:
            return
        self._flush()
        lines = self._anchor_lines
        self.tokens.append(("link", self._anchor_id, lines[0] if lines else ""))
        for line in lines[1:]:
            self.tokens.append(("text", line))
        self._anchor_id = None
        self._anchor_lines = []

    def finish(self) -> None:
        self._close_anchor()
        self._flush()

    # -- parser callbacks ------------------------------------------------

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "body":
            self._in_head = False
        elif tag == "head":
            self._in_head = True
            return
        if tag in _SKIP_TAGS:
            self._skip += 1
            return
        if self._skip or self._in_head:
            return
        if tag == "a":
            self._close_anchor()
            href = next((value for name, value in attrs if name == "href"), None)
            job_id = job_id_from_link(href)
            if job_id is not None:
                self._flush()
                self._anchor_id = job_id
                self._anchor_lines = []
        elif tag in _BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag == "head":
            self._in_head = False
            return
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip or self._in_head:
            return
        if tag == "a":
            self._close_anchor()
        elif tag in _BLOCK_TAGS:
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip or self._in_head:
            return
        self._line.append(data)


@dataclass
class _Group:
    """The text found around one job id."""

    title: Optional[str] = None
    lines: list[str] = field(default_factory=list)


def _company_location(lines: list[str]) -> tuple[Optional[str], Optional[str]]:
    """Company and location from the (up to two) lines after a title.

    ``Company · Location`` on one line is split; otherwise the first line is the
    company and the second the location.
    """
    if not lines:
        return None, None
    first = lines[0]
    if "·" in first:
        parts = [part.strip() for part in first.split("·") if part.strip()]
        return (
            parts[0] if parts else None,
            parts[1] if len(parts) > 1 else None,
        )
    return first, lines[1] if len(lines) > 1 else None


def _finish(groups: dict[str, _Group]) -> ParseResult:
    postings: list[AlertPosting] = []
    untitled = 0
    for job_id, group in groups.items():
        title = _cut(group.title)
        if title is None:
            untitled += 1
            continue
        if len(postings) >= MAX_POSTINGS_PER_MESSAGE:
            continue
        company, location = _company_location(group.lines)
        postings.append(
            AlertPosting(
                external_job_id=job_id,
                canonical_url=canonical_job_url(job_id),
                title=title,
                company=_cut(company),
                location=_cut(location),
            )
        )
    return ParseResult(postings=postings, untitled=untitled)


def _parse_html(html: str) -> ParseResult:
    parser = _AlertHTMLParser()
    try:
        parser.feed(html[:MAX_BODY_CHARS])
        parser.close()
    except Exception:
        # Keep whatever was read before the parser gave up.
        pass
    parser.finish()

    groups: dict[str, _Group] = {}
    current: Optional[str] = None
    for token in parser.tokens:
        if token[0] == "link":
            _, job_id, text = token
            usable = text if text and not _is_generic(text) else None
            group = groups.get(job_id)
            if group is None:
                groups[job_id] = _Group(title=usable)
                current = job_id
            else:
                if group.title is None and usable is not None:
                    group.title = usable
                if job_id != current:
                    # A repeat of an earlier posting's link starts no new group.
                    current = None
        elif _is_footer(token[1]):
            # Whatever follows a footer line is not about the last posting.
            current = None
        elif current is not None:
            group = groups[current]
            if (
                group.title is not None
                and len(group.lines) < 2
                and not _is_generic(token[1])
                and token[1].lower() != group.title.lower()
            ):
                group.lines.append(token[1])
    return _finish(groups)


def _parse_text(text: str) -> ParseResult:
    text = text[:MAX_BODY_CHARS].replace("\r\n", "\n").replace("\r", "\n")
    groups: dict[str, _Group] = {}
    pending: list[str] = []
    for paragraph in re.split(r"\n[ \t]*\n", text):
        ids: list[str] = []
        lines: list[str] = []
        footer = False
        for raw in paragraph.split("\n"):
            line = _clean(_URL_RE.sub(" ", raw))
            if line and _is_footer(line):
                # The rest of a footer paragraph is recipient text, links included.
                footer = True
                break
            for match in _URL_RE.finditer(raw):
                job_id = job_id_from_link(match.group(0).rstrip(".,;:!?)]}>'\""))
                if job_id is not None and job_id not in ids:
                    ids.append(job_id)
            if line and not _is_generic(line):
                lines.append(line)
        # A paragraph that opens with a greeting is recipient text: none of its
        # lines is a title, whether or not it also holds a job link.
        greeting = bool(lines) and _GREETING_RE.match(lines[0]) is not None
        if not ids:
            pending = [] if footer or greeting else lines
            continue
        use = [] if greeting else (lines or pending)
        pending = []
        for index, job_id in enumerate(ids):
            group = groups.get(job_id)
            if group is None:
                group = groups[job_id] = _Group()
            if index == 0 and use and group.title is None:
                group.title = use[0]
                group.lines = use[1:3]
    return _finish(groups)


def parse_job_alert(html: Optional[str], text: Optional[str]) -> ParseResult:
    """Parse one alert message: its postings and the count of titleless links.

    The HTML part is used when it holds a job link with a title; otherwise the
    text part is. Each body is cut to :data:`MAX_BODY_CHARS` first. A job id
    appears once. Title, company and location are the text around the link,
    best effort; an id with no recoverable title is counted, not returned.
    """
    result = ParseResult()
    if isinstance(html, str) and html:
        result = _parse_html(html)
        if result.postings:
            return result
    if isinstance(text, str) and text:
        from_text = _parse_text(text)
        if from_text.postings:
            return from_text
        return ParseResult(untitled=max(result.untitled, from_text.untitled))
    return result


# ---------------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------------


class AlertMailbox(Protocol):
    """The two read-only Gmail calls the check makes."""

    def list_message_ids(self, query: str, max_results: int) -> list[str]: ...

    def get_message(self, message_id: str) -> "gmail_client.GmailMessageContent": ...


class GmailAlertMailbox:
    """The real mailbox: the read-only functions of ``app.gmail_client``."""

    def list_message_ids(self, query: str, max_results: int) -> list[str]:
        return gmail_client.list_message_ids(query, max_results)

    def get_message(self, message_id: str) -> "gmail_client.GmailMessageContent":
        return gmail_client.get_message_content(message_id)


def ensure_gmail_ready() -> None:
    """Raise unless Gmail is configured and connected with a read-only token.

    Raises :class:`~app.gmail_client.GmailNotConfiguredError` (with ``missing``)
    or :class:`~app.gmail_client.GmailNotConnectedError`. Makes no Gmail call.
    """
    gmail_client._require_configured()
    if not gmail_client.get_status()["connected"]:
        raise gmail_client.GmailNotConnectedError("Gmail is not connected")


def check_job_alerts(
    db: Session,
    *,
    fetch: Optional[AlertMailbox] = None,
    now: Optional[datetime] = None,
) -> DiscoveryRun:
    """Read the job-alert emails and file their postings; return the run.

    ``fetch`` is the mailbox (default :class:`GmailAlertMailbox`). Gmail must be
    configured and connected, checked before any run row exists. A message is
    marked processed, in the same transaction as the captures, unless one of its
    postings came back ``over_limit``; a Gmail failure gives a ``failed`` run
    with no captures and no processed messages. Raises
    :class:`~app.discovery.DiscoveryRunInProgress` while another run is
    ``running``.
    """
    ensure_gmail_ready()
    mailbox: AlertMailbox = fetch if fetch is not None else GmailAlertMailbox()
    read_ids: list[str] = []
    owners: list[str] = []
    untitled = 0

    def collect() -> list[IntakePosting]:
        nonlocal untitled

        done = {row[0] for row in db.query(ProcessedAlertMessage.gmail_message_id)}
        wanted: list[str] = []
        for message_id in mailbox.list_message_ids(build_query(), MAX_LISTED_IDS):
            if (
                not isinstance(message_id, str)
                or not message_id
                or len(message_id) > MAX_MESSAGE_ID_CHARS
                or message_id in done
                or message_id in wanted
            ):
                continue
            wanted.append(message_id)
            if len(wanted) >= MAX_MESSAGES_PER_CHECK:
                break

        items: list[IntakePosting] = []
        for message_id in wanted:
            content = mailbox.get_message(message_id)
            if not sender_allowed(content.from_header):
                read_ids.append(message_id)
                continue
            try:
                parsed = parse_job_alert(content.html, content.text)
            except Exception:
                # Left unprocessed so it is read again once the parser is fixed.
                logger.warning("a job-alert message could not be parsed")
                continue
            read_ids.append(message_id)
            untitled += parsed.untitled
            for posting in parsed.postings:
                owners.append(message_id)
                items.append(
                    IntakePosting(
                        posting=NormalizedPosting(
                            provider=PROVIDER,
                            external_job_id=posting.external_job_id,
                            title=posting.title,
                            company_name=posting.company,
                            location=posting.location,
                            remote=None,
                            url=posting.canonical_url,
                            canonical_url=posting.canonical_url,
                            description_text="",
                            posted_at=None,
                        ),
                        diagnostics={"gmail_message_id": message_id},
                    )
                )
        logger.info(
            "job-alert check read %d messages and found %d postings",
            len(read_ids),
            len(items),
        )
        return items

    def on_filed(outcomes: list[str]) -> None:
        blocked = {
            owners[index] for index, outcome in enumerate(outcomes) if outcome == "over_limit"
        }
        stamp = now if now is not None else datetime.now(timezone.utc)
        for message_id in read_ids:
            if message_id not in blocked:
                db.merge(ProcessedAlertMessage(gmail_message_id=message_id, processed_at=stamp))

    return run_intake(
        db,
        trigger=TRIGGER,
        capture_method=CAPTURE_METHOD,
        label=LABEL,
        collect=collect,
        on_filed=on_filed,
        result_extra=lambda: {"skipped": untitled},
        now=now,
    )
