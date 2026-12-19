"""A run created with only a job uses the content file and all evidence."""

from __future__ import annotations

import importlib
from pathlib import Path

LONG = "- Built a thing that did a job for people who needed it.\n" * 20


def _roots(tmp_path: Path, monkeypatch):
    context = tmp_path / "candidate_context"
    masters = context / "master_resumes"
    masters.mkdir(parents=True)
    (context / "project_notes").mkdir()
    for name in ("candidate_profile.md", "skills_inventory.md", "tailoring_preferences.md", "resume_dos_and_donts.md"):
        (context / name).write_text("# File\n\nText.\n", encoding="utf-8")
    monkeypatch.setenv("JOBAPPLY_CANDIDATE_CONTEXT_ROOT", str(context))
    monkeypatch.setenv("JOBAPPLY_MASTER_RESUMES_ROOT", str(masters))
    monkeypatch.setenv("JOBAPPLY_RUNS_ROOT", str(tmp_path / "runs"))
    return context, masters


def test_the_content_file_is_the_default_and_placeholders_are_not(tmp_path, monkeypatch):
    context, masters = _roots(tmp_path, monkeypatch)
    defaults = importlib.import_module("app.tailoring_defaults")
    assert defaults.default_master_resume() is None

    (masters / "old_one.md").write_text("# Old\n\n" + LONG, encoding="utf-8")
    (masters / "stub.md").write_text("# TODO\n", encoding="utf-8")
    assert defaults.default_master_resume().name.startswith("old_one")

    (masters / "old_two.md").write_text("# Old two\n\n" + LONG, encoding="utf-8")
    assert defaults.default_master_resume() is None  # two, and neither is the content file

    (masters / "resume_content.md").write_text("# Pool\n\n" + LONG, encoding="utf-8")
    assert defaults.default_master_resume().absolute_path.name == "resume_content.md"


def test_default_evidence_is_every_file_with_content_outside_the_masters(tmp_path, monkeypatch):
    context, masters = _roots(tmp_path, monkeypatch)
    defaults = importlib.import_module("app.tailoring_defaults")
    discovery = importlib.import_module("app.evidence_source_discovery")
    (masters / "resume_content.md").write_text("# Pool\n\n" + LONG, encoding="utf-8")
    (context / "project_notes" / "real.md").write_text("# Notes\n\nBuilt X.\n", encoding="utf-8")
    (context / "project_notes" / "empty.md").write_text("# Notes\n\nTODO\n", encoding="utf-8")

    by_id = {s.id: s.absolute_path.name for s in discovery.list_filesystem_evidence_sources()}
    assert sorted(by_id.values()) == ["empty.md", "real.md", "resume_content.md"]
    assert [by_id[i] for i in defaults.default_evidence_source_ids()] == ["real.md"]


def test_a_run_needs_only_a_job(client, tmp_path, monkeypatch):
    context, masters = _roots(tmp_path, monkeypatch)
    job = client.post(
        "/jobs",
        json={"source_platform": "linkedin", "company": "Acme", "title": "Engineer", "description_text": "Build things."},
    ).json()

    refused = client.post("/runs", json={"job_id": job["id"]})
    assert refused.status_code == 400
    assert refused.json()["detail"]["error"] == "no_resume_content"

    (masters / "resume_content.md").write_text("# Pool\n\n" + LONG, encoding="utf-8")
    (context / "project_notes" / "real.md").write_text("# Notes\n\nBuilt X.\n", encoding="utf-8")
    (context / "project_notes" / "empty.md").write_text("# Notes\n\nTODO\n", encoding="utf-8")
    created = client.post("/runs", json={"job_id": job["id"]})
    assert created.status_code == 201, created.text
    run = created.json()
    assert run["master_resume_id"].startswith("fs:")
    run_dir = Path(run["run_dir"])
    assert "Built a thing" in (run_dir / "input" / "master_resume.md").read_text(encoding="utf-8")
    staged = sorted(p.name for p in (run_dir / "input" / "evidence_sources").glob("*.md"))
    assert len(staged) == 1 and "real" in staged[0]

    # Evidence named by the caller is used as given, even with no resume named.
    none = client.post("/runs", json={"job_id": job["id"], "evidence_source_ids": []})
    assert none.status_code == 201
    assert not list((Path(none.json()["run_dir"]) / "input" / "evidence_sources").glob("*.md"))


def test_the_candidates_own_evidence_bank_is_staged_when_none_is_named(client, tmp_path, monkeypatch):
    context, masters = _roots(tmp_path, monkeypatch)
    (masters / "resume_content.md").write_text("# Pool\n\n" + LONG, encoding="utf-8")
    job = client.post(
        "/jobs",
        json={"source_platform": "linkedin", "company": "Acme", "title": "Engineer", "description_text": "Build things."},
    ).json()

    without = Path(client.post("/runs", json={"job_id": job["id"]}).json()["run_dir"])
    assert "(none provided)" in (without / "input" / "evidence_bank.md").read_text(encoding="utf-8")

    (context / "evidence_bank.md").write_text("# Evidence\n\nPhD average 92 out of 100.\n", encoding="utf-8")
    staged = Path(client.post("/runs", json={"job_id": job["id"]}).json()["run_dir"])
    assert "92 out of 100" in (staged / "input" / "evidence_bank.md").read_text(encoding="utf-8")
