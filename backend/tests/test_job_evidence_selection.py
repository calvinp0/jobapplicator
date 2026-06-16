"""Tests for the per-job evidence-source selection persistence (task 157).

Covers the Job.evidence_source_ids property and the two Pydantic schemas
added by ADR-011.  Uses the same bare-ORM session fixture style as
test_model_relationships.py so we can exercise the column without starting
the full HTTP stack.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def session():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    os.environ["JOBAPPLY_DATABASE_URL"] = f"sqlite:///{tmp.name}"

    for mod_name in ["app.models", "app.db", "app"]:
        sys.modules.pop(mod_name, None)

    from app.db import Base, SessionLocal, engine
    import app.models  # noqa: F401  (register tables on Base.metadata)

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
        os.unlink(tmp.name)


def _make_job(**kwargs):
    from app.models import Job

    defaults = dict(
        source_platform="linkedin",
        company="Acme",
        title="Engineer",
        description_text="Do work.",
    )
    defaults.update(kwargs)
    return Job(**defaults)


# ---- model tests ----

def test_evidence_source_ids_defaults_to_empty_list(session):
    job = _make_job()
    session.add(job)
    session.commit()
    session.refresh(job)

    assert job.evidence_source_ids == []


def test_evidence_source_ids_round_trips_ordered_list(session):
    ids = ["fs:a/b.md", "eb:uuid-123", "fs:c/d.md"]
    job = _make_job(evidence_selection=json.dumps(ids))
    session.add(job)
    session.commit()
    session.refresh(job)

    assert job.evidence_source_ids == ids


def test_evidence_source_ids_null_normalizes_to_empty_list(session):
    job = _make_job(evidence_selection=None)
    session.add(job)
    session.commit()
    session.refresh(job)

    assert job.evidence_source_ids == []


def test_evidence_source_ids_preserves_order(session):
    ids = ["z", "a", "m", "b"]
    job = _make_job(evidence_selection=json.dumps(ids))
    session.add(job)
    session.commit()
    session.refresh(job)

    assert job.evidence_source_ids == ids


def test_evidence_source_ids_invalid_json_returns_empty_list(session):
    job = _make_job(evidence_selection="not-json")
    session.add(job)
    session.commit()
    session.refresh(job)

    assert job.evidence_source_ids == []


# ---- schema tests ----

def test_job_evidence_selection_read_validates_list_of_strings():
    from app.schemas import JobEvidenceSelectionRead

    schema = JobEvidenceSelectionRead(evidence_source_ids=["fs:a", "eb:b"])
    assert schema.evidence_source_ids == ["fs:a", "eb:b"]


def test_job_evidence_selection_read_accepts_empty_list():
    from app.schemas import JobEvidenceSelectionRead

    schema = JobEvidenceSelectionRead(evidence_source_ids=[])
    assert schema.evidence_source_ids == []


def test_job_evidence_selection_update_validates_list_of_strings():
    from app.schemas import JobEvidenceSelectionUpdate

    schema = JobEvidenceSelectionUpdate(evidence_source_ids=["id-1", "id-2"])
    assert schema.evidence_source_ids == ["id-1", "id-2"]


def test_job_evidence_selection_update_accepts_empty_list():
    from app.schemas import JobEvidenceSelectionUpdate

    schema = JobEvidenceSelectionUpdate(evidence_source_ids=[])
    assert schema.evidence_source_ids == []


# ---- API tests ----

def _create_job(client, **overrides):
    payload = dict(
        source_platform="linkedin",
        company="Acme",
        title="Engineer",
        description_text="Do work.",
    )
    payload.update(overrides)
    r = client.post("/jobs", json=payload)
    assert r.status_code == 201, r.text
    return r.json()


def test_get_evidence_selection_fresh_job_returns_empty_list(client):
    job = _create_job(client)
    r = client.get(f"/jobs/{job['id']}/evidence-selection")
    assert r.status_code == 200, r.text
    assert r.json() == {"evidence_source_ids": []}


def test_put_then_get_round_trips_ordered_list(client):
    job = _create_job(client)
    ids = ["fs:a/b.md", "eb:uuid-123", "fs:c/d.md"]
    r = client.put(f"/jobs/{job['id']}/evidence-selection", json={"evidence_source_ids": ids})
    assert r.status_code == 200, r.text
    assert r.json() == {"evidence_source_ids": ids}

    r = client.get(f"/jobs/{job['id']}/evidence-selection")
    assert r.status_code == 200, r.text
    assert r.json() == {"evidence_source_ids": ids}


def test_put_replaces_prior_selection(client):
    job = _create_job(client)
    client.put(f"/jobs/{job['id']}/evidence-selection", json={"evidence_source_ids": ["old-id"]})

    new_ids = ["new-id-1", "new-id-2"]
    r = client.put(f"/jobs/{job['id']}/evidence-selection", json={"evidence_source_ids": new_ids})
    assert r.status_code == 200, r.text
    assert r.json()["evidence_source_ids"] == new_ids

    r = client.get(f"/jobs/{job['id']}/evidence-selection")
    assert r.json()["evidence_source_ids"] == new_ids


def test_put_empty_list_clears_selection(client):
    job = _create_job(client)
    client.put(f"/jobs/{job['id']}/evidence-selection", json={"evidence_source_ids": ["some-id"]})

    r = client.put(f"/jobs/{job['id']}/evidence-selection", json={"evidence_source_ids": []})
    assert r.status_code == 200, r.text
    assert r.json() == {"evidence_source_ids": []}

    r = client.get(f"/jobs/{job['id']}/evidence-selection")
    assert r.json() == {"evidence_source_ids": []}


def test_get_evidence_selection_unknown_job_returns_404(client):
    r = client.get("/jobs/does-not-exist/evidence-selection")
    assert r.status_code == 404


def test_put_evidence_selection_unknown_job_returns_404(client):
    r = client.put(
        "/jobs/does-not-exist/evidence-selection",
        json={"evidence_source_ids": ["id-1"]},
    )
    assert r.status_code == 404
