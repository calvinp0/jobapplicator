"""POST /captures fills in a posting discovery already filed (task 201).

All data is invented. Nothing from ``app`` is imported at module level: the
``client`` fixture reloads the app modules per test, so models and the session
factory are fetched inside each test after the fixture has run.
"""

from __future__ import annotations

import ast
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]

SOFTWARE_METHODS = ["ats_board_poll", "operator_import", "gmail_job_alert"]

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 1, 6, 9, 0, tzinfo=timezone.utc)

LI_URL = "https://www.linkedin.com/jobs/view/4000000001"


def _models():
    import importlib

    return importlib.import_module("app.models")


def _session():
    import sys

    return sys.modules["app.db"].SessionLocal()


def add_capture(**overrides) -> str:
    m = _models()
    values = dict(
        source_platform="linkedin",
        capture_method="gmail_job_alert",
        external_url=LI_URL,
        source_url=LI_URL,
        canonical_url=LI_URL,
        external_job_id="4000000001",
        company="Example Corp",
        title="Data Engineer",
        location="Remote",
        description_text="",
        application_method=None,
        diagnostics_json=json.dumps(
            {"discovery_run_id": "run-1", "gmail_message_id": "msg-1"}
        ),
        captured_at=T0,
        created_at=T0,
        user_confirmed=False,
    )
    values.update(overrides)
    with _session() as db:
        row = m.JobCapture(**values)
        db.add(row)
        db.commit()
        return row.id


def add_job(**overrides) -> str:
    m = _models()
    values = dict(
        source_platform="linkedin",
        external_url=LI_URL,
        source_url=LI_URL,
        canonical_url=LI_URL,
        external_job_id="4000000001",
        company="Example Corp",
        title="Existing Title",
        location="Remote",
        description_text="Existing description.",
        application_method="easy_apply",
    )
    values.update(overrides)
    with _session() as db:
        row = m.Job(**values)
        db.add(row)
        db.commit()
        return row.id


def count(model_name: str) -> int:
    m = _models()
    with _session() as db:
        return db.query(getattr(m, model_name)).count()


def snapshot(capture_id: str) -> dict:
    m = _models()
    with _session() as db:
        row = db.get(m.JobCapture, capture_id)
        return {c.name: getattr(row, c.name) for c in row.__table__.columns}


def payload(**overrides) -> dict:
    base = {
        "source_platform": "linkedin",
        "capture_method": "browser_extension_current_page",
        "external_url": LI_URL + "/",
        "external_job_id": "4000000001",
        "company": "Example Corp",
        "title": "Data Engineer",
        "location": "Remote",
        "description_text": "Build pipelines for example data.",
        "application_method": "easy_apply",
        "diagnostics": {"extractor": "linkedin"},
    }
    base.update(overrides)
    return base


# ---- fill-in ----


@pytest.mark.parametrize("method", SOFTWARE_METHODS)
def test_hand_capture_fills_in_discovered_capture(client, method):
    cid = add_capture(capture_method=method)

    r = client.post("/captures", json=payload())

    assert r.status_code == 201, r.text
    body = r.json()
    assert body["id"] == cid
    assert body["filled_in"] is True
    assert body["auto_confirmed"] is True
    assert body["job_reused"] is False
    assert body["job_id"]
    assert body["capture_method"] == "browser_extension_current_page"
    assert body["description_text"] == "Build pipelines for example data."
    assert count("JobCapture") == 1
    assert count("Job") == 1
    job = client.get(f"/jobs/{body['job_id']}").json()
    assert job["created_from_capture_id"] == cid


def test_fill_in_keeps_created_at_and_records_discovery_provenance(client):
    cid = add_capture()

    body = client.post("/captures", json=payload()).json()

    row = snapshot(cid)
    assert row["created_at"].replace(tzinfo=timezone.utc) == T0
    assert row["dismissed_at"] is None
    diagnostics = body["diagnostics"]
    assert diagnostics["extractor"] == "linkedin"
    discovery = diagnostics["discovery"]
    assert discovery["capture_method"] == "gmail_job_alert"
    assert discovery["discovery_run_id"] == "run-1"
    assert discovery["gmail_message_id"] == "msg-1"
    assert discovery["captured_at"].startswith("2026-01-05T09:00:00")


def test_fill_in_alert_capture_via_linkedin_collections_url(client):
    cid = add_capture()

    r = client.post(
        "/captures",
        json=payload(
            external_url=(
                "https://www.linkedin.com/jobs/collections/recommended/"
                "?currentJobId=4000000001&origin=JOBS_HOME"
            )
        ),
    )

    assert r.status_code == 201, r.text
    assert r.json()["id"] == cid
    assert r.json()["canonical_url"] == LI_URL
    assert count("JobCapture") == 1


def test_empty_incoming_values_do_not_clear_stored_fields(client):
    cid = add_capture(
        description_text="Stored description.",
        application_method="external",
        raw_text="stored raw",
    )

    body = client.post(
        "/captures",
        json=payload(
            company=None,
            location="  ",
            description_text="",
            application_method=None,
            raw_text=None,
            title="Senior Data Engineer",
        ),
    ).json()

    assert body["id"] == cid
    assert body["company"] == "Example Corp"
    assert body["location"] == "Remote"
    assert body["description_text"] == "Stored description."
    assert body["application_method"] == "external"
    assert body["raw_text"] == "stored raw"
    assert body["title"] == "Senior Data Engineer"
    assert body["auto_confirmed"] is True


def test_incomplete_hand_capture_fills_in_without_confirming(client):
    cid = add_capture()

    r = client.post("/captures", json=payload(description_text=""))

    assert r.status_code == 201, r.text
    body = r.json()
    assert body["id"] == cid
    assert body["filled_in"] is True
    assert body["auto_confirmed"] is False
    assert body["user_confirmed"] is False
    assert body["capture_method"] == "browser_extension_current_page"
    assert count("JobCapture") == 1
    assert count("Job") == 0


def test_match_by_canonical_url_when_payload_has_no_job_id(client):
    gh_url = "https://boards.greenhouse.io/exampleco/jobs/77"
    cid = add_capture(
        source_platform="greenhouse",
        capture_method="ats_board_poll",
        external_url=gh_url,
        source_url=gh_url,
        canonical_url=gh_url,
        external_job_id="exampleco:77",
    )

    r = client.post(
        "/captures",
        json=payload(
            source_platform="company_site",
            external_url=gh_url + "?utm_source=newsletter",
            external_job_id=None,
        ),
    )

    assert r.status_code == 201, r.text
    body = r.json()
    assert body["id"] == cid
    assert body["filled_in"] is True
    # The discovery dedupe key stays stable.
    assert body["external_job_id"] == "exampleco:77"
    assert body["source_platform"] == "greenhouse"
    assert count("JobCapture") == 1


def test_match_by_key_when_urls_differ(client):
    old_url = "https://boards.greenhouse.io/exampleco/jobs/88"
    new_url = "https://job-boards.greenhouse.io/exampleco/jobs/88"
    cid = add_capture(
        source_platform="greenhouse",
        capture_method="ats_board_poll",
        external_url=old_url,
        source_url=old_url,
        canonical_url=old_url,
        external_job_id="exampleco:88",
    )

    r = client.post(
        "/captures",
        json=payload(
            source_platform="greenhouse",
            external_url=new_url,
            external_job_id="exampleco:88",
        ),
    )

    assert r.status_code == 201, r.text
    body = r.json()
    assert body["id"] == cid
    assert body["canonical_url"] == new_url
    assert body["external_url"] == new_url
    assert count("JobCapture") == 1


def test_key_match_preferred_over_url_match(client):
    key_row = add_capture(
        external_url="https://example.com/old-path",
        source_url="https://example.com/old-path",
        canonical_url="https://example.com/old-path",
        created_at=T1,
    )
    url_row = add_capture(
        external_job_id=None,
        source_platform="company_site",
        created_at=T0,
    )
    before = snapshot(url_row)

    body = client.post("/captures", json=payload()).json()

    assert body["id"] == key_row
    assert snapshot(url_row) == before
    assert count("JobCapture") == 2


def test_several_matches_fill_oldest_and_leave_others(client):
    newer = add_capture(created_at=T1, capture_method="operator_import")
    older = add_capture(created_at=T0)
    before_newer = snapshot(newer)

    body = client.post("/captures", json=payload()).json()

    assert body["id"] == older
    assert snapshot(newer) == before_newer
    assert count("JobCapture") == 2


# ---- dismissed ----


def test_dismissed_discovered_match_files_nothing_and_reports_dismissal(client):
    cid = add_capture(dismissed_at=T1)
    before = snapshot(cid)

    r = client.post("/captures", json=payload())

    assert r.status_code == 409
    body = r.json()
    assert isinstance(body["detail"], str)
    assert "dismissed" in body["detail"]
    assert body["reason"] == "capture_dismissed"
    assert body["capture"]["id"] == cid
    assert body["capture"]["dismissed_at"] is not None
    assert count("JobCapture") == 1
    assert count("Job") == 0
    assert snapshot(cid) == before


def test_live_discovered_match_preferred_over_dismissed_one(client):
    dismissed = add_capture(dismissed_at=T1, created_at=T0)
    live = add_capture(created_at=T1)
    before = snapshot(dismissed)

    r = client.post("/captures", json=payload())

    assert r.status_code == 201, r.text
    assert r.json()["id"] == live
    assert snapshot(dismissed) == before


# ---- unchanged behaviour ----


def test_create_response_has_filled_in_false_without_match(client):
    r = client.post("/captures", json=payload())

    assert r.status_code == 201, r.text
    assert r.json()["filled_in"] is False
    assert count("JobCapture") == 1


def test_existing_job_keeps_todays_behaviour(client):
    cid = add_capture()
    job_id = add_job()
    before = snapshot(cid)

    body = client.post("/captures", json=payload()).json()

    assert body["id"] != cid
    assert body.get("filled_in", False) is False
    assert body["job_reused"] is True
    assert body["job_id"] == job_id
    assert snapshot(cid) == before
    assert count("JobCapture") == 2
    assert count("Job") == 1


def test_confirmed_match_keeps_todays_behaviour(client):
    cid = add_capture(user_confirmed=True)
    job_id = add_job(created_from_capture_id=cid)
    before = snapshot(cid)

    body = client.post("/captures", json=payload()).json()

    assert body["id"] != cid
    assert body.get("filled_in", False) is False
    assert body["job_reused"] is True
    assert body["job_id"] == job_id
    assert snapshot(cid) == before
    assert count("Job") == 1


def test_unconfirmed_hand_capture_match_is_not_filled_in(client):
    cid = add_capture(capture_method="browser_extension_current_page")
    before = snapshot(cid)

    body = client.post("/captures", json=payload(description_text="")).json()

    assert body["id"] != cid
    assert body.get("filled_in", False) is False
    assert snapshot(cid) == before
    assert count("JobCapture") == 2


def test_dismissed_hand_capture_match_is_not_blocked(client):
    cid = add_capture(
        capture_method="browser_extension_current_page", dismissed_at=T1
    )
    before = snapshot(cid)

    r = client.post("/captures", json=payload())

    assert r.status_code == 201, r.text
    assert r.json()["id"] != cid
    assert snapshot(cid) == before
    assert count("JobCapture") == 2


# ---- confirm links to an existing Job ----


def test_confirm_links_to_existing_job_by_canonical_url(client):
    cid = add_capture(description_text="Alert text.")
    job_id = add_job()

    r = client.post(f"/captures/{cid}/confirm")

    assert r.status_code == 201, r.text
    body = r.json()
    assert body["id"] == job_id
    assert body["title"] == "Existing Title"
    assert body["created_from_capture_id"] is None
    assert count("Job") == 1
    assert snapshot(cid)["user_confirmed"] is True


def test_confirm_links_to_existing_job_by_key_with_different_url(client):
    cid = add_capture(description_text="Alert text.")
    other = "https://www.linkedin.com/jobs/view/4000000001?alt=1"
    job_id = add_job(
        external_url=other, source_url=other, canonical_url=other
    )

    r = client.post(f"/captures/{cid}/confirm")

    assert r.status_code == 201, r.text
    assert r.json()["id"] == job_id
    assert count("Job") == 1


def test_confirm_links_even_when_capture_has_no_description(client):
    cid = add_capture(description_text="")
    job_id = add_job()

    r = client.post(f"/captures/{cid}/confirm")

    assert r.status_code == 201, r.text
    assert r.json()["id"] == job_id
    assert count("Job") == 1


def test_confirm_edited_url_links_to_job_for_that_url(client):
    cid = add_capture(
        external_job_id=None,
        source_platform="company_site",
        description_text="Alert text.",
        external_url="https://example.com/jobs/a",
        source_url="https://example.com/jobs/a",
        canonical_url="https://example.com/jobs/a",
    )
    job_url = "https://example.com/jobs/b"
    job_id = add_job(
        source_platform="company_site",
        external_job_id=None,
        external_url=job_url,
        source_url=job_url,
        canonical_url=job_url,
    )

    r = client.post(
        f"/captures/{cid}/confirm", json={"external_url": job_url}
    )

    assert r.status_code == 201, r.text
    assert r.json()["id"] == job_id
    assert count("Job") == 1


def test_reconfirm_after_key_link_returns_same_job(client):
    cid = add_capture(description_text="Alert text.")
    other = "https://www.linkedin.com/jobs/view/4000000001?alt=1"
    job_id = add_job(
        external_url=other, source_url=other, canonical_url=other
    )

    first = client.post(f"/captures/{cid}/confirm")
    second = client.post(f"/captures/{cid}/confirm")

    assert first.status_code == 201
    assert second.status_code == 201, second.text
    assert second.json()["id"] == first.json()["id"] == job_id
    assert count("Job") == 1


def test_confirm_without_existing_job_creates_one(client):
    cid = add_capture(description_text="Alert text.")

    r = client.post(f"/captures/{cid}/confirm")

    assert r.status_code == 201, r.text
    assert r.json()["created_from_capture_id"] == cid
    assert count("Job") == 1


def test_confirm_dismissed_capture_with_existing_job_still_409(client):
    cid = add_capture(description_text="Alert text.", dismissed_at=T1)
    add_job()

    r = client.post(f"/captures/{cid}/confirm")

    assert r.status_code == 409
    assert snapshot(cid)["user_confirmed"] is False
    assert count("Job") == 1


# ---- constants stay in step with the producers ----


def _module_constants(rel_path: str) -> dict[str, str]:
    tree = ast.parse((BACKEND / rel_path).read_text())
    out: dict[str, str] = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            out[node.targets[0].id] = node.value.value
    return out


def test_software_capture_methods_match_discovery_constants():
    tree = ast.parse((BACKEND / "app/routers/captures.py").read_text())
    literal: tuple[str, ...] | None = None
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "_SOFTWARE_CAPTURE_METHODS"
        ):
            literal = tuple(ast.literal_eval(node.value))
    assert literal is not None

    discovery = _module_constants("app/discovery.py")
    alerts = _module_constants("app/gmail_job_alerts.py")
    chat = _module_constants("app/chat_jobs.py")
    assert set(literal) == {
        chat["CAPTURE_METHOD"],
        chat["JOBIFY_CAPTURE_METHOD"],
        discovery["CAPTURE_METHOD"],
        discovery["AGGREGATOR_CAPTURE_METHOD"],
        discovery["OPERATOR_IMPORT"],
        alerts["CAPTURE_METHOD"],
    }
