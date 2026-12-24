"""Who can introduce you at a company (ADR-019).

Your own connections come from the ``Connections.csv`` file LinkedIn lets you
download. The app never asks LinkedIn anything: whom *they* know there is
looked up by you, in your browser, and typed in here. No name in this module
is ever put in a prompt or sent anywhere.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

from sqlalchemy.orm import Session

from .models import Contact

STATUSES = ("to_ask", "asked", "introduced", "no")
MAX_CONTACTS = 30_000
MAX_CSV_CHARS = 10_000_000

#: LinkedIn took the company and job title out of the file on 20 December 2026.
NO_COMPANIES = (
    "This file has no companies in it. LinkedIn stopped including them on 20 December 2026, so it "
    "cannot show who works where. Use the LinkedIn search on each job instead."
)


class ConnectionsFileError(ValueError):
    """The file is not LinkedIn's list of connections. The text is for the user."""


@dataclass(frozen=True)
class Connection:
    name: str
    linkedin_url: Optional[str]
    company: str
    position: str
    connected_on: Optional[date]


# ---- LinkedIn's file ----

_NEEDED = {"first name", "last name", "company", "position"}
_PROFILE = re.compile(r"^https://(?:[a-z]{2,3}\.)?linkedin\.com/in/[^\s/?#]+/?$", re.IGNORECASE)


def _connected_on(text: str) -> Optional[date]:
    for form in ("%d %b %Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return datetime.strptime(text.strip(), form).date()
        except ValueError:
            continue
    return None


def _profile_url(text: str) -> Optional[str]:
    url = text.strip()
    return url.rstrip("/")[:512] if _PROFILE.match(url) else None


def read_connections(text: str) -> list[Connection]:
    """The people in LinkedIn's ``Connections.csv``.

    The file opens with a few lines of notes; the table starts at the line
    that names its columns.
    """
    rows = csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""))
    people: list[Connection] = []
    columns: Optional[dict[str, int]] = None
    try:
        for row in rows:
            if columns is None:
                names = [cell.strip().lower() for cell in row]
                if "first name" in names and "company" not in names:
                    raise ConnectionsFileError(NO_COMPANIES)
                if _NEEDED <= set(names):
                    columns = {name: at for at, name in enumerate(names)}
                continue

            def cell(name: str) -> str:
                at = columns.get(name, -1)
                return " ".join(row[at].split()) if 0 <= at < len(row) else ""

            name = f"{cell('first name')} {cell('last name')}".strip()
            if not name:
                continue  # LinkedIn leaves a member who closed their account blank.
            people.append(
                Connection(
                    name=name[:256],
                    linkedin_url=_profile_url(cell("url")),
                    company=cell("company")[:512],
                    position=cell("position")[:512],
                    connected_on=_connected_on(cell("connected on")),
                )
            )
            if len(people) > MAX_CONTACTS:
                raise ConnectionsFileError(f"The file lists more than {MAX_CONTACTS} people.")
    except csv.Error as exc:
        raise ConnectionsFileError("The file could not be read as a CSV file.") from exc
    if columns is None:
        raise ConnectionsFileError(
            "This is not LinkedIn's list of connections. Choose the file named "
            "Connections.csv from the download."
        )
    if not people:
        raise ConnectionsFileError("The file lists no connections.")
    return people


def replace_contacts(db: Session, people: list[Connection]) -> int:
    """Put this list in place of the last one: the file is always complete."""
    db.query(Contact).delete(synchronize_session=False)
    now = datetime.now(timezone.utc)
    db.add_all(Contact(**vars(person), imported_at=now) for person in people)
    db.commit()
    return len(people)


# ---- Which connections work at a company ----

# Words that end a company's name without being part of it.
_ENDINGS = {
    "inc", "ltd", "limited", "llc", "corp", "corporation", "co", "company", "plc", "gmbh", "group", "holdings",
    "technologies", "technology", "israel", "il", "global", "international", "careers",
}
# Names an employer's people use that do not start with the employer's own.
_ALSO = {
    "aws": "amazon", "amazon web services": "amazon", "annapurna labs": "amazon",
    "google cloud": "google", "google deepmind": "google",
    "mobileye an intel company": "mobileye",
}


def employer_words(name: Optional[str]) -> tuple[str, ...]:
    """A company's name as plain words: ``("intel",)`` for "Intel Corporation"."""
    text = re.sub(r"\([^()]*\)", " ", (name or "").lower())
    words = re.sub(r"[^\w&+]+", " ", text.replace("'", "").replace(".com", " ")).split()
    while len(words) > 1 and words[-1] in _ENDINGS:
        words.pop()
    known = _ALSO.get(" ".join(words))
    return (known,) if known else tuple(words)


def same_employer(theirs: Optional[str], wanted: Optional[str]) -> Optional[str]:
    """``"yes"``, ``"maybe"`` or ``None``.

    "Maybe" is one name starting with the other: "Via Transportation" for
    "Via", but also "Unit 8200" for "Unit", so you are shown the name.
    """
    a, b = employer_words(theirs), employer_words(wanted)
    if not a or not b:
        return None
    if a == b:
        return "yes"
    short, long = sorted((a, b), key=len)
    return "maybe" if long[: len(short)] == short else None


# ---- Which of them are in your field ----

_RECRUITING = re.compile(r"\b(?:recruit\w*|talent|sourcer|sourcing|hr|human resources|people partner)\b", re.IGNORECASE)
_TECHNICAL = re.compile(
    r"\b(?:software|developer|programmer|engineer\w*|devops|sre|mlops|ml|ai|machine learning|deep learning|data|"
    r"algorithm\w*|back-?end|full-?stack|front-?end|platform|infrastructure|cloud|architect|research\w*|scientist|"
    r"r&d|cto|technical|tech lead|computer vision|nlp|python)\b",
    re.IGNORECASE,
)
_NOT_YOURS = re.compile(
    r"\b(?:sales|account|marketing|mechanical|civil|electrical|chemical|process|quality|legal|finance|procurement|"
    r"supply|facilities|hardware|vlsi|asic|analog|physical design)\b",
    re.IGNORECASE,
)


def field_of(position: str) -> str:
    """``technical`` (your field), ``recruiting`` or ``other``, from a job title."""
    if _RECRUITING.search(position):
        return "recruiting"
    if _TECHNICAL.search(position) and not _NOT_YOURS.search(position):
        return "technical"
    return "other"


_FIELD_ORDER = {"technical": 0, "recruiting": 1, "other": 2}


def contacts_at(db: Session, company: str) -> list[dict[str, Any]]:
    """Your connections at this company: sure matches first, then your field."""
    found = []
    for contact in db.query(Contact).filter(Contact.company != ""):
        match = same_employer(contact.company, company)
        if match is None:
            continue
        found.append(
            {
                "id": contact.id,
                "name": contact.name,
                "linkedin_url": contact.linkedin_url,
                "company": contact.company,
                "position": contact.position,
                "field": field_of(contact.position),
                "match": match,
            }
        )
    return sorted(found, key=lambda c: (c["match"] != "yes", _FIELD_ORDER[c["field"]], c["name"].lower()))


_MEMBER_ID = re.compile(r"[A-Za-z0-9_-]{8,128}")


def member_id_from(link: str) -> Optional[str]:
    """The one person a LinkedIn people search is limited to (``connectionOf``)."""
    try:
        parts = urlsplit(link.strip())
        host = parts.hostname or ""
    except ValueError:
        return None
    if parts.scheme != "https" or not (host == "linkedin.com" or host.endswith(".linkedin.com")):
        return None
    ids = re.findall(r'[^\[\]",\s]+', " ".join(parse_qs(parts.query).get("connectionOf", [])))
    return ids[0] if len(ids) == 1 and _MEMBER_ID.fullmatch(ids[0]) else None
