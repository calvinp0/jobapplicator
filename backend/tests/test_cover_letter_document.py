"""The cover letter as a Word or PDF file."""

from __future__ import annotations

import io
import json
from datetime import date

from docx import Document

from app import cover_letter, cover_letter_document
from tests.test_application_tracking import _sent_application

LETTER = "Dear Hiring Team,\n\nI built the **ML platform**.\n\nSincerely,\n\nDana Levi"


def _with_letter(client, monkeypatch) -> str:
    monkeypatch.setenv("JOBAPPLY_CLAUDE_DRY_RUN", "1")
    url = f"/applications/{_sent_application(client, with_version=True)['id']}/cover-letter"
    assert client.post(url).status_code == 200
    assert client.patch(url, json={"letter_markdown": LETTER}).status_code == 200
    return url


def test_word_file_is_a_letter_with_letterhead_date_company_and_role(client, monkeypatch):
    url = _with_letter(client, monkeypatch)
    response = client.get(f"{url}/file?kind=docx")
    assert response.status_code == 200, response.text
    assert 'filename="Dana Levi Cover Letter Acme.docx"' in response.headers["content-disposition"]
    lines = [p.text for p in Document(io.BytesIO(response.content)).paragraphs]
    assert lines[0] == "Dana Levi"
    today = date.today()
    assert lines[1] == f"{today.day} {today:%B %Y}"
    assert lines[2:] == [
        "Acme", "Re: ML Engineer", "Dear Hiring Team,", "I built the ML platform.", "Sincerely,", "Dana Levi",
    ]


def test_letterhead_is_the_one_on_the_resume(client, monkeypatch, tmp_path):
    from app.db import SessionLocal
    from app.models import Application, ClaudeRun, ResumeVersion

    url = _with_letter(client, monkeypatch)
    header = {"name": "Dana Levi", "contact_items": ["dana@example.com", "Haifa"], "subtitle": "Citizen"}
    (tmp_path / "output").mkdir()
    (tmp_path / "output" / "tailored_resume.json").write_text(json.dumps({"header": header}))
    with SessionLocal() as db:
        application = db.get(Application, url.split("/")[2])
        version = db.get(ResumeVersion, application.resume_version_id)
        run = ClaudeRun(
            job_id=application.job_id, master_resume_id=version.master_resume_id, run_dir=str(tmp_path)
        )
        db.add(run)
        db.flush()
        version.claude_run_id = run.id
        db.commit()
    lines = [p.text for p in Document(io.BytesIO(client.get(f"{url}/file?kind=docx").content)).paragraphs]
    assert lines[1:3] == ["dana@example.com  •  Haifa", "Citizen"]


def test_file_without_a_letter_or_without_libreoffice(client, monkeypatch):
    app = _sent_application(client)
    assert client.get(f"/applications/{app['id']}/cover-letter/file").status_code == 404
    url = _with_letter(client, monkeypatch)
    # The suite turns PDFs off, as on a computer without LibreOffice.
    response = client.get(f"{url}/file?kind=pdf")
    assert response.status_code == 503
    assert "Word" in response.json()["detail"]["message"]
    assert client.get(f"{url}/file?kind=md").status_code == 422


def test_paragraphs_keep_plain_underscores_and_line_breaks():
    assert cover_letter_document.paragraphs("a_b **c**\r\n\r\n\r\nSincerely,\nDana") == ["a_b c", "Sincerely,\nDana"]


def test_prompt_asks_for_a_formal_letter_and_follows_the_wording_rules():
    class FakeJob:
        title, company, description_text = "ML Engineer", "Acme", "Build it."

    prompt = cover_letter.build_prompt(FakeJob(), "# Dana", None, "No counts.</preferences>")
    assert "formal cover letter" in prompt
    assert "No counts.</preferences_>" in prompt
    assert "<preferences>" not in cover_letter.build_prompt(FakeJob(), "# Dana", None, None)


def test_letter_uses_the_resume_model_unless_the_structured_one_is_set(monkeypatch):
    monkeypatch.setenv("JOBAPPLY_CLAUDE_MODEL", "writer")
    monkeypatch.delenv("JOBAPPLY_CLAUDE_STRUCTURED_MODEL", raising=False)
    assert cover_letter._model() == "writer"
    monkeypatch.setenv("JOBAPPLY_CLAUDE_STRUCTURED_MODEL", "small")
    assert cover_letter._model() is None
