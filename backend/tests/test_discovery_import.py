"""Tests for ``POST /discovery/import``: externally found postings filed as captures.

No test reaches the network: an autouse guard makes socket connections and the
board fetcher raise. Test data is invented (Example Corp, example.com, made-up
job ids).

The discovery modules are rebound to each test's database by the
``discovery_client`` fixture, so nothing from ``app`` is imported at module
level here (see ``test_discovery_run.py``).
"""

from __future__ import annotations

import ast
import importlib
import json
import socket
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import job_boards

UTC = timezone.utc
NOW = datetime(2025, 3, 1, 12, 0, 0, tzinfo=UTC)
LINKEDIN_BASE = 4000000000
LABEL = "Example saved search"

DIAGNOSTIC_KEYS = {"discovery_run_id", "source_label", "posted_at"}
RESULT_KEYS = {
    "source_id",
    "provider",
    "board_token",
    "company_name",
    "fetched",
    "filtered_out",
    "duplicate",
    "created",
    "over_limit",
    "error_kind",
    "error",
}


# ---------------------------------------------------------------------------
# Guard, fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail loudly on any socket use or board fetch."""
    hits: list[str] = []

    def blocked(*args, **kwargs):
        hits.append("blocked")
        raise AssertionError("network access attempted in a discovery import test")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(job_boards, "_default_opener", blocked)
    monkeypatch.setattr(job_boards, "fetch_postings", blocked)
    yield hits
    assert not hits, "a test tried to reach the network"


@pytest.fixture()
def discovery_client(request):
    """Fresh client whose discovery modules are bound to this test's database."""
    for mod_name in (
        "app.discovery",
        "app.routers.discovery",
        "app.discovery_settings",
    ):
        sys.modules.pop(mod_name, None)
    return request.getfixturevalue("client")


def _mod(name: str):
    return importlib.import_module(name)


def session():
    return sys.modules["app.db"].SessionLocal()


def li_id(n: int) -> str:
    return str(LINKEDIN_BASE + n)


def li_url(n: int, suffix: str = "") -> str:
    return f"https://www.linkedin.com/jobs/view/{li_id(n)}{suffix}"


def item(n: int = 1, **overrides) -> dict:
    base = {
        "source_platform": "linkedin",
        "external_job_id": li_id(n),
        "title": f"Engineer {n}",
        "external_url": li_url(n, "/?trackingId=abc&refId=def&trk=x"),
        "company": "Example Corp",
        "location": "Example City",
        "description_text": f"Build things {n}.",
        "posted_at": None,
    }
    base.update(overrides)
    return base


def body(*items, label=LABEL, **extra) -> dict:
    return {"source_label": label, "postings": list(items), **extra}


def post_import(client, *items, **kwargs):
    return client.post("/discovery/import", json=body(*items, **kwargs))


def set_filters(client, **filters):
    r = client.put("/discovery/filters", json=filters)
    assert r.status_code == 200, r.text


def captures(**filters):
    models = _mod("app.models")
    with session() as db:
        q = db.query(models.JobCapture)
        for key, value in filters.items():
            q = q.filter(getattr(models.JobCapture, key) == value)
        return q.order_by(models.JobCapture.created_at, models.JobCapture.id).all()


def count(model_name: str) -> int:
    models = _mod("app.models")
    with session() as db:
        return db.query(getattr(models, model_name)).count()


def add_capture(**overrides) -> str:
    models = _mod("app.models")
    base = dict(
        source_platform="linkedin",
        capture_method="browser_extension_current_page",
        external_url="https://example.com/other/1",
        canonical_url="https://example.com/other/1",
        external_job_id=None,
        description_text="x",
        user_confirmed=False,
    )
    base.update(overrides)
    with session() as db:
        row = models.JobCapture(**base)
        db.add(row)
        db.commit()
        return row.id


def add_job(**overrides) -> str:
    models = _mod("app.models")
    base = dict(
        source_platform="linkedin",
        external_url="https://example.com/other/2",
        canonical_url="https://example.com/other/2",
        external_job_id=None,
        company="Example Corp",
        title="Existing",
        description_text="x",
    )
    base.update(overrides)
    with session() as db:
        row = models.Job(**base)
        db.add(row)
        db.commit()
        return row.id


def add_run(status="running", started_at=NOW, trigger="manual") -> str:
    models = _mod("app.models")
    with session() as db:
        row = models.DiscoveryRun(trigger=trigger, status=status, started_at=started_at)
        db.add(row)
        db.commit()
        return row.id


def run_row(run_id: str) -> dict:
    models = _mod("app.models")
    with session() as db:
        row = db.get(models.DiscoveryRun, run_id)
        return {"status": row.status, "finished_at": row.finished_at}


def snapshot(rows) -> list[dict]:
    return [{c.name: getattr(r, c.name) for c in r.__table__.columns} for r in rows]


def only_result(data: dict) -> dict:
    [res] = data["source_results"]
    return res


def assert_invariant(res: dict):
    assert res["fetched"] == (
        res["filtered_out"] + res["duplicate"] + res["created"] + res["over_limit"]
    ), res


def import_items(*payloads: dict):
    """Validate payload dicts through the request model; return the items."""
    schemas = _mod("app.schemas")
    return schemas.DiscoveryImportRequest(**body(*payloads)).postings


# ---------------------------------------------------------------------------
# Filing
# ---------------------------------------------------------------------------


def test_import_files_new_postings_as_unconfirmed_operator_import_captures(
    discovery_client,
):
    posted = "2025-02-01T10:00:00Z"
    r = post_import(
        discovery_client,
        item(1, posted_at=posted),
        item(2, external_url=f"https://www.linkedin.com/jobs/search/?currentJobId={li_id(2)}&keywords=x"),
        item(3, external_url=li_url(3)),
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert len(data["id"]) == 36
    assert data["trigger"] == "import"
    assert data["status"] == "completed"
    assert data["finished_at"] is not None
    res = only_result(data)
    assert set(res) == RESULT_KEYS
    assert res["source_id"] is None
    assert res["board_token"] is None
    assert res["provider"] == "operator_import"
    assert res["company_name"] == LABEL
    assert (res["fetched"], res["created"]) == (3, 3)
    assert (res["filtered_out"], res["duplicate"], res["over_limit"]) == (0, 0, 0)
    assert res["error_kind"] is None and res["error"] is None
    assert data["totals"] == {
        "fetched": 3,
        "filtered_out": 0,
        "duplicate": 0,
        "created": 3,
        "over_limit": 0,
        "sources": 1,
        "errors": 0,
    }

    rows = {row.external_job_id: row for row in captures()}
    assert set(rows) == {li_id(1), li_id(2), li_id(3)}
    for n in (1, 2, 3):
        row = rows[li_id(n)]
        assert row.source_platform == "linkedin"
        assert row.capture_method == "operator_import"
        assert row.source_url == li_url(n)
        assert row.canonical_url == li_url(n)
        assert row.external_url == li_url(n)
        assert row.company == "Example Corp"
        assert row.title == f"Engineer {n}"
        assert row.location == "Example City"
        assert row.description_text == f"Build things {n}."
        assert row.application_method is None
        assert row.raw_text is None
        assert row.page_title is None
        assert row.page_text is None
        assert row.selected_text is None
        assert row.user_confirmed is False
        assert row.dismissed_at is None
        diags = json.loads(row.diagnostics_json)
        assert set(diags) == DIAGNOSTIC_KEYS
        assert diags["discovery_run_id"] == data["id"]
        assert diags["source_label"] == LABEL
    assert datetime.fromisoformat(json.loads(rows[li_id(1)].diagnostics_json)["posted_at"]) == (
        datetime(2025, 2, 1, 10, 0, tzinfo=UTC)
    )
    assert json.loads(rows[li_id(2)].diagnostics_json)["posted_at"] is None
    assert count("Job") == 0


def test_import_naive_posted_at_is_taken_as_utc(discovery_client):
    r = post_import(discovery_client, item(1, posted_at="2025-02-01T10:00:00"))
    assert r.status_code == 201, r.text
    [row] = captures()
    posted = datetime.fromisoformat(json.loads(row.diagnostics_json)["posted_at"])
    assert posted == datetime(2025, 2, 1, 10, 0, tzinfo=UTC)
    assert posted.tzinfo is not None


def test_import_missing_optional_fields_store_null_and_empty_description(
    discovery_client,
):
    minimal = {
        "source_platform": "linkedin",
        "external_job_id": li_id(5),
        "title": "Engineer 5",
        "external_url": li_url(5),
    }
    r = post_import(discovery_client, minimal)
    assert r.status_code == 201, r.text
    [row] = captures()
    assert row.company is None
    assert row.location is None
    assert row.description_text == ""
    assert json.loads(row.diagnostics_json)["posted_at"] is None


def test_import_blank_optional_text_is_stored_as_null_and_text_is_trimmed(
    discovery_client,
):
    r = post_import(
        discovery_client,
        item(1, title="  Engineer 1  ", company="   ", location=""),
    )
    assert r.status_code == 201, r.text
    [row] = captures()
    assert row.title == "Engineer 1"
    assert row.company is None
    assert row.location is None


def test_import_label_is_trimmed_in_run_record_and_diagnostics(discovery_client):
    r = post_import(discovery_client, item(1), label="  Example saved search  ")
    assert r.status_code == 201, r.text
    assert only_result(r.json())["company_name"] == LABEL
    [row] = captures()
    assert json.loads(row.diagnostics_json)["source_label"] == LABEL


def test_import_greenhouse_item_strips_tracking_and_dedupes_by_prefixed_id(
    discovery_client,
):
    add_capture(
        source_platform="greenhouse",
        capture_method="ats_board_poll",
        external_job_id="example-co:77",
        canonical_url="https://example.com/example-co/jobs/77",
        external_url="https://example.com/example-co/jobs/77",
    )
    existing = snapshot(captures())
    gh_known = item(
        1,
        source_platform="greenhouse",
        external_job_id="example-co:77",
        external_url="https://example.com/example-co/jobs/other-url",
    )
    gh_new = item(
        2,
        source_platform="greenhouse",
        external_job_id="example-co:78",
        external_url="https://example.com/example-co/jobs/78?utm_source=x&gh_jid=78",
    )
    r = post_import(discovery_client, gh_known, gh_new)
    assert r.status_code == 201, r.text
    res = only_result(r.json())
    assert (res["duplicate"], res["created"]) == (1, 1)
    [new] = captures(capture_method="operator_import")
    assert new.source_platform == "greenhouse"
    assert new.external_job_id == "example-co:78"
    assert new.canonical_url == "https://example.com/example-co/jobs/78?gh_jid=78"
    assert new.source_url == new.canonical_url == new.external_url
    assert snapshot(captures(capture_method="ats_board_poll")) == existing


@pytest.mark.parametrize("platform", ["lever", "ashby"])
def test_import_accepts_other_ats_platforms(discovery_client, platform):
    r = post_import(
        discovery_client,
        item(
            1,
            source_platform=platform,
            external_job_id="example-co:abc-1",
            external_url="https://example.com/example-co/abc-1",
        ),
    )
    assert r.status_code == 201, r.text
    [row] = captures()
    assert row.source_platform == platform


def test_import_text_is_never_cut_at_the_column_limits(discovery_client):
    r = post_import(
        discovery_client,
        item(1, title="t" * 512, company="c" * 512, location="l" * 512),
    )
    assert r.status_code == 201, r.text
    [row] = captures()
    assert (len(row.title), len(row.company), len(row.location)) == (512, 512, 512)


# ---------------------------------------------------------------------------
# Dedupe
# ---------------------------------------------------------------------------


def test_import_same_list_twice_files_nothing_second_time(discovery_client):
    items = [item(1), item(2), item(3)]
    first = post_import(discovery_client, *items)
    assert only_result(first.json())["created"] == 3
    before = snapshot(captures())

    second = post_import(discovery_client, *items)
    assert second.status_code == 201, second.text
    res = only_result(second.json())
    assert res["created"] == 0
    assert res["duplicate"] == res["fetched"] == 3
    assert snapshot(captures()) == before
    assert count("DiscoveryRun") == 2


def test_import_duplicate_of_dismissed_capture_by_id_and_by_canonical_url(
    discovery_client,
):
    by_id = add_capture(
        external_job_id=li_id(11),
        canonical_url="https://example.com/dismissed/by-id",
        external_url="https://example.com/dismissed/by-id",
        dismissed_at=NOW,
    )
    by_url = add_capture(
        external_job_id=None,
        canonical_url=li_url(12),
        external_url=li_url(12),
        dismissed_at=NOW,
    )
    before = snapshot(captures())
    r = post_import(discovery_client, item(11), item(12), item(13))
    assert r.status_code == 201, r.text
    res = only_result(r.json())
    assert (res["duplicate"], res["created"]) == (2, 1)
    assert_invariant(res)
    after = {row.id: row for row in captures()}
    for row in before:
        if row["id"] in (by_id, by_url):
            assert snapshot([after[row["id"]]]) == [row]
    assert after[by_id].dismissed_at is not None
    assert after[by_url].dismissed_at is not None


@pytest.mark.parametrize(
    "job",
    [
        {"canonical_url": li_url(21)},
        {"external_url": li_url(21)},
        {"external_job_id": li_id(21)},
    ],
    ids=["canonical_url", "external_url", "external_job_id"],
)
def test_import_duplicate_of_existing_job(discovery_client, job):
    fields = {"canonical_url": None, "external_url": None, "external_job_id": None}
    fields.update(job)
    job_id = add_job(**fields)
    models = _mod("app.models")
    with session() as db:
        before = snapshot([db.get(models.Job, job_id)])
    r = post_import(discovery_client, item(21))
    assert r.status_code == 201, r.text
    res = only_result(r.json())
    assert (res["duplicate"], res["created"]) == (1, 0)
    assert captures() == []
    with session() as db:
        assert snapshot([db.get(models.Job, job_id)]) == before


def test_import_extension_capture_with_null_external_job_id_dedupes_by_url_only(
    discovery_client,
):
    add_capture(
        external_job_id=None,
        canonical_url=li_url(31),
        external_url=li_url(31),
    )
    r = post_import(discovery_client, item(31), item(32))
    assert r.status_code == 201, r.text
    res = only_result(r.json())
    assert (res["duplicate"], res["created"]) == (1, 1)


def test_import_duplicates_within_one_request_file_once(discovery_client):
    r = post_import(discovery_client, item(1), item(1), item(1, title="Other title"))
    assert r.status_code == 201, r.text
    res = only_result(r.json())
    assert (res["fetched"], res["created"], res["duplicate"]) == (3, 1, 2)
    assert len(captures()) == 1


def test_import_same_id_under_another_platform_is_not_duplicate(discovery_client):
    add_capture(
        source_platform="greenhouse",
        external_job_id=li_id(1),
        canonical_url="https://example.com/gh/1",
        external_url="https://example.com/gh/1",
    )
    r = post_import(discovery_client, item(1))
    assert only_result(r.json())["created"] == 1


# ---------------------------------------------------------------------------
# Filters and cap
# ---------------------------------------------------------------------------


def test_import_exclude_keyword_counts_filtered(discovery_client):
    set_filters(discovery_client, exclude_keywords=["intern"])
    r = post_import(discovery_client, item(1, title="Intern Engineer"), item(2))
    res = only_result(r.json())
    assert (res["filtered_out"], res["created"]) == (1, 1)
    assert_invariant(res)
    assert [row.external_job_id for row in captures()] == [li_id(2)]


def test_import_include_keyword_matches_title_when_description_missing(
    discovery_client,
):
    set_filters(discovery_client, include_keywords=["python"])
    no_description = {
        "source_platform": "linkedin",
        "external_job_id": li_id(2),
        "title": "Backend Engineer",
        "external_url": li_url(2),
    }
    r = post_import(
        discovery_client,
        item(1, title="Python Engineer", description_text=None),
        no_description,
        item(3, title="Engineer", description_text="Some python work."),
    )
    res = only_result(r.json())
    assert (res["created"], res["filtered_out"]) == (2, 1)
    assert {row.external_job_id for row in captures()} == {li_id(1), li_id(3)}


def test_import_exclude_keyword_in_missing_description_cannot_exclude(
    discovery_client,
):
    set_filters(discovery_client, exclude_keywords=["sales"])
    r = post_import(discovery_client, item(1, description_text=None))
    assert only_result(r.json())["created"] == 1


@pytest.mark.parametrize("location", [None, ""])
def test_import_null_location_fails_location_filter_even_with_remote_ok(
    discovery_client, location
):
    set_filters(discovery_client, locations=["example city"], remote_ok=True)
    r = post_import(
        discovery_client,
        item(1, location=location),
        item(2, location="Example City, XX"),
        item(3, location="Remote"),
    )
    res = only_result(r.json())
    assert (res["created"], res["filtered_out"]) == (1, 2)
    assert [row.external_job_id for row in captures()] == [li_id(2)]


def test_import_respects_max_new_per_run_and_invariant(discovery_client):
    set_filters(discovery_client, max_new_per_run=2)
    r = post_import(discovery_client, item(1), item(2), item(3))
    res = only_result(r.json())
    assert (res["created"], res["over_limit"]) == (2, 1)
    assert_invariant(res)
    assert len(captures()) == 2


def test_import_order_is_filter_then_dedupe_then_cap(discovery_client):
    set_filters(discovery_client, max_new_per_run=1, exclude_keywords=["intern"])
    add_capture(
        external_job_id=li_id(2),
        canonical_url=li_url(2),
        external_url=li_url(2),
    )
    r = post_import(
        discovery_client,
        item(1, title="Intern"),
        item(2),
        item(3),
        item(4),
    )
    res = only_result(r.json())
    assert (res["filtered_out"], res["duplicate"], res["created"], res["over_limit"]) == (
        1,
        1,
        1,
        1,
    )
    assert_invariant(res)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

LONG_URL = "https://example.com/" + "a" * 2030

INVALID_ITEMS = {
    "ftp_scheme": item(2, source_platform="greenhouse", external_url="ftp://example.com/x"),
    "javascript_scheme": item(2, external_url="javascript:alert(1)"),
    "no_host": item(2, source_platform="greenhouse", external_url="https://"),
    "relative_url": item(2, source_platform="greenhouse", external_url="/jobs/view/1"),
    "unknown_field": item(2, salary="1"),
    "unknown_platform": item(2, source_platform="indeed"),
    "uppercase_platform": item(2, source_platform="LinkedIn"),
    "linkedin_non_digit_id": item(2, external_job_id="abc123"),
    "linkedin_id_with_prefix": item(2, external_job_id="linkedin:123"),
    "linkedin_id_mismatch": item(2, external_url=li_url(99)),
    "linkedin_search_url_mismatch": item(
        2, external_url=f"https://www.linkedin.com/jobs/search/?currentJobId={li_id(99)}"
    ),
    "linkedin_url_without_id": item(
        2, external_url="https://www.linkedin.com/jobs/search/?keywords=x"
    ),
    "linkedin_platform_non_linkedin_url": item(
        2, external_url=f"https://example.com/jobs/view/{li_id(2)}"
    ),
    "int_job_id": item(2, external_job_id=4000000002),
    "empty_job_id": item(2, source_platform="greenhouse", external_job_id=" "),
    "long_job_id": item(2, source_platform="greenhouse", external_job_id="x" * 257),
    "empty_title": item(2, title="  "),
    "long_title": item(2, title="t" * 513),
    "long_company": item(2, company="c" * 513),
    "long_location": item(2, location="l" * 513),
    "long_url": item(2, source_platform="greenhouse", external_url=LONG_URL),
    "long_description": item(2, description_text="d" * 100_001),
    "bad_posted_at": item(2, posted_at="yesterday"),
    "missing_title": {k: v for k, v in item(2).items() if k != "title"},
    "missing_url": {k: v for k, v in item(2).items() if k != "external_url"},
    "missing_platform": {k: v for k, v in item(2).items() if k != "source_platform"},
    "missing_job_id": {k: v for k, v in item(2).items() if k != "external_job_id"},
}


@pytest.mark.parametrize("bad", list(INVALID_ITEMS), ids=list(INVALID_ITEMS))
def test_import_invalid_item_rejects_whole_request(discovery_client, bad):
    # The bad item comes after valid ones that would otherwise be filed.
    r = post_import(discovery_client, item(1), item(3), INVALID_ITEMS[bad])
    assert r.status_code == 422, r.text
    assert count("JobCapture") == 0
    assert count("DiscoveryRun") == 0


def test_import_description_at_the_cap_is_accepted(discovery_client):
    r = post_import(discovery_client, item(1, description_text="d" * 100_000))
    assert r.status_code == 201, r.text
    [row] = captures()
    assert len(row.description_text) == 100_000


@pytest.mark.parametrize(
    "request_body",
    [
        {"source_label": LABEL, "postings": []},
        {"source_label": "", "postings": [item(1)]},
        {"source_label": "   ", "postings": [item(1)]},
        {"source_label": "x" * 121, "postings": [item(1)]},
        {"postings": [item(1)]},
        {"source_label": LABEL},
        {"source_label": LABEL, "postings": [item(1)], "dry_run": True},
        {"source_label": LABEL, "postings": [item(1)], "source_platform": "linkedin"},
    ],
    ids=[
        "no_items",
        "empty_label",
        "blank_label",
        "long_label",
        "missing_label",
        "missing_postings",
        "unknown_top_level_field",
        "item_field_at_top_level",
    ],
)
def test_import_invalid_request_is_rejected(discovery_client, request_body):
    r = discovery_client.post("/discovery/import", json=request_body)
    assert r.status_code == 422, r.text
    assert count("JobCapture") == 0
    assert count("DiscoveryRun") == 0


def test_import_label_at_the_limit_is_accepted(discovery_client):
    r = post_import(discovery_client, item(1), label="x" * 120)
    assert r.status_code == 201, r.text


def test_import_201_items_is_rejected_and_200_is_accepted(discovery_client):
    many = [item(n) for n in range(1, 202)]
    r = post_import(discovery_client, *many)
    assert r.status_code == 422, r.text
    assert count("JobCapture") == 0
    assert count("DiscoveryRun") == 0

    set_filters(discovery_client, max_new_per_run=1000)
    r = post_import(discovery_client, *many[:200])
    assert r.status_code == 201, r.text
    assert only_result(r.json())["created"] == 200


# ---------------------------------------------------------------------------
# Run lock, recovery and failure
# ---------------------------------------------------------------------------


def test_import_returns_409_while_fresh_run_running_with_same_detail_as_board_run(
    discovery_client,
):
    running = add_run("running", started_at=datetime.now(UTC) - timedelta(minutes=1))
    board_run = discovery_client.post("/discovery/run")
    assert board_run.status_code == 409
    r = post_import(discovery_client, item(1))
    assert r.status_code == 409, r.text
    assert r.json() == board_run.json()
    assert r.json()["detail"] == {
        "message": "A discovery run is already in progress",
        "run_id": running,
    }
    assert captures() == []
    assert count("DiscoveryRun") == 1
    assert run_row(running)["status"] == "running"


def test_import_recovers_stale_running_row(discovery_client):
    stale = add_run("running", started_at=datetime.now(UTC) - timedelta(hours=3))
    r = post_import(discovery_client, item(1))
    assert r.status_code == 201, r.text
    assert run_row(stale)["status"] == "failed"
    assert len(captures()) == 1


def test_import_and_board_run_share_lock_when_lock_is_held(discovery_client):
    discovery = _mod("app.discovery")
    assert discovery._RUN_LOCK.acquire(blocking=False)
    try:
        r = post_import(discovery_client, item(1))
    finally:
        discovery._RUN_LOCK.release()
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["message"] == "A discovery run is already in progress"
    assert captures() == []
    assert count("DiscoveryRun") == 0
    # Released again: the next import goes ahead.
    assert post_import(discovery_client, item(1)).status_code == 201


def test_import_inside_a_board_run_is_rejected(discovery_client):
    discovery = _mod("app.discovery")
    models = _mod("app.models")
    with session() as db:
        src = models.DiscoverySource(
            provider="greenhouse", board_token="example-co", company_name="Example Corp"
        )
        db.add(src)
        db.commit()
    items = import_items(item(1))
    seen = {}

    def fetch(provider, board_token, **kwargs):
        with session() as db:
            try:
                discovery.import_postings(db, source_label=LABEL, items=items, now=NOW)
            except discovery.DiscoveryRunInProgress as exc:
                seen["error"] = exc
        return job_boards.BoardFetchResult(ok=True)

    with session() as db:
        result = discovery.run_discovery(db, fetch=fetch, now=NOW)
        assert result.status == "completed"
    assert "error" in seen
    assert captures() == []
    assert count("DiscoveryRun") == 1


def test_import_failure_mid_filing_marks_run_failed_and_rolls_back_all_captures(
    discovery_client, monkeypatch
):
    discovery = _mod("app.discovery")
    real = discovery.capture_from_intake
    state = {"calls": 0}

    def boom(*args, **kwargs):
        state["calls"] += 1
        if state["calls"] == 2:
            raise RuntimeError("unexpected")
        return real(*args, **kwargs)

    monkeypatch.setattr(discovery, "capture_from_intake", boom)
    r = post_import(discovery_client, item(1), item(2), item(3))
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["status"] == "failed"
    assert data["finished_at"] is not None
    assert data["source_results"] == []
    assert run_row(data["id"])["status"] == "failed"
    assert captures() == []

    monkeypatch.setattr(discovery, "capture_from_intake", real)
    again = post_import(discovery_client, item(1), item(2), item(3))
    assert again.status_code == 201, again.text
    assert again.json()["status"] == "completed"
    assert len(captures()) == 3


def test_run_discovery_rejects_import_trigger(discovery_client):
    discovery = _mod("app.discovery")
    with session() as db:
        with pytest.raises(ValueError):
            discovery.run_discovery(db, trigger="import", fetch=lambda p, t: None, now=NOW)
    assert count("DiscoveryRun") == 0
    assert captures() == []


def test_run_intake_rejects_board_triggers_and_unknown_triggers(discovery_client):
    discovery = _mod("app.discovery")
    for trigger in ("manual", "scheduled", "cron", ""):
        with session() as db:
            with pytest.raises(ValueError):
                discovery.run_intake(
                    db,
                    trigger=trigger,
                    capture_method="operator_import",
                    label=LABEL,
                    collect=lambda: [],
                    now=NOW,
                )
    assert count("DiscoveryRun") == 0


def test_run_intake_collect_failure_gives_a_failed_run_and_files_nothing(
    discovery_client,
):
    discovery = _mod("app.discovery")

    def collect():
        raise RuntimeError("source unavailable")

    with session() as db:
        result = discovery.run_intake(
            db,
            trigger="import",
            capture_method="operator_import",
            label=LABEL,
            collect=collect,
            now=NOW,
        )
        assert result.status == "failed"
        assert result.finished_at is not None
    assert captures() == []


def test_run_intake_reports_outcomes_to_on_filed(discovery_client):
    set_filters(discovery_client, max_new_per_run=1, exclude_keywords=["intern"])
    add_capture(
        external_job_id=li_id(2),
        canonical_url=li_url(2),
        external_url=li_url(2),
    )
    discovery = _mod("app.discovery")
    seen = {}
    items = import_items(item(1, title="Intern"), item(2), item(3), item(4))
    with session() as db:
        discovery.run_intake(
            db,
            trigger="import",
            capture_method="operator_import",
            label=LABEL,
            collect=lambda: [discovery._intake_from_item(i, LABEL) for i in items],
            now=NOW,
            on_filed=lambda outcomes: seen.update(outcomes=list(outcomes)),
        )
    assert seen["outcomes"] == ["filtered_out", "duplicate", "created", "over_limit"]


# ---------------------------------------------------------------------------
# Run history, side effects
# ---------------------------------------------------------------------------


def test_list_and_get_runs_include_import_run_with_null_source_fields(
    discovery_client,
):
    created = post_import(discovery_client, item(1)).json()
    listed = discovery_client.get("/discovery/runs")
    assert listed.status_code == 200, listed.text
    assert [d["id"] for d in listed.json()] == [created["id"]]
    assert listed.json()[0]["trigger"] == "import"
    got = discovery_client.get(f"/discovery/runs/{created['id']}")
    assert got.status_code == 200, got.text
    assert got.json() == created
    res = only_result(got.json())
    assert res["source_id"] is None and res["board_token"] is None


def test_board_run_response_keeps_string_source_id_and_board_token(discovery_client):
    models = _mod("app.models")
    with session() as db:
        src = models.DiscoverySource(
            provider="greenhouse", board_token="example-co", company_name="Example Corp"
        )
        db.add(src)
        db.commit()
        source_id = src.id
    router = _mod("app.routers.discovery")
    discovery_client.app.dependency_overrides[router.get_board_fetcher] = lambda: (
        lambda provider, token, **kw: job_boards.BoardFetchResult(ok=True)
    )
    try:
        r = discovery_client.post("/discovery/run")
    finally:
        discovery_client.app.dependency_overrides.clear()
    assert r.status_code == 201, r.text
    res = only_result(r.json())
    assert set(res) == RESULT_KEYS
    assert res["source_id"] == source_id
    assert res["board_token"] == "example-co"


def test_import_makes_no_network_request(discovery_client, no_network):
    r = post_import(discovery_client, item(1), item(2))
    assert r.status_code == 201, r.text
    assert no_network == []


def test_imported_capture_is_listed_unconfirmed_and_only_confirm_creates_job(
    discovery_client,
):
    # A complete posting (company, title, description) must still not be
    # auto-confirmed: import never goes through POST /captures.
    r = post_import(discovery_client, item(1))
    assert r.status_code == 201, r.text
    assert count("Job") == 0
    [cap] = discovery_client.get("/captures").json()
    assert cap["capture_method"] == "operator_import"
    assert cap["user_confirmed"] is False
    assert cap["job_id"] is None

    confirm = discovery_client.post(f"/captures/{cap['id']}/confirm")
    assert confirm.status_code == 201, confirm.text
    assert count("Job") == 1


def test_discovery_router_does_not_reach_the_capture_auto_confirm_path():
    app_dir = Path(__file__).resolve().parents[1] / "app"
    for name in ("discovery.py", "routers/discovery.py"):
        tree = ast.parse((app_dir / name).read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        imported = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                imported.add(n.module or "")
                imported |= {a.name for a in n.names}
            elif isinstance(n, ast.Import):
                imported |= {a.name for a in n.names}
        assert "create_capture" not in names, name
        assert "_is_complete" not in names, name
        assert not any("captures" in i for i in imported), name
        for n in ast.walk(tree):
            if isinstance(n, ast.Call):
                func = n.func
                callee = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                assert callee != "Job", f"{name} must never construct a Job"
