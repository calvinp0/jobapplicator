from __future__ import annotations

import sys
from datetime import datetime, timezone


def _job_payload(**overrides):
    base = {
        "source_platform": "linkedin",
        "external_url": "https://www.linkedin.com/jobs/view/1",
        "external_job_id": "1",
        "company": "Acme",
        "title": "Engineer",
        "location": "Remote",
        "description_text": "Do work.",
        "application_method": "easy_apply",
    }
    base.update(overrides)
    return base


def test_create_job_directly(client):
    r = client.post("/jobs", json=_job_payload())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["company"] == "Acme"
    assert body["created_from_capture_id"] is None


def test_get_job_404(client):
    assert client.get("/jobs/no").status_code == 404


# ---- fit fields and sort=fit (task 177) ----


def _set_fit(job_id, score, created_at=None, verdict="possible"):
    """Store fit columns directly; the model is never called."""
    Job = sys.modules["app.models"].Job
    with sys.modules["app.db"].SessionLocal() as db:
        job = db.get(Job, job_id)
        if score is not None:
            job.fit_score = score
            job.fit_verdict = verdict
        if created_at is not None:
            job.created_at = created_at
        db.commit()


def _make(client, title, score, day):
    job = client.post("/jobs", json=_job_payload(title=title)).json()
    _set_fit(job["id"], score, created_at=datetime(2025, 1, day, tzinfo=timezone.utc))
    return job["id"]


def test_job_read_includes_null_fit_fields(client):
    body = client.post("/jobs", json=_job_payload()).json()
    assert body["fit_score"] is None
    assert body["fit_verdict"] is None
    assert body["fit_scored_at"] is None
    assert body["fit"] is None


def test_list_jobs_default_order_unchanged(client):
    old = _make(client, "old", 99, 1)
    mid = _make(client, "mid", None, 2)
    new = _make(client, "new", 10, 3)
    assert [j["id"] for j in client.get("/jobs").json()] == [new, mid, old]


def test_list_jobs_sort_fit_orders_scored_first_unscored_last(client):
    low = _make(client, "low", 40, 1)
    unscored_old = _make(client, "unscored old", None, 2)
    high_old = _make(client, "high old", 85, 3)
    unscored_new = _make(client, "unscored new", None, 4)
    high_new = _make(client, "high new", 85, 5)
    zero = _make(client, "zero", 0, 6)

    r = client.get("/jobs?sort=fit")

    assert r.status_code == 200
    assert [j["id"] for j in r.json()] == [
        high_new,
        high_old,
        low,
        zero,
        unscored_new,
        unscored_old,
    ]


def test_list_jobs_rejects_unknown_sort(client):
    assert client.get("/jobs?sort=bogus").status_code == 422
