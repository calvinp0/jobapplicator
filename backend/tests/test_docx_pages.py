from __future__ import annotations

import json
from pathlib import Path

from app import docx_pages
from app.quality_gate import evaluate


def _resume() -> dict:
    return {
        "sections": [
            {"type": "summary", "heading": "Summary", "text": "Builds software."}
        ]
    }


def test_count_pdf_pages_counts_page_objects_not_the_page_tree():
    pdf = (
        b"1 0 obj << /Type /Pages /Kids [2 0 R 3 0 R] >> endobj "
        b"2 0 obj << /Type /Page >> endobj 3 0 obj <</Type/Page>> endobj"
    )
    assert docx_pages.count_pdf_pages(pdf) == 2
    assert docx_pages.count_pdf_pages(b"no pages here") is None


def test_measurement_is_off_in_tests_and_returns_none(tmp_path: Path):
    docx = tmp_path / "tailored_resume.docx"
    docx.write_bytes(b"not a real docx")
    assert docx_pages.measurement_enabled() is False
    assert docx_pages.count_docx_pages(docx) is None


def test_cached_count_is_used_without_rendering(tmp_path: Path, monkeypatch):
    monkeypatch.setenv(docx_pages.MEASURE_PAGES_ENV, "on")
    monkeypatch.setattr(docx_pages, "find_soffice", lambda: None)
    docx = tmp_path / "tailored_resume.docx"
    docx.write_bytes(b"not a real docx")
    stat = docx.stat()
    cache = tmp_path / "tailored_resume.docx.pages.json"
    cache.write_text(
        json.dumps({"size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "pages": 3})
    )
    assert docx_pages.count_docx_pages(docx) == 3

    # A changed file invalidates the cache; with no LibreOffice the answer is unknown.
    docx.write_bytes(b"a different file, longer than before")
    assert docx_pages.count_docx_pages(docx) is None


def test_missing_libreoffice_returns_none(tmp_path: Path, monkeypatch):
    monkeypatch.setenv(docx_pages.MEASURE_PAGES_ENV, "on")
    monkeypatch.setattr(docx_pages, "find_soffice", lambda: None)
    docx = tmp_path / "tailored_resume.docx"
    docx.write_bytes(b"not a real docx")
    assert docx_pages.count_docx_pages(docx) is None


def test_measured_three_pages_blocks_even_when_the_estimate_is_short():
    report = evaluate(_resume(), measured_pages=3)
    assert report.measured_pages == 3
    assert report.blocking
    assert [f.code for f in report.findings] == ["over_page_limit"]
    assert "3 pages" in report.findings[0].message
    assert report.to_dict()["measured_pages"] == 3


def test_measured_two_pages_passes():
    report = evaluate(_resume(), measured_pages=2)
    assert not report.blocking
    assert report.findings == ()
