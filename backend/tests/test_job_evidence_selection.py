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
