from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

from app.claude_structured import StructuredResult
from app.resume_docx_renderer import render_resume

RESUME = {
    "header": {"name": "Sam Example", "contact_items": ["sam@example.com"]},
    "metadata": {},
    "sections": [
        {
            "type": "experience",
            "heading": "WORK EXPERIENCE",
            "entries": [
                {
                    "title": "Consultant",
                    "organization": "Harbour Advisory",
                    "dates": "2017 – 2020",
                    "bullets": ["Ran integration testing."],
                }
            ],
        }
    ],
}
PROFILE = {
    "personal": {"first_name": "Sam", "email": "sam@example.com"},
    "employers": [
        {"match": "Harbour", "job_title": "Consultant", "company": "Harbour Advisory", "from": "2017-02", "to": "2020-01"}
    ],
    "answers": [{"question": "notice period", "answer": "One month"}],
}


@pytest.fixture()
def kit(client, tmp_path, monkeypatch):
    """A client with a profile, no exports, and its own folder for kept files."""
    context = tmp_path / "candidate_context"
    context.mkdir()
    (context / "application_profile.json").write_text(json.dumps(PROFILE))
    monkeypatch.setenv("JOBAPPLY_CANDIDATE_CONTEXT_ROOT", str(context))
    monkeypatch.setenv("JOBAPPLY_EXPORTS_ROOT", str(tmp_path / "exports"))
    monkeypatch.setenv("JOBAPPLY_APPLICATION_FILES_ROOT", str(tmp_path / "kept"))
    return client


def add_job(client) -> str:
    response = client.post(
        "/jobs",
        json={
            "source_platform": "greenhouse",
            "external_url": "https://boards.greenhouse.io/acme/jobs/123",
            "company": "Acme",
            "title": "Engineer",
            "description_text": "Build things.",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def add_version(job_id: str, folder: Path, number: int = 1, approved: bool = True, review: str | None = None) -> str:
    from datetime import datetime, timezone

    from app.db import SessionLocal
    from app.models import ClaudeRun, MasterResume, ResumeVersion

    output = folder / f"run-{number}" / "output"
    output.mkdir(parents=True)
    render_resume(RESUME, output / "tailored_resume.docx")
    (output / "tailored_resume.pdf").write_bytes(b"%PDF-1.4 draft " + str(number).encode())
    with SessionLocal() as db:
        master = MasterResume(name=f"m{number}", content_markdown="x")
        db.add(master)
        db.flush()
        run = ClaudeRun(job_id=job_id, master_resume_id=master.id, run_dir=str(output.parent), status="imported")
        db.add(run)
        db.flush()
        version = ResumeVersion(
            job_id=job_id,
            master_resume_id=master.id,
            claude_run_id=run.id,
            version_number=number,
            approved_at=datetime.now(timezone.utc) if approved else None,
            suggestion_review_state=review,
        )
        db.add(version)
        db.commit()
        return version.id


def docx_bytes(tmp_path: Path) -> bytes:
    path = tmp_path / "mine.docx"
    render_resume(RESUME, path)
    return path.read_bytes()


def upload(client, job_id: str, name: str, data: bytes):
    return client.post(f"/jobs/{job_id}/edited-resume", files={"file": (name, io.BytesIO(data))})


def read(client, job_id: str) -> dict:
    response = client.get(f"/jobs/{job_id}/apply-kit")
    assert response.status_code == 200, response.text
    return response.json()


def application(client, job_id: str) -> dict:
    return next(a for a in client.get("/applications").json() if a["job_id"] == job_id)


def test_kit_gathers_what_a_form_asks(kit, tmp_path):
    job_id = add_job(kit)
    add_version(job_id, tmp_path)
    body = read(kit, job_id)
    assert body["platform"] == "greenhouse"
    assert body["personal"]["email"] == "sam@example.com"
    assert body["work_experience"][0]["from_month"] == 2
    assert [f["key"] for f in body["resume_files"]] == ["pdf", "docx"]
    assert body["resume_files"][0]["label"] == "Draft v1, approved"


def test_kit_without_a_resume_still_opens(kit):
    body = read(kit, add_job(kit))
    assert body["resume_files"] == []
    assert body["sent"] is None


def test_newest_approved_draft_wins_and_a_newer_one_is_mentioned(kit, tmp_path):
    job_id = add_job(kit)
    add_version(job_id, tmp_path, 1)
    add_version(job_id, tmp_path, 2, approved=False)
    body = read(kit, job_id)
    assert body["resume_files"][0]["label"] == "Draft v1, approved"
    assert any("v2" in w for w in body["warnings"])


def test_draft_from_before_a_failed_review_is_never_offered(kit, tmp_path):
    job_id = add_job(kit)
    add_version(job_id, tmp_path, review=json.dumps({"working_resume_json": {"a": 1}}))
    body = read(kit, job_id)
    assert body["resume_files"] == []
    assert any("Apply my review again" in w for w in body["warnings"])
    assert kit.get(f"/jobs/{job_id}/apply-kit/files/docx").status_code == 404


def test_file_downloads_as_an_attachment(kit, tmp_path):
    job_id = add_job(kit)
    add_version(job_id, tmp_path)
    response = kit.get(f"/jobs/{job_id}/apply-kit/files/pdf")
    assert response.content == b"%PDF-1.4 draft 1"
    assert response.headers["content-disposition"].startswith("attachment")
    assert kit.get(f"/jobs/{job_id}/apply-kit/files/other").status_code == 404


@pytest.mark.parametrize(
    "name, data", [("cv.pdf", b"not a pdf"), ("cv.docx", b"PK nope"), ("cv.exe", b"%PDF-1.4"), ("cv.pdf", b"")]
)
def test_upload_must_be_what_its_name_says(kit, name, data):
    assert upload(kit, add_job(kit), name, data).status_code == 422


def test_upload_over_the_limit_is_refused(kit):
    assert upload(kit, add_job(kit), "cv.pdf", b"%PDF-" + b"0" * (10 * 1024 * 1024)).status_code == 413


def test_edited_copy_comes_first_and_is_replaced(kit, tmp_path):
    job_id = add_job(kit)
    add_version(job_id, tmp_path)
    assert upload(kit, job_id, "first.pdf", b"%PDF-1").status_code == 204
    assert upload(kit, job_id, "../../second.pdf", b"%PDF-2").status_code == 204
    body = read(kit, job_id)
    assert body["edited_name"] == "second.pdf"
    assert body["resume_files"][0]["key"] == "edited_pdf"
    assert any("not from your edited copy" in w for w in body["warnings"])
    assert kit.get(f"/jobs/{job_id}/apply-kit/files/edited_pdf").content == b"%PDF-2"
    assert len([p for p in (tmp_path / "kept").rglob("*") if p.is_file()]) == 1
    kit.delete(f"/jobs/{job_id}/edited-resume")
    assert read(kit, job_id)["edited_name"] is None
    assert not [p for p in (tmp_path / "kept").rglob("*") if p.is_file()]


def test_work_history_is_read_from_an_edited_word_file(kit, tmp_path):
    job_id = add_job(kit)
    assert upload(kit, job_id, "mine.docx", docx_bytes(tmp_path)).status_code == 204
    body = read(kit, job_id)
    assert body["work_experience"][0]["company"] == "Harbour Advisory"
    assert body["resume_files"] == [{"key": "edited_docx", "name": body["resume_files"][0]["name"], "label": "Your edited copy"}]


def test_marking_applied_keeps_the_exact_file(kit, tmp_path):
    job_id = add_job(kit)
    version = add_version(job_id, tmp_path)
    kit.put(f"/jobs/{job_id}/finish-on-pc", json={"on": True})
    job = kit.post(f"/jobs/{job_id}/mark-applied", json={"sent_file": "pdf"}).json()
    assert job["applied_at"] and job["finish_on_pc_at"] is None
    assert application(kit, job_id)["resume_version_id"] == version
    # The draft changing later does not change what was sent.
    (tmp_path / "run-1" / "output" / "tailored_resume.pdf").write_bytes(b"%PDF-1.4 changed")
    assert kit.get(f"/jobs/{job_id}/sent-resume/file").content == b"%PDF-1.4 draft 1"
    assert kit.get(f"/jobs/{job_id}/sent-resume").json()["source"] == "Draft v1, approved"

    from app.db import SessionLocal
    from app.models import ApplicationFile

    with SessionLocal() as db:
        assert db.query(ApplicationFile).one().sha256 == hashlib.sha256(b"%PDF-1.4 draft 1").hexdigest()


def test_a_missing_file_stops_marking_applied(kit):
    job_id = add_job(kit)
    assert kit.post(f"/jobs/{job_id}/mark-applied", json={"sent_file": "pdf"}).status_code == 404
    assert kit.get(f"/jobs/{job_id}").json()["applied_at"] is None


def test_marking_applied_without_a_file_assumes_nothing(kit, tmp_path):
    job_id = add_job(kit)
    add_version(job_id, tmp_path)
    assert kit.post(f"/jobs/{job_id}/mark-applied").status_code == 200
    assert kit.get(f"/jobs/{job_id}/sent-resume").json() is None
    assert application(kit, job_id)["resume_version_id"] is None


def test_the_sent_file_can_be_recorded_later_and_corrected(kit, tmp_path):
    job_id = add_job(kit)
    version = add_version(job_id, tmp_path)
    assert kit.put(f"/jobs/{job_id}/sent-resume", json={"file": "pdf"}).status_code == 409
    kit.post(f"/jobs/{job_id}/mark-applied")
    assert kit.put(f"/jobs/{job_id}/sent-resume", json={"file": "docx"}).status_code == 200
    assert kit.put(f"/jobs/{job_id}/sent-resume", json={"file": "pdf"}).json()["name"].endswith(".pdf")
    assert application(kit, job_id)["resume_version_id"] == version
    assert len([p for p in (tmp_path / "kept").rglob("*") if p.is_file()]) == 1
    kit.delete(f"/jobs/{job_id}/sent-resume")
    assert kit.get(f"/jobs/{job_id}/sent-resume").json() is None
    assert application(kit, job_id)["resume_version_id"] is None


def test_undoing_applied_forgets_the_file(kit, tmp_path):
    job_id = add_job(kit)
    add_version(job_id, tmp_path)
    kit.post(f"/jobs/{job_id}/mark-applied", json={"sent_file": "pdf"})
    assert kit.post(f"/jobs/{job_id}/unmark-applied").json()["applied_at"] is None
    row = application(kit, job_id)
    assert (row["status"], row["resume_version_id"]) == ("draft", None)
    assert not [p for p in (tmp_path / "kept").rglob("*") if p.is_file()]


def test_questions_are_answered_saved_edited_and_removed(kit, monkeypatch):
    from app import application_form

    seen = []

    def model(name, prompt, *args, **kwargs):
        seen.append(prompt)
        return StructuredResult(task=name, ok=True, data={"answers": [{"id": "q", "value": "I like it.", "reason": "Profile."}]})

    monkeypatch.setattr(application_form, "run_structured", model)
    job_id = add_job(kit)

    def ask(question):
        response = kit.post(f"/jobs/{job_id}/questions", json={"question": question})
        assert response.status_code == 201, response.text
        return response.json()

    assert ask("What is your notice period?")["answer"] == "One month"
    assert ask("What is your gender?")["status"] == "sensitive"
    assert seen == []
    drafted = ask("Why us?")
    assert drafted["answer"] == "I like it."
    assert "Build things." in seen[0]
    assert len(read(kit, job_id)["questions"]) == 3

    url = f"/jobs/{job_id}/questions/{drafted['id']}"
    assert kit.put(url, json={"answer": "Mine."}).json()["status"] == "edited"
    assert kit.put(f"/jobs/{add_job(kit)}/questions/{drafted['id']}", json={"answer": "x"}).status_code == 404
    assert kit.delete(url).status_code == 204
    assert len(read(kit, job_id)["questions"]) == 2
    assert kit.post(f"/jobs/{job_id}/questions", json={"question": "  "}).status_code == 422


def test_finish_on_pc_is_a_switch(kit):
    job_id = add_job(kit)
    url = f"/jobs/{job_id}/finish-on-pc"
    assert kit.put(url, json={"on": True}).json()["finish_on_pc_at"]
    assert kit.put(url, json={"on": False}).json()["finish_on_pc_at"] is None
    kit.post(f"/jobs/{job_id}/mark-applied")
    assert kit.put(url, json={"on": True}).status_code == 409


def test_reset_removes_the_kept_files(kit, tmp_path):
    from app.db import SessionLocal
    from app.local_reset import reset_local_data
    from app.models import ApplicationFile

    upload(kit, add_job(kit), "cv.pdf", b"%PDF-1")
    with SessionLocal() as db:
        reset_local_data(db)
        assert db.query(ApplicationFile).count() == 0
    assert not (tmp_path / "kept").exists()
