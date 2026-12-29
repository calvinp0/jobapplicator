from __future__ import annotations

from datetime import datetime, timezone


def _seed_job_and_resume(session):
    """Insert a Job + MasterResume directly so runs can reference them.

    The activity endpoint only reads lifecycle state, so tests build run
    rows directly (rather than driving the worker) to pin exact statuses.
    """
    from app.models import Job, MasterResume

    job = Job(
        source_platform="linkedin",
        company="Example Aero Labs",
        title="Scientific Machine Learning Engineer",
        description_text="Build things.",
    )
    resume = MasterResume(name="main", content_markdown="# resume\n")
    session.add_all([job, resume])
    session.flush()
    return job, resume


def _add_run(session, job, resume, status, *, error_message=None):
    from app.models import ClaudeRun

    run = ClaudeRun(
        job_id=job.id,
        master_resume_id=resume.id,
        run_dir=f"runs/{status}-run",
        status=status,
        error_message=error_message,
    )
    if status in ("running", "completed", "failed", "imported"):
        run.started_at = datetime.now(timezone.utc)
    if status in ("completed", "failed", "imported"):
        run.completed_at = datetime.now(timezone.utc)
    session.add(run)
    session.flush()
    return run


def test_activity_empty_is_all_clear(client):
    resp = client.get("/activity")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["summary"] == {
        "running_count": 0,
        "attention_count": 0,
        "pending_capture_count": 0,
    }
    assert body["items"] == []


def test_activity_returns_running_runs(client):
    from app.db import SessionLocal

    session = SessionLocal()
    try:
        job, resume = _seed_job_and_resume(session)
        run = _add_run(session, job, resume, "running")
        session.commit()
        run_id = run.id
        job_id = job.id
    finally:
        session.close()

    body = client.get("/activity").json()
    assert body["summary"]["running_count"] == 1
    running = [i for i in body["items"] if i["group"] == "running"]
    assert len(running) == 1
    item = running[0]
    assert item["id"] == run_id
    assert item["type"] == "tailoring_run"
    assert item["status"] == "running"
    assert item["title"] == "Tailoring resume"
    assert "Scientific Machine Learning Engineer" in item["subtitle"]
    # A running run links to its job, the page that shows the work continuing.
    assert item["href"] == f"/jobs/{job_id}"


def test_activity_returns_failed_runs_as_attention(client):
    from app.db import SessionLocal

    session = SessionLocal()
    try:
        job, resume = _seed_job_and_resume(session)
        run = _add_run(
            session,
            job,
            resume,
            "failed",
            error_message="Missing tailored_resume.json\nstack trace line",
        )
        session.commit()
        run_id = run.id
    finally:
        session.close()

    body = client.get("/activity").json()
    assert body["summary"]["attention_count"] == 1
    attention = [i for i in body["items"] if i["group"] == "attention"]
    assert len(attention) == 1
    item = attention[0]
    assert item["id"] == run_id
    assert item["status"] == "failed"
    assert item["title"] == "Tailoring failed"
    # Only the first line of the error surfaces in the popover row.
    assert item["detail"] == "Missing tailored_resume.json"
    assert item["href"] == f"/runs/{run_id}"


def test_activity_includes_pending_captures(client):
    capture = client.post(
        "/captures",
        json={
            "source_platform": "linkedin",
            "capture_method": "browser_extension_current_page",
            "external_url": "https://www.linkedin.com/jobs/view/99",
            # Intentionally incomplete (no company) so it stays pending.
            "title": "Research Engineer",
            "description_text": "",
        },
    ).json()
    assert capture["user_confirmed"] is False

    body = client.get("/activity").json()
    assert body["summary"]["pending_capture_count"] == 1
    assert body["summary"]["attention_count"] == 1
    pending = [i for i in body["items"] if i["type"] == "pending_capture"]
    assert len(pending) == 1
    item = pending[0]
    assert item["group"] == "attention"
    assert item["title"] == "Capture needs review"
    assert item["href"] == f"/captures/{capture['id']}"


def test_activity_items_carry_valid_hrefs(client):
    from app.db import SessionLocal

    session = SessionLocal()
    try:
        job, resume = _seed_job_and_resume(session)
        _add_run(session, job, resume, "running")
        _add_run(session, job, resume, "failed", error_message="boom")
        _add_run(session, job, resume, "completed")
        session.commit()
    finally:
        session.close()

    body = client.get("/activity").json()
    assert body["items"], "expected at least one activity item"
    for item in body["items"]:
        assert item["href"].startswith(("/runs/", "/jobs/", "/captures/"))
        # Every href points at a concrete id, never a bare prefix.
        assert item["href"].rsplit("/", 1)[-1]


def test_activity_completed_runs_land_in_recent(client):
    from app.db import SessionLocal

    session = SessionLocal()
    try:
        job, resume = _seed_job_and_resume(session)
        _add_run(session, job, resume, "completed")
        session.commit()
    finally:
        session.close()

    body = client.get("/activity").json()
    assert body["summary"]["running_count"] == 0
    assert body["summary"]["attention_count"] == 0
    recent = [i for i in body["items"] if i["group"] == "recent"]
    assert len(recent) == 1
    assert recent[0]["title"] == "Tailoring complete"


def _score_job(session, job, started_at):
    job.fit_scoring_started_at = started_at
    session.add(job)
    session.flush()


def test_activity_lists_jobs_being_scored(client):
    from app.db import SessionLocal

    session = SessionLocal()
    try:
        job, resume = _seed_job_and_resume(session)
        _score_job(session, job, datetime.now(timezone.utc))
        session.commit()
        job_id = job.id
    finally:
        session.close()

    body = client.get("/activity").json()

    assert body["summary"]["running_count"] == 1
    running = [i for i in body["items"] if i["group"] == "running"]
    assert len(running) == 1
    item = running[0]
    assert item["type"] == "fit_scoring"
    assert item["id"] == job_id
    assert item["status"] == "running"
    assert item["title"] == "Scoring job fit"
    assert "Scientific Machine Learning Engineer" in item["subtitle"]
    assert item["href"] == f"/jobs/{job_id}"


def test_activity_ignores_a_stale_scoring_flag(client):
    from datetime import timedelta

    from app.db import SessionLocal

    session = SessionLocal()
    try:
        job, resume = _seed_job_and_resume(session)
        _score_job(session, job, datetime.now(timezone.utc) - timedelta(hours=1))
        session.commit()
    finally:
        session.close()

    body = client.get("/activity").json()

    assert body["summary"]["running_count"] == 0
    assert body["items"] == []


def test_activity_counts_runs_and_scoring_together(client):
    from app.db import SessionLocal

    session = SessionLocal()
    try:
        job, resume = _seed_job_and_resume(session)
        _add_run(session, job, resume, "running")
        _score_job(session, job, datetime.now(timezone.utc))
        session.commit()
    finally:
        session.close()

    body = client.get("/activity").json()

    assert body["summary"]["running_count"] == 2
    assert {i["type"] for i in body["items"] if i["group"] == "running"} == {
        "tailoring_run",
        "fit_scoring",
    }


def test_activity_flags_a_completed_run_whose_import_failed(client):
    from app.db import SessionLocal

    session = SessionLocal()
    try:
        job, resume = _seed_job_and_resume(session)
        run = _add_run(
            session,
            job,
            resume,
            "completed",
            error_message="Import failed: expected output file missing: output/x",
        )
        session.commit()
        run_id = run.id
        job_id = job.id
    finally:
        session.close()

    body = client.get("/activity").json()

    attention = [i for i in body["items"] if i["group"] == "attention"]
    assert len(attention) == 1
    assert attention[0]["id"] == run_id
    assert attention[0]["title"] == "Draft could not be loaded"
    assert "Import failed" in attention[0]["detail"]
    assert attention[0]["href"] == f"/jobs/{job_id}"
    assert not [i for i in body["items"] if i["group"] == "recent"]


def test_activity_lists_found_jobs_as_one_row(client):
    from app import db, models

    with db.SessionLocal() as s:
        for i in range(3):
            s.add(models.JobCapture(
                source_platform="greenhouse", capture_method="ats_board_poll",
                title=f"Engineer {i}", company="Example Corp",
                external_url=f"https://example.com/jobs/{i}",
            ))
        s.commit()
    body = client.get("/activity").json()
    assert [(i["title"], i["href"]) for i in body["items"]] == [("3 new jobs to review", "/discover")]
    assert body["summary"] == {"running_count": 0, "attention_count": 1, "pending_capture_count": 3}


def test_clearing_empties_the_feed_but_keeps_running_work_and_the_data(client):
    from app import db

    capture = {"capture_method": "browser_extension_current_page", "source_platform": "generic", "external_url": "https://example.com/one", "title": "One"}
    first = client.post("/captures", json=capture).json()
    with db.SessionLocal() as s:
        job, resume = _seed_job_and_resume(s)
        for status in ("running", "failed", "imported"):
            _add_run(s, job, resume, status)
        s.commit()
    assert len(client.get("/activity").json()["items"]) == 4
    cleared = client.post("/activity/clear")
    assert cleared.status_code == 200
    assert [i["group"] for i in cleared.json()["items"]] == ["running"]
    assert client.get(f"/captures/{first['id']}").status_code == 200

    second = client.post("/captures", json={**capture, "external_url": "https://example.com/two", "title": "Two"}).json()
    ids = [i["id"] for i in client.get("/activity").json()["items"] if i["group"] == "attention"]
    assert ids == [second["id"]]


def _batch(monkeypatch, **over):
    import sys

    status = {
        "running": True, "current": None, "queued": [], "done": 0, "failed": [], "halted": False,
        "total": 3, "started_at": datetime.now(timezone.utc), "finished_at": None, **over,
    }

    class Scorer:
        def status(self):
            return status

    monkeypatch.setattr(sys.modules["app.fit_batch"], "get_scorer", lambda: Scorer())


def test_activity_shows_a_scoring_batch_until_it_is_cleared(client, monkeypatch):
    posting = {"kind": "capture", "id": "c1", "title": "Engineer · Example Corp"}
    failure = {**posting, "error": "usage limit reached"}
    _batch(monkeypatch, current=posting, done=1, failed=[failure])
    body = client.get("/activity").json()
    assert body["summary"]["running_count"] == 1
    (item,) = body["items"]
    assert item["title"] == "Scoring jobs: 2 of 3 done"
    assert item["subtitle"] == "Now: Engineer · Example Corp"
    assert item["detail"] == "1 could not be scored"
    assert (item["group"], item["href"]) == ("running", "/discover")
    # Clearing leaves work that is still running.
    assert len(client.post("/activity/clear").json()["items"]) == 1

    _batch(monkeypatch, running=False, done=1, failed=[failure], halted=True, finished_at=datetime.now(timezone.utc))
    (item,) = client.get("/activity").json()["items"]
    assert (item["group"], item["title"], item["detail"]) == ("attention", "Scoring stopped early", "usage limit reached")

    _batch(monkeypatch, running=False, done=3, finished_at=datetime.now(timezone.utc))
    (item,) = client.get("/activity").json()["items"]
    assert (item["group"], item["title"]) == ("recent", "Scored 3 jobs")
    assert client.post("/activity/clear").json()["items"] == []


def test_a_job_scored_by_the_batch_is_listed_once(client, monkeypatch):
    from app.db import SessionLocal

    with SessionLocal() as s:
        job, _ = _seed_job_and_resume(s)
        job.fit_scoring_started_at = datetime.now(timezone.utc)
        s.commit()
        job_id = job.id
    _batch(monkeypatch, current={"kind": "job", "id": job_id, "title": "Engineer"})
    (item,) = client.get("/activity").json()["items"]
    assert (item["type"], item["href"]) == ("fit_batch", "/jobs")


def test_activity_shows_a_running_search_but_not_an_abandoned_one(client):
    from datetime import timedelta

    from app.db import SessionLocal
    from app.models import DiscoveryRun

    now = datetime.now(timezone.utc)
    with SessionLocal() as s:
        s.add(DiscoveryRun(trigger="manual", status="running", started_at=now))
        s.add(DiscoveryRun(trigger="manual", status="running", started_at=now - timedelta(hours=3)))
        s.commit()
    (item,) = client.get("/activity").json()["items"]
    assert (item["title"], item["subtitle"], item["group"]) == ("Finding new jobs", "0 boards read so far", "running")
