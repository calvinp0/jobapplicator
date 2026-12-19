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
from .docx_pages import find_soffice

RESUME_DOCX_NAME = "tailored_resume.docx"
RESUME_PDF_NAME = "tailored_resume.pdf"
PDF_TIMEOUT_SECONDS = 120


def pdf_enabled() -> bool:
    return os.environ.get("JOBAPPLY_RESUME_PDF", "").strip().lower() not in ("0", "off", "false")


def render_pdf(docx_path: Path) -> Optional[Path]:
    """A PDF of ``docx_path`` beside it, or ``None`` without LibreOffice."""
    soffice = find_soffice()
    if soffice is None:
        return None
    profile_dir = tempfile.mkdtemp(prefix="jobapply-soffice-")
    try:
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
    """``output_dir/tailored_resume.pdf``, made from the DOCX when needed.

    The addresses in the DOCX are made clickable first, so the PDF's links
    work. An existing PDF at least as new as the DOCX is kept unless
    ``refresh``. Returns ``None`` when there is no DOCX, the step is off, or
    LibreOffice is missing or fails; never raises.
    """
    docx = Path(output_dir) / RESUME_DOCX_NAME
    pdf = Path(output_dir) / RESUME_PDF_NAME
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
