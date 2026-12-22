"""Count the real pages of a DOCX by rendering it with LibreOffice.

The quality gate's line-count estimate was wrong by about a tenth of a page
in practice: drafts it put at 1.8 to 1.96 pages rendered at three. When
LibreOffice is installed, the gate asks it for the true page count instead.

The count is cached beside the DOCX (``<name>.pages.json``), keyed by the
file's size and modification time, because a conversion takes a few seconds
and the gate is evaluated on every page load.

``JOBAPPLY_MEASURE_PAGES=off`` switches measurement off. ``JOBAPPLY_SOFFICE``
names the LibreOffice binary when it is not on ``PATH``. Every failure
returns ``None`` so the caller falls back to the estimate.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

MEASURE_PAGES_ENV = "JOBAPPLY_MEASURE_PAGES"
SOFFICE_ENV = "JOBAPPLY_SOFFICE"
CONVERT_TIMEOUT_SECONDS = 90

# A page object in a PDF is "/Type /Page"; the page tree node is "/Type /Pages".
_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page(?![s\w])")


def measurement_enabled() -> bool:
    return os.environ.get(MEASURE_PAGES_ENV, "").strip().lower() not in {
        "off",
        "0",
        "false",
        "no",
    }


# LibreOffice takes a few hundred MB while it runs, so one at a time.
SOFFICE_LOCK = threading.Lock()


def find_soffice() -> Optional[str]:
    configured = os.environ.get(SOFFICE_ENV, "").strip()
    if configured:
        return configured if shutil.which(configured) else None
    return shutil.which("soffice") or shutil.which("libreoffice")


def count_pdf_pages(pdf_bytes: bytes) -> Optional[int]:
    count = len(_PDF_PAGE_RE.findall(pdf_bytes))
    return count or None


def _cache_path(docx_path: Path) -> Path:
    return docx_path.with_name(docx_path.name + ".pages.json")


def _fingerprint(docx_path: Path) -> dict[str, int]:
    stat = docx_path.stat()
    return {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _read_cache(docx_path: Path, fingerprint: dict[str, int]) -> Optional[int]:
    try:
        cached = json.loads(_cache_path(docx_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(cached, dict):
        return None
    if cached.get("size") != fingerprint["size"]:
        return None
    if cached.get("mtime_ns") != fingerprint["mtime_ns"]:
        return None
    pages = cached.get("pages")
    return pages if isinstance(pages, int) and pages > 0 else None


def _write_cache(docx_path: Path, fingerprint: dict[str, int], pages: int) -> None:
    try:
        _cache_path(docx_path).write_text(
            json.dumps({**fingerprint, "pages": pages}), encoding="utf-8"
        )
    except OSError:
        logger.debug("could not cache the page count for %s", docx_path)


def count_docx_pages(docx_path: Path) -> Optional[int]:
    """Return the rendered page count of ``docx_path``, or ``None`` if unknown."""
    docx_path = Path(docx_path)
    if not measurement_enabled() or not docx_path.is_file():
        return None
    try:
        fingerprint = _fingerprint(docx_path)
    except OSError:
        return None
    cached = _read_cache(docx_path, fingerprint)
    if cached is not None:
        return cached
    soffice = find_soffice()
    if soffice is None:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="jobapply-pages-") as tmp:
            tmp_dir = Path(tmp)
            # A private profile, so a LibreOffice window the user has open
            # does not swallow the conversion.
            profile = (tmp_dir / "profile").as_uri()
            with SOFFICE_LOCK:
                subprocess.run(
                    [
                        soffice,
                        f"-env:UserInstallation={profile}",
                        "--headless",
                        "--convert-to",
                        "pdf",
                        "--outdir",
                        str(tmp_dir),
                        str(docx_path),
                    ],
                    check=True,
                    capture_output=True,
                    timeout=CONVERT_TIMEOUT_SECONDS,
                )
            pdf_path = tmp_dir / (docx_path.stem + ".pdf")
            pages = count_pdf_pages(pdf_path.read_bytes())
    except (OSError, subprocess.SubprocessError):
        logger.warning("could not render %s to count its pages", docx_path)
        return None
    if pages is not None:
        _write_cache(docx_path, fingerprint, pages)
    return pages
