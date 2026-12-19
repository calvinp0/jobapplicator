"""Turn the web addresses and email addresses in a Word file into links.

The resume renderer writes them as plain text. A reader of the PDF expects to
click them, and expects a link to look like one, so each becomes a hyperlink
in the usual link blue. The text itself is not changed.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

LINK_COLOUR = "0563C1"

_EMAIL = r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
_WEB = (
    r"(?:https?://)?(?:[a-z0-9-]+\.)+"
    r"(?:com|org|net|io|dev|ai|edu|gov|app|me|co|au|il)\b(?:/[^\s•|,;()<>]*)?"
)
_LINK_RE = re.compile(f"(?P<email>{_EMAIL})|(?P<web>{_WEB})", re.IGNORECASE)


def _target(match: re.Match, text: str) -> str:
    if match.group("email"):
        return f"mailto:{text}"
    return text if re.match(r"https?://", text, re.IGNORECASE) else f"https://{text}"


def _pieces(text: str) -> list[tuple[str, str | None]]:
    pieces: list[tuple[str, str | None]] = []
    position = 0
    for match in _LINK_RE.finditer(text):
        found = match.group(0).rstrip(".,;:")
        if not found:
            continue
        if match.start() > position:
            pieces.append((text[position : match.start()], None))
        pieces.append((found, _target(match, found)))
        position = match.start() + len(found)
    if position < len(text):
        pieces.append((text[position:], None))
    return pieces


def _plain(run_element) -> bool:
    """True when the run holds one piece of text and nothing else (no tab or break)."""
    kinds = [child.tag for child in run_element if child.tag != qn("w:rPr")]
    return kinds == [qn("w:t")]


def _copy_with_text(run_element, text: str, *, link: bool):
    new = copy.deepcopy(run_element)
    node = new.find(qn("w:t"))
    node.text = text
    node.set(qn("xml:space"), "preserve")
    if link:
        properties = new.find(qn("w:rPr"))
        if properties is None:
            properties = OxmlElement("w:rPr")
            new.insert(0, properties)
        for old in properties.findall(qn("w:color")):
            properties.remove(old)
        colour = OxmlElement("w:color")
        colour.set(qn("w:val"), LINK_COLOUR)
        properties.append(colour)
    return new


def _paragraphs(document):
    yield from document.paragraphs
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs


def linkify_docx(path: Path) -> int:
    """Make the addresses in ``path`` clickable, in place. Returns how many."""
    document = Document(str(path))
    made = 0
    for paragraph in _paragraphs(document):
        # ``paragraph.runs`` leaves out runs already inside a hyperlink.
        for run in list(paragraph.runs):
            element = run._r
            if not _plain(element):
                continue
            pieces = _pieces(run.text)
            if not any(url for _, url in pieces):
                continue
            after = element
            for text, url in pieces:
                node = _copy_with_text(element, text, link=url is not None)
                if url is not None:
                    link = OxmlElement("w:hyperlink")
                    link.set(
                        qn("r:id"),
                        document.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True),
                    )
                    link.append(node)
                    node = link
                    made += 1
                after.addnext(node)
                after = node
            element.getparent().remove(element)
    if made:
        document.save(str(path))
    return made
