"""The PDF of a tailored resume: made from the DOCX, offered for download."""

from __future__ import annotations

import os
from pathlib import Path

from docx import Document

from app import resume_export, resume_pdf


def _docx(output: Path) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    document = Document()
    document.add_paragraph("Sam Example  |  github.com/example")
    path = output / resume_pdf.RESUME_DOCX_NAME
    document.save(str(path))
    return path


def _fake_convert(calls: list[Path]):
    def render(docx_path: Path):
        calls.append(docx_path)
        pdf = docx_path.with_suffix(".pdf")
        pdf.write_bytes(b"%PDF-1.4 fake")
        return pdf

    return render


def test_the_pdf_is_made_once_and_remade_when_the_docx_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("JOBAPPLY_RESUME_PDF", "on")
    calls: list[Path] = []
    monkeypatch.setattr(resume_pdf, "render_pdf", _fake_convert(calls))
    output = tmp_path / "output"
    assert resume_pdf.ensure_resume_pdf(output) is None  # no DOCX yet

    docx = _docx(output)
    pdf = resume_pdf.ensure_resume_pdf(output)
    assert pdf == output / resume_pdf.RESUME_PDF_NAME and len(calls) == 1
    # The address was made clickable before converting.
    assert "w:hyperlink" in Document(str(docx)).element.xml

    assert resume_pdf.ensure_resume_pdf(output) == pdf and len(calls) == 1  # kept
    later = pdf.stat().st_mtime + 10
    os.utime(docx, (later, later))
    resume_pdf.ensure_resume_pdf(output)
    assert len(calls) == 2  # the DOCX is newer
    resume_pdf.ensure_resume_pdf(output, refresh=True)
    assert len(calls) == 3


def test_no_pdf_when_off_or_without_libreoffice(tmp_path, monkeypatch):
    output = tmp_path / "output"
    _docx(output)
    monkeypatch.setenv("JOBAPPLY_RESUME_PDF", "off")
    assert resume_pdf.ensure_resume_pdf(output) is None
    monkeypatch.setenv("JOBAPPLY_RESUME_PDF", "on")
    monkeypatch.setattr(resume_pdf, "find_soffice", lambda: None)
    assert resume_pdf.ensure_resume_pdf(output) is None


def test_the_pdf_is_exported_under_the_resumes_own_name(tmp_path):
    run_dir = tmp_path / "run"
    _docx(run_dir / "output")
    (run_dir / "output" / "tailored_resume.pdf").write_bytes(b"%PDF-1.4 fake")
    result = resume_export.export_run(
        run_dir,
        tmp_path / "exports",
        candidate_name="Sam Example",
        company="Acme",
        job_title="Engineer",
        created_at="2026-12-15T10:00:00",
        run_id="abcdef12",
        job_ref="JR1",
    )
    names = sorted(f.name for f in result.files)
    assert names == ["Sam_Example_Resume.docx", "Sam_Example_Resume.pdf"]
    assert "JR1" in result.export_dir.name  # the folder says which job
    assert resume_export.media_type_for("tailored_resume.pdf") == "application/pdf"
    assert resume_export.download_filename_for(
        "tailored_resume.pdf", "Sam Example", "Acme", "Engineer", "2026-12-15T10:00:00", "abcdef12"
    ).endswith(".pdf")
