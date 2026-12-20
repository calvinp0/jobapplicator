"""Scoring many jobs at once (``app.fit_batch``, ``/fit-batch``).

The model call is always the fit tests' fake: the guard from
``test_job_fit`` fails any test that reaches the real CLI.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

from tests.test_job_fit import (  # noqa: F401 - fixtures used by name
    candidate_root,
    failed_result,
    fit_client,
    fit_payload,
    install,
    make_job,
    real_call_guard,
)


def _scorer():
    return sys.modules["app.fit_batch"].get_scorer()


def _wait(client, timeout: float = 10.0) -> dict:
    """Let the background worker finish, then read the status."""
    _scorer().wait(timeout)
    return client.get("/fit-batch").json()


def _apply(client, job_id: str) -> None:
    db = sys.modules["app.db"].SessionLocal()
    try:
        models = sys.modules["app.models"]
        db.add(models.Application(job_id=job_id, status="submitted", submitted_at=datetime.now(timezone.utc)))
        db.commit()
    finally:
        db.close()


def test_counts_only_open_unapplied_jobs_with_a_description(fit_client):
    make_job(fit_client, title="Open one")
    applied = make_job(fit_client, title="Applied one")
    _apply(fit_client, applied["id"])
    make_job(fit_client, title="No text", description_text="   ")
    closed = make_job(fit_client, title="Closed one")
    db = sys.modules["app.db"].SessionLocal()
    try:
        row = db.get(sys.modules["app.models"].Job, closed["id"])
        row.posting_state = "closed"
        db.commit()
    finally:
        db.close()

    body = fit_client.get("/fit-batch").json()
    assert body["running"] is False
    assert body["jobs"]["unscored"] == 1
    assert body["jobs"]["stale"] == 0


def test_scores_every_unscored_job_one_at_a_time(fit_client, monkeypatch):
    first = make_job(fit_client, title="First")
    second = make_job(fit_client, title="Second")
    fake = install(monkeypatch, fit_payload(score=81), fit_payload(score=40))

    started = fit_client.post("/fit-batch/jobs", json={"scope": "unscored"})
    assert started.status_code == 202
    assert started.json()["total"] == 2

    body = _wait(fit_client)
    assert body["running"] is False
    assert body["done"] == 2 and body["failed"] == []
    assert body["jobs"]["unscored"] == 0
    assert len(fake.calls) == 2
    scores = {fit_client.get(f"/jobs/{j['id']}").json()["fit"]["score"] for j in (first, second)}
    assert scores == {81, 40}


def test_one_failure_is_reported_and_the_batch_goes_on(fit_client, monkeypatch):
    make_job(fit_client, title="Fails")
    make_job(fit_client, title="Works")
    install(monkeypatch, failed_result("timeout"), fit_payload(score=66))

    fit_client.post("/fit-batch/jobs", json={"scope": "unscored"})
    body = _wait(fit_client)

    assert body["done"] == 1
    assert len(body["failed"]) == 1
    assert body["failed"][0]["kind"] == "job"
    assert "timeout" in body["failed"][0]["error"]
    assert "Traceback" not in body["failed"][0]["error"]


def test_a_score_older_than_the_candidate_files_is_stale(fit_client, monkeypatch, candidate_root):
    job = make_job(fit_client)
    install(monkeypatch, fit_payload(score=50), fit_payload(score=70))
    fit_client.post("/fit-batch/jobs", json={"scope": "unscored"})
    jobs = _wait(fit_client)["jobs"]
    assert (jobs["unscored"], jobs["stale"]) == (0, 0)

    # The skills file changes after the score was made.
    later = time.time() + 120
    os.utime(candidate_root / "skills_inventory.md", (later, later))
    body = fit_client.get("/fit-batch").json()
    assert body["jobs"]["stale"] == 1

    fit_client.post("/fit-batch/jobs", json={"scope": "stale"})
    body = _wait(fit_client)
    assert body["done"] == 1
    assert fit_client.get(f"/jobs/{job['id']}").json()["fit"]["score"] == 70


def test_asking_twice_does_not_queue_a_job_twice(fit_client, monkeypatch):
    make_job(fit_client, title="Only")
    gate = threading.Event()
    real = install(monkeypatch, fit_payload())

    def slow(*args, **kwargs):
        gate.wait(5)
        return real(*args, **kwargs)

    monkeypatch.setattr(sys.modules["app.job_fit"].claude_structured, "run_structured", slow)
    first = fit_client.post("/fit-batch/jobs", json={"scope": "unscored"}).json()
    second = fit_client.post("/fit-batch/jobs", json={"scope": "unscored"}).json()
    assert first["total"] == 1
    assert second["total"] == 1
    assert second["running"] is True
    gate.set()
    assert _wait(fit_client)["done"] == 1
    assert len(real.calls) == 1


def test_stop_drops_what_is_still_queued(fit_client, monkeypatch):
    for n in range(3):
        make_job(fit_client, title=f"Job {n}")
    gate = threading.Event()
    real = install(monkeypatch, fit_payload())

    def slow(*args, **kwargs):
        gate.wait(5)
        return real(*args, **kwargs)

    monkeypatch.setattr(sys.modules["app.job_fit"].claude_structured, "run_structured", slow)
    fit_client.post("/fit-batch/jobs", json={"scope": "unscored"})
    deadline = time.time() + 5
    while fit_client.get("/fit-batch").json()["current"] is None and time.time() < deadline:
        time.sleep(0.02)
    stopped = fit_client.delete("/fit-batch").json()
    assert stopped["queued"] == []
    assert stopped["total"] == 1
    gate.set()
    body = _wait(fit_client)
    assert body["done"] == 1
    assert body["jobs"]["unscored"] == 2


def test_a_scope_other_than_unscored_or_stale_is_refused(fit_client):
    assert fit_client.post("/fit-batch/jobs", json={"scope": "everything"}).status_code == 422


def test_a_new_evidence_bank_fact_makes_scores_stale(fit_client, monkeypatch, candidate_root):
    make_job(fit_client)
    install(monkeypatch, fit_payload())
    fit_client.post("/fit-batch/jobs", json={"scope": "unscored"})
    assert _wait(fit_client)["jobs"]["stale"] == 0

    later = time.time() + 120
    (candidate_root / "evidence_bank.md").write_text("A new fact.", encoding="utf-8")
    os.utime(candidate_root / "evidence_bank.md", (later, later))

    assert fit_client.get("/fit-batch").json()["jobs"]["stale"] == 1


def test_inputs_changed_at_reads_only_the_scoring_files(candidate_root):
    fit_batch = __import__("app.fit_batch", fromlist=["x"])
    old = time.time() - 3600
    for path in candidate_root.rglob("*"):
        if path.is_file():
            os.utime(path, (old, old))
    newer = time.time()
    os.utime(candidate_root / "project_notes.md", (newer, newer))
    changed = fit_batch.inputs_changed_at(candidate_root)
    assert changed is not None
    assert changed < datetime.now(timezone.utc) - timedelta(minutes=30)
