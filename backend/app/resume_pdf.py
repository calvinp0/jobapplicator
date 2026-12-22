"""The PDF of a tailored resume.

The PDF is the file that gets sent to an employer; the DOCX beside it is for
editing. LibreOffice converts one into the other, so the PDF is the layout
the page count was measured on. Without LibreOffice there is no PDF and
nothing else fails.

``JOBAPPLY_RESUME_PDF=off`` turns the step off (the test suite sets it, so
tests do not start LibreOffice for every run).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from .docx_links import linkify_docx
from .docx_pages import SOFFICE_LOCK, find_soffice

RESUME_DOCX_NAME = "tailored_resume.docx"
RESUME_PDF_NAME = "tailored_resume.pdf"
# Written by "Apply my review": the draft with your choices in it.
APPLIED_DOCX_NAME = "applied_resume.docx"
PDF_TIMEOUT_SECONDS = 120


def pdf_enabled() -> bool:
    return os.environ.get("JOBAPPLY_RESUME_PDF", "").strip().lower() not in ("0", "off", "false")


def final_resume_docx(output_dir: Path) -> Path:
    """The DOCX to send: the reviewed resume once a review was applied, else
    the draft. "Apply my review" removes a reviewed file it could not rebuild,
    so an existing one is never out of date."""
    applied = Path(output_dir) / APPLIED_DOCX_NAME
    return applied if applied.is_file() else Path(output_dir) / RESUME_DOCX_NAME


def render_pdf(docx_path: Path) -> Optional[Path]:
    """A PDF of ``docx_path`` beside it, or ``None`` without LibreOffice."""
    soffice = find_soffice()
    if soffice is None:
        return None
    profile_dir = tempfile.mkdtemp(prefix="jobapply-soffice-")
    try:
        with SOFFICE_LOCK:
            subprocess.run(
                [
                    soffice,
                    f"-env:UserInstallation=file://{profile_dir}",
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    str(docx_path.parent),
                    str(docx_path),
                ],
                check=True,
                capture_output=True,
                timeout=PDF_TIMEOUT_SECONDS,
            )
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)
    pdf = docx_path.with_suffix(".pdf")
    return pdf if pdf.is_file() else None


def ensure_resume_pdf(output_dir: Path, *, refresh: bool = False) -> Optional[Path]:
    """The PDF of :func:`final_resume_docx`, made from the DOCX when needed.

    The addresses in the DOCX are made clickable first, so the PDF's links
    work. An existing PDF at least as new as the DOCX is kept unless
    ``refresh``. Returns ``None`` when there is no DOCX, the step is off, or
    LibreOffice is missing or fails; never raises.
    """
    docx = final_resume_docx(output_dir)
    pdf = docx.with_suffix(".pdf")
    if not docx.is_file():
        return None
    try:
        if not refresh and pdf.is_file() and pdf.stat().st_mtime >= docx.stat().st_mtime:
            return pdf
        if not pdf_enabled():
            return None
        try:
            linkify_docx(docx)
        except Exception:  # a DOCX whose links cannot be made still converts
            pass
        return render_pdf(docx)
    except OSError:
        return None
