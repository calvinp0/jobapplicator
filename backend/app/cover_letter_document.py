"""The cover letter as a file to attach: Word, and PDF through LibreOffice.

The stored draft is the text the user edits. The letterhead comes from the
resume the letter goes with, so the two look like one application; the date,
the company and the "Re:" line are added here and are never model output.
"""

from __future__ import annotations

import json
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from . import resume_docx_renderer as resume
from .docx_links import linkify_docx
from .models import Application, ClaudeRun, ResumeVersion
from .resume_pdf import pdf_enabled, render_pdf

BODY_PT = 11
MARGIN_INCHES = 0.9
CONTACT_PT = 9.5
_CLOSING = re.compile(r"^(yours |kind |best |warm )?(sincerely|regards|faithfully|truly)\b", re.IGNORECASE)
_EMPHASIS = re.compile(r"(\*\*|__)(.+?)\1")


class NoPdf(RuntimeError):
    """LibreOffice is missing, off, or could not convert the letter."""


def letterhead(db: Session, application: Application) -> dict[str, Any]:
    """Name and contact lines as on the application's resume."""
    version = db.get(ResumeVersion, application.resume_version_id or "")
    if version is None:
        return {}
    run = db.get(ClaudeRun, version.claude_run_id) if version.claude_run_id else None
    if run is not None and run.run_dir:
        path = Path(run.run_dir) / "output" / resume.TAILORED_RESUME_JSON_FILENAME
        try:
            header = json.loads(path.read_text(encoding="utf-8")).get("header")
        except (OSError, ValueError, AttributeError):
            header = None
        if isinstance(header, dict) and header.get("name"):
            return header
    first = next((ln for ln in (version.content_markdown or "").splitlines() if ln.strip()), "")
    return {"name": first[2:].strip()} if first.startswith("# ") else {}


def paragraphs(text: str) -> list[str]:
    """The letter's paragraphs, without Markdown emphasis."""
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip())
    return [_EMPHASIS.sub(r"\2", "\n".join(ln.strip() for ln in b.splitlines())) for b in blocks if b.strip()]


def _long_date(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def write_docx(
    path: Path, text: str, header: dict[str, Any], *, title: str, company: Optional[str], day: date
) -> None:
    from docx import Document  # type: ignore[import-not-found]
    from docx.shared import Inches, Pt  # type: ignore[import-not-found]

    document = Document()
    resume._apply_document_style(document)
    for section in document.sections:
        section.left_margin = section.right_margin = Inches(MARGIN_INCHES)
        section.top_margin = section.bottom_margin = Inches(0.8)

    name = str(header.get("name") or "").strip()
    contact = "  •  ".join(str(c).strip() for c in header.get("contact_items") or [] if str(c).strip())
    if name:
        resume._add_centered_paragraph(
            document, name, size_pt=resume.NAME_FONT_PT, bold=True, color_hex=resume.HEADING_COLOR_HEX
        )
    for line in (contact, str(header.get("subtitle") or "").strip()):
        if line:
            resume._add_centered_paragraph(document, line, size_pt=CONTACT_PT)
    if name or contact:
        resume._add_bottom_border(document.paragraphs[-1])

    def add(content: str, *, bold: bool = False, before: float = 0, after: float = 9) -> None:
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.space_before = Pt(before)
        paragraph.paragraph_format.space_after = Pt(after)
        run = paragraph.add_run(content)
        run.font.size = Pt(BODY_PT)
        run.bold = bold

    add(_long_date(day), before=14, after=12)
    if company:
        add(company, after=12)
    add(f"Re: {title}", bold=True, after=12)
    for block in paragraphs(text):
        # Room for a signature above the typed name.
        add(block, after=16 if _CLOSING.match(block) and "\n" not in block else 9)
    document.core_properties.author = name
    document.core_properties.title = f"Cover letter: {title}"
    document.save(str(path))


def build(db: Session, application: Application, kind: str, *, day: Optional[date] = None) -> tuple[bytes, str]:
    """The letter as ``docx`` or ``pdf``, and a file name to save it under."""
    draft, job = application.cover_letter, application.job
    header = letterhead(db, application)
    words = [str(header.get("name") or ""), "Cover Letter", job.company or ""]
    stem = " ".join(re.sub(r"[^\w .-]", "", w).strip() for w in words if w.strip())
    with tempfile.TemporaryDirectory(prefix="jobapply-letter-") as folder:
        path = Path(folder) / "letter.docx"
        write_docx(
            path, draft.letter_markdown, header, title=job.title, company=job.company, day=day or date.today()
        )
        linkify_docx(path)
        if kind == "pdf":
            pdf = render_pdf(path) if pdf_enabled() else None
            if pdf is None:
                raise NoPdf
            path = pdf
        return path.read_bytes(), f"{stem}.{kind}"
