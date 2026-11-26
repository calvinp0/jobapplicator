"""Tests for the in-process background runner (``app.run_background``).

Every test runs the worker in dry-run mode with the Claude binary pointed at a
script that fails loudly and ``subprocess.Popen`` patched to raise, so a real
CLI call cannot happen by accident. Tests that exercise the worker either
capture the spawn (and run the job inline) or start the real thread and join
it with ``wait_for_idle``; none of them sleeps.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import pytest

CANDIDATE_FILES = (
    "candidate_profile.md",
    "project_notes.md",
    "skills_inventory.md",
    "tailoring_preferences.md",
    "resume_dos_and_donts.md",
)

EXPECTED_OUTPUTS = (
    "tailored_resume.docx",
    "tailored_resume.md",
    "tailored_resume.json",
    "resume_suggestions.json",
    "change_log.md",
    "claim_audit.md",
    "ats_audit.md",
    "recruiter_review.md",
)

RESUME_JSON = (
    '{"header": {"name": "Test Candidate", "contact_items": []},'
    ' "sections": [{"type": "summary", "heading": "PROFESSIONAL SUMMARY",'
    ' "paragraphs": ["Base summary."]}],'
    ' "metadata": {"target_company": "Example Corp", "target_job_title": "ML Engineer"}}'
)
SUGGESTIONS_JSON = (
    '{"target_company": "Example Corp", "target_job_title": "ML Engineer",'
    ' "suggestions": []}'
)


@pytest.fixture(autouse=True)
def _never_call_real_claude(monkeypatch, tmp_path):
    """Dry-run only; any attempt to start a process fails the test loudly."""
    binary = tmp_path / "never_claude.sh"
    binary.write_text("#!/bin/sh\nexit 97\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("JOBAPPLY_CLAUDE_DRY_RUN", "1")
    monkeypatch.setenv("JOBAPPLY_CLAUDE_BINARY", str(binary))

    def _boom(*args, **kwargs):
        raise AssertionError("real Claude call attempted")

    monkeypatch.setattr(subprocess, "Popen", _boom)


@pytest.fixture(autouse=True)
def _registry_is_empty_after_test():
    from app import run_background

    run_background._LIVE.clear()
    yield
    run_background.wait_for_idle(10)
    leftover = dict(run_background._LIVE)
    run_background._LIVE.clear()
    assert leftover == {}, "a run was left registered as live"


@pytest.fixture()
def spawned(monkeypatch):
    """Capture spawns instead of starting threads; tests run the job inline."""
    from app import run_background

    captured: list[str] = []
    monkeypatch.setattr(run_background, "_spawn", captured.append)
    yield captured
    # A captured run that a test never executed would stay registered.
    for run_id in captured:
        run_background._LIVE.pop(run_id, None)


def _seed_run(client, tmp_path: Path, monkeypatch, *, job: dict | None = None) -> dict:
    candidate_root = tmp_path / "candidate_context"
    candidate_root.mkdir(exist_ok=True)
    for name in CANDIDATE_FILES:
        (candidate_root / name).write_text(f"# {name}\nbody\n", encoding="utf-8")
    prompts_root = tmp_path / "runtime_prompts"
    prompts_root.mkdir(exist_ok=True)
    (prompts_root / "resume_tailoring.md").write_text(
        "# Prompt\nDo the thing.\n", encoding="utf-8"
    )
    runs_root = tmp_path / "runs"
    runs_root.mkdir(exist_ok=True)
    monkeypatch.setenv("JOBAPPLY_CANDIDATE_CONTEXT_ROOT", str(candidate_root))
    monkeypatch.setenv("JOBAPPLY_RUNTIME_PROMPTS_ROOT", str(prompts_root))
    monkeypatch.setenv("JOBAPPLY_RUNS_ROOT", str(runs_root))

    if job is None:
        job = client.post(
            "/jobs",
            json={
                "source_platform": "linkedin",
                "company": "Example Corp",
                "title": "ML Engineer",
                "description_text": "build things",
            },
        ).json()
        resume = client.post(
            "/master-resumes",
            json={"name": "main", "content_markdown": "# resume\n"},
        ).json()
        resume_id = resume["id"]
    else:
        resume_id = client.get("/master-resumes").json()[0]["id"]
    resp = client.post("/runs", json={"job_id": job["id"], "master_resume_id": resume_id})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _set_status(run_id: str, status: str, **fields) -> None:
    from app.db import SessionLocal
    from app.models import ClaudeRun

    db = SessionLocal()
    try:
        run = db.get(ClaudeRun, run_id)
        run.status = status
        for key, value in fields.items():
            setattr(run, key, value)
        db.commit()
    finally:
        db.close()


def _row(run_id: str):
    from app.db import SessionLocal
    from app.models import ClaudeRun

    db = SessionLocal()
    try:
        run = db.get(ClaudeRun, run_id)
        db.expunge(run)
        return run
    finally:
        db.close()


def _versions_for(client, run_id: str) -> list[dict]:
    return [v for v in client.get("/resume-versions").json() if v["claude_run_id"] == run_id]


def _write_outputs(run_dir: Path) -> None:
    out = run_dir / "output"
    out.mkdir(parents=True, exist_ok=True)
    for name in EXPECTED_OUTPUTS:
        if name == "tailored_resume.json":
            (out / name).write_text(RESUME_JSON, encoding="utf-8")
        elif name == "resume_suggestions.json":
            (out / name).write_text(SUGGESTIONS_JSON, encoding="utf-8")
        else:
            (out / name).write_bytes(f"content for {name}\n".encode("utf-8"))


# ---- start ----


def test_start_returns_running_and_the_job_ends_imported(
    client, tmp_path, monkeypatch, spawned
):
    from app import run_background

    run = _seed_run(client, tmp_path, monkeypatch)

    resp = client.post(f"/runs/{run['id']}/start")

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "running"
    assert spawned == [run["id"]]
    # Nothing has run yet: the caller got its answer before any work happened.
    assert _versions_for(client, run["id"]) == []

    run_background._execute(run["id"])

    final = client.get(f"/runs/{run['id']}").json()
    assert final["status"] == "imported"
    assert final["error_message"] is None
    assert len(_versions_for(client, run["id"])) == 1


def test_start_with_a_real_thread_ends_imported_without_another_call(
    client, tmp_path, monkeypatch
):
    from app import run_background

    run = _seed_run(client, tmp_path, monkeypatch)

    assert client.post(f"/runs/{run['id']}/start").status_code == 200
    assert run_background.wait_for_idle(30)

    assert client.get(f"/runs/{run['id']}").json()["status"] == "imported"
    assert len(_versions_for(client, run["id"])) == 1


def test_run_read_reports_tailoring_method(client, tmp_path, monkeypatch):
    from app.run_directory import set_tailoring_method

    run = _seed_run(client, tmp_path, monkeypatch)
    assert client.get(f"/runs/{run['id']}").json()["tailoring_method"] == "auto"

    set_tailoring_method(Path(run["run_dir"]), "word_handoff")

    assert client.get(f"/runs/{run['id']}").json()["tailoring_method"] == "word_handoff"
    listed = {r["id"]: r for r in client.get("/runs").json()}
    assert listed[run["id"]]["tailoring_method"] == "word_handoff"


def test_double_start_spawns_once(client, tmp_path, monkeypatch, spawned):
    run = _seed_run(client, tmp_path, monkeypatch)

    first = client.post(f"/runs/{run['id']}/start")
    second = client.post(f"/runs/{run['id']}/start")

    assert first.status_code == second.status_code == 200
    assert second.json()["status"] == "running"
    assert spawned == [run["id"]]


def test_concurrent_starts_spawn_once(client, tmp_path, monkeypatch, spawned):
    from app import run_background
    from app.db import SessionLocal

    run = _seed_run(client, tmp_path, monkeypatch)
    barrier = threading.Barrier(5)
    errors: list[BaseException] = []

    def starter() -> None:
        db = SessionLocal()
        try:
            barrier.wait(timeout=10)
            run_background.start_run(run["id"], db)
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)
        finally:
            db.close()

    threads = [threading.Thread(target=starter) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert errors == []
    assert spawned == [run["id"]]


def test_second_run_for_a_job_returns_the_running_one(
    client, tmp_path, monkeypatch, spawned
):
    first = _seed_run(client, tmp_path, monkeypatch)
    job = client.get(f"/jobs/{first['job_id']}").json()
    second = _seed_run(client, tmp_path, monkeypatch, job=job)
    assert second["id"] != first["id"]

    assert client.post(f"/runs/{first['id']}/start").json()["status"] == "running"
    resp = client.post(f"/runs/{second['id']}/start")

    assert resp.status_code == 200
    assert resp.json()["id"] == first["id"]
    assert spawned == [first["id"]]
    assert _row(second["id"]).status == "created"


@pytest.mark.parametrize("status", ["completed", "imported"])
def test_start_leaves_finished_runs_alone(
    client, tmp_path, monkeypatch, spawned, status
):
    run = _seed_run(client, tmp_path, monkeypatch)
    _set_status(run["id"], status)

    resp = client.post(f"/runs/{run['id']}/start")

    assert resp.status_code == 200
    assert resp.json()["status"] == status
    assert spawned == []


def test_start_can_retry_a_failed_run(client, tmp_path, monkeypatch, spawned):
    run = _seed_run(client, tmp_path, monkeypatch)
    _set_status(run["id"], "failed", error_message="boom")

    resp = client.post(f"/runs/{run['id']}/start")

    assert resp.status_code == 200
    assert resp.json()["status"] == "running"
    assert resp.json()["error_message"] is None
    assert spawned == [run["id"]]


def test_word_handoff_run_is_never_started(client, tmp_path, monkeypatch, spawned):
    from app.run_directory import set_tailoring_method

    run = _seed_run(client, tmp_path, monkeypatch)
    set_tailoring_method(Path(run["run_dir"]), "word_handoff")

    resp = client.post(f"/runs/{run['id']}/start")

    assert resp.status_code == 409, resp.text
    assert spawned == []
    assert _row(run["id"]).status == "created"


def test_start_unknown_run_is_404(client, spawned):
    assert client.post("/runs/does-not-exist/start").status_code == 404
    assert spawned == []


def test_failing_spawn_does_not_leave_the_run_running(
    client, tmp_path, monkeypatch
):
    from app import run_background

    def _cannot_spawn(run_id: str) -> None:
        raise RuntimeError("no threads left")

    monkeypatch.setattr(run_background, "_spawn", _cannot_spawn)
    run = _seed_run(client, tmp_path, monkeypatch)

    with pytest.raises(RuntimeError):
        from app.db import SessionLocal

        db = SessionLocal()
        try:
            run_background.start_run(run["id"], db)
        finally:
            db.close()

    assert _row(run["id"]).status == "failed"
    assert run_background._LIVE == {}


# ---- the worker ----


def test_worker_exception_marks_the_run_failed(client, tmp_path, monkeypatch, spawned):
    import app.claude_worker as worker
    from app import run_background

    def _explode(run_id, db, **kwargs):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(worker, "invoke_claude_run", _explode)
    run = _seed_run(client, tmp_path, monkeypatch)
    client.post(f"/runs/{run['id']}/start")

    run_background._execute(run["id"])

    row = _row(run["id"])
    assert row.status == "failed"
    assert "disk on fire" in (row.error_message or "")
    assert run_background._LIVE == {}


def test_import_step_that_dies_does_not_leave_the_run_looking_in_progress(
    client, tmp_path, monkeypatch, spawned
):
    import app.claude_worker as worker
    from app import run_background

    def _complete(run_id, db, **kwargs):
        from app.models import ClaudeRun

        run = db.get(ClaudeRun, run_id)
        run.status = "completed"
        db.commit()
        db.refresh(run)
        return run

    def _import_dies(run_id):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(worker, "invoke_claude_run", _complete)
    monkeypatch.setattr(run_background, "_import", _import_dies)
    run = _seed_run(client, tmp_path, monkeypatch)
    client.post(f"/runs/{run['id']}/start")

    run_background._execute(run["id"])

    row = _row(run["id"])
    assert row.status == "completed"
    assert (row.error_message or "").startswith("Import failed:")
    assert "database is locked" in row.error_message


def test_import_failure_is_recorded_and_a_manual_import_clears_it(
    client, tmp_path, monkeypatch, spawned
):
    import app.claude_worker as worker
    from app import run_background

    def _complete_without_outputs(run_id, db, **kwargs):
        from app.models import ClaudeRun

        run = db.get(ClaudeRun, run_id)
        run.status = "completed"
        db.commit()
        db.refresh(run)
        return run

    monkeypatch.setattr(worker, "invoke_claude_run", _complete_without_outputs)
    run = _seed_run(client, tmp_path, monkeypatch)
    client.post(f"/runs/{run['id']}/start")

    run_background._execute(run["id"])

    row = _row(run["id"])
    assert row.status == "completed"
    assert (row.error_message or "").startswith("Import failed:")
    assert _versions_for(client, run["id"]) == []

    _write_outputs(Path(run["run_dir"]))
    resp = client.post(f"/runs/{run['id']}/import")

    assert resp.status_code == 201, resp.text
    final = client.get(f"/runs/{run['id']}").json()
    assert final["status"] == "imported"
    assert final["error_message"] is None


def test_failed_tailoring_is_not_imported(client, tmp_path, monkeypatch, spawned):
    import app.claude_worker as worker
    from app import run_background

    def _fail(run_id, db, **kwargs):
        from app.models import ClaudeRun

        run = db.get(ClaudeRun, run_id)
        run.status = "failed"
        run.error_message = "claude exited with code 1"
        db.commit()
        db.refresh(run)
        return run

    monkeypatch.setattr(worker, "invoke_claude_run", _fail)
    run = _seed_run(client, tmp_path, monkeypatch)
    client.post(f"/runs/{run['id']}/start")

    run_background._execute(run["id"])

    row = _row(run["id"])
    assert row.status == "failed"
    assert row.error_message == "claude exited with code 1"
    assert _versions_for(client, run["id"]) == []


# ---- the legacy invoke route ----


def test_invoke_of_a_run_the_runner_owns_returns_it_unchanged(
    client, tmp_path, monkeypatch, spawned
):
    run = _seed_run(client, tmp_path, monkeypatch)
    client.post(f"/runs/{run['id']}/start")

    resp = client.post(f"/runs/{run['id']}/invoke")

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "running"
    # A second invocation would have finished the dry run and written outputs.
    assert not (Path(run["run_dir"]) / "output" / "tailored_resume.md").exists()


def test_invoke_still_completes_a_run_for_existing_callers(
    client, tmp_path, monkeypatch
):
    run = _seed_run(client, tmp_path, monkeypatch)

    resp = client.post(f"/runs/{run['id']}/invoke")

    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "completed"


# ---- recovery ----


def test_recovery_fails_running_and_imports_completed(client, tmp_path, monkeypatch):
    from app import run_background

    job = None
    stale = _seed_run(client, tmp_path, monkeypatch)
    job = client.get(f"/jobs/{stale['job_id']}").json()
    finished = _seed_run(client, tmp_path, monkeypatch, job=job)
    untouched = _seed_run(client, tmp_path, monkeypatch, job=job)
    broken = _seed_run(client, tmp_path, monkeypatch, job=job)

    _set_status(stale["id"], "running")
    _write_outputs(Path(finished["run_dir"]))
    _set_status(finished["id"], "completed")
    _set_status(
        broken["id"], "completed", error_message="Import failed: expected output file missing"
    )

    run_background.recover_interrupted_runs()

    stale_row = _row(stale["id"])
    assert stale_row.status == "failed"
    assert "server stopped" in stale_row.error_message
    assert stale_row.completed_at is not None
    assert _row(finished["id"]).status == "imported"
    assert len(_versions_for(client, finished["id"])) == 1
    assert _row(untouched["id"]).status == "created"
    broken_row = _row(broken["id"])
    assert broken_row.status == "completed"
    assert broken_row.error_message.startswith("Import failed:")


def test_recovery_records_an_import_failure_instead_of_raising(
    client, tmp_path, monkeypatch
):
    from app import run_background

    run = _seed_run(client, tmp_path, monkeypatch)
    _set_status(run["id"], "completed")  # no output files on disk

    run_background.recover_interrupted_runs()

    row = _row(run["id"])
    assert row.status == "completed"
    assert row.error_message.startswith("Import failed:")


def test_recovery_leaves_word_handoff_runs_alone(client, tmp_path, monkeypatch):
    from app import run_background
    from app.run_directory import set_tailoring_method

    run = _seed_run(client, tmp_path, monkeypatch)
    _write_outputs(Path(run["run_dir"]))
    set_tailoring_method(Path(run["run_dir"]), "word_handoff")
    _set_status(run["id"], "completed")

    run_background.recover_interrupted_runs()

    assert _row(run["id"]).status == "completed"
    assert _versions_for(client, run["id"]) == []


def test_recovery_runs_when_the_app_starts(client, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    stale = _seed_run(client, tmp_path, monkeypatch)
    job = client.get(f"/jobs/{stale['job_id']}").json()
    finished = _seed_run(client, tmp_path, monkeypatch, job=job)
    _set_status(stale["id"], "running")
    _write_outputs(Path(finished["run_dir"]))
    _set_status(finished["id"], "completed")

    with TestClient(app):
        pass

    assert _row(stale["id"]).status == "failed"
    assert _row(finished["id"]).status == "imported"


def test_recovery_skips_runs_this_process_still_owns(
    client, tmp_path, monkeypatch, spawned
):
    from app import run_background

    run = _seed_run(client, tmp_path, monkeypatch)
    client.post(f"/runs/{run['id']}/start")

    run_background.recover_interrupted_runs()

    assert _row(run["id"]).status == "running"
