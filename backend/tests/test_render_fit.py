"""The renderer tightens the layout, one step at a time, until a resume fits."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from app import docx_pages
from app.resume_docx_renderer import LAYOUTS, render_resume_to_fit

PAYLOAD = {
    "header": {"name": "Test Person", "contact_items": ["a@example.com"]},
    "sections": [
        {"type": "summary", "heading": "Summary", "paragraphs": ["Writes software."]},
        {
            "type": "experience",
            "heading": "Experience",
            "entries": [
                {
                    "title": "Engineer",
                    "organization": "Example Co",
                    "dates": "2020 – 2024",
                    "bullets": ["Built a thing.", "Ran a thing."],
                }
            ],
        },
    ],
}


def _fake_counter(pages_by_call):
    calls = iter(pages_by_call)
    return lambda _path: next(calls)


def _document_xml(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        return archive.read("word/styles.xml").decode("utf-8")


def test_a_resume_that_fits_keeps_the_normal_layout(tmp_path, monkeypatch):
    monkeypatch.setattr(docx_pages, "count_docx_pages", _fake_counter([1]))
    result = render_resume_to_fit(PAYLOAD, tmp_path / "r.docx", 1)
    assert result.layout_level == 0
    assert result.pages == 1


def test_an_overflowing_resume_steps_until_it_fits(tmp_path, monkeypatch):
    monkeypatch.setattr(docx_pages, "count_docx_pages", _fake_counter([2, 2, 1]))
    result = render_resume_to_fit(PAYLOAD, tmp_path / "r.docx", 1)
    assert result.layout_level == 2
    assert result.pages == 1
    # Single line spacing replaces the template's 1.15 from step 1 on.
    assert 'w:line="240"' in _document_xml(tmp_path / "r.docx")


def test_the_floor_layout_is_kept_when_still_too_long(tmp_path, monkeypatch):
    monkeypatch.setattr(
        docx_pages, "count_docx_pages", _fake_counter([3] * len(LAYOUTS))
    )
    result = render_resume_to_fit(PAYLOAD, tmp_path / "r.docx", 1)
    assert result.layout_level == len(LAYOUTS) - 1
    assert result.pages == 3


def test_without_a_page_count_the_normal_layout_stays(tmp_path, monkeypatch):
    monkeypatch.setattr(docx_pages, "count_docx_pages", lambda _path: None)
    result = render_resume_to_fit(PAYLOAD, tmp_path / "r.docx", 1)
    assert result.layout_level == 0
    assert result.pages is None


@pytest.mark.parametrize("layout", LAYOUTS)
def test_no_layout_goes_below_the_readability_floor(layout):
    assert layout.body_pt >= 9.5
    assert layout.margin_inches >= 0.5
