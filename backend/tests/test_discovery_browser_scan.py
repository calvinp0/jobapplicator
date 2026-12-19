"""Workday sources are read by the browser extension, not by the backend."""

from __future__ import annotations

import sys

import pytest

from app import job_boards

TOKEN = "acme.wd1.myworkdayjobs.com/External"


@pytest.fixture()
def client(request):
    """A client whose discovery modules are bound to this test's database."""
    for mod_name in ("app.discovery", "app.routers.discovery", "app.discovery_settings"):
        sys.modules.pop(mod_name, None)
    return request.getfixturevalue("client")


def _job(n: int, **over) -> dict:
    job = {
        "title": f"Python Engineer {n}",
        "externalPath": f"/job/Israel-Haifa/Python-Engineer_JR{n}",
        "locationsText": "Israel, Haifa",
        "postedOn": "Posted Today",
        "bulletFields": [f"JR{n}"],
        "description": "<p>Build <b>python</b> infrastructure.</p>",
    }
    job.update(over)
    return job


def _source(client) -> dict:
    created = client.post(
        "/discovery/sources",
        json={"board_url": f"https://{TOKEN}", "company_name": "Acme"},
    )
    assert created.status_code == 201, created.text
    return created.json()


def test_browser_postings_go_through_the_modules_own_checks():
    postings = job_boards.workday_postings_from_browser(
        TOKEN,
        [
            _job(1),
            _job(1, title="Duplicate"),
            _job(2, externalPath="https://evil.example/job/x_JR2"),
            _job(3, bulletFields=[]),
            "nonsense",
            _job(4, locationsText="2 Locations", description=None),
        ],
        locations=["israel"],
        labels=["Israel, Haifa"],
    )
    assert [p.external_job_id for p in postings] == ["JR1", "JR4"]
    first, last = postings
    assert first.url == f"https://{TOKEN}/job/Israel-Haifa/Python-Engineer_JR1"
    assert "python" in first.description_text and "<b>" not in first.description_text
    assert last.location == "2 Locations (Israel, Haifa)" and last.description_text == ""
    assert job_boards.workday_postings_from_browser(TOKEN, None) == []


def test_the_backend_does_not_ask_workday_itself(client):
    source = _source(client)
    run = client.post("/discovery/run", json={"source_ids": [source["id"]]}).json()
    result = run["source_results"][0]
    assert result["error_kind"] == "needs_browser"
    assert "browser extension" in result["error"] and result["fetched"] == 0


def test_the_plan_lists_workday_sources_and_what_is_already_held(client):
    source = _source(client)
    client.post("/discovery/sources", json={"provider": "greenhouse", "board_token": "acme"})
    plan = client.get("/discovery/browser-scan/plan").json()
    assert [s["id"] for s in plan["sources"]] == [source["id"]]
    assert plan["sources"][0]["site_url"] == f"https://{TOKEN}"
    assert plan["sources"][0]["api_url"] == "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/External"
    assert plan["known_ids"] == [] and isinstance(plan["keywords"], list)

    filed = client.post(
        "/discovery/browser-scan/results",
        json={"source_id": source["id"], "jobs": [_job(1), _job(2)], "labels": ["Israel, Haifa"]},
    )
    assert filed.status_code == 200, filed.text
    assert client.get("/discovery/browser-scan/plan").json()["known_ids"] == ["JR1", "JR2"]


def test_results_are_filed_once_and_a_turned_away_browser_is_recorded(client):
    source = _source(client)
    client.put(
        "/discovery/filters",
        json={"include_keywords": ["python"], "exclude_keywords": [], "locations": ["israel"], "remote_ok": False, "max_new_per_run": 50},
    )
    body = {"source_id": source["id"], "jobs": [_job(1), _job(2, title="Chef", description="Cook.")], "labels": []}
    first = client.post("/discovery/browser-scan/results", json=body).json()["result"]
    assert (first["fetched"], first["created"], first["filtered_out"]) == (2, 1, 1)
    again = client.post("/discovery/browser-scan/results", json=body).json()["result"]
    assert (again["created"], again["duplicate"]) == (0, 1)

    stopped = client.post("/discovery/browser-scan/results", json={"source_id": source["id"], "stopped": 429}).json()["result"]
    assert stopped["error_kind"] == "rate_limited" and "HTTP 429" in stopped["error"]
    assert client.post("/discovery/browser-scan/results", json={"source_id": "nope"}).status_code == 404


def test_a_careers_site_job_already_held_from_workday_is_a_duplicate(client):
    from app import job_boards as boards

    source = _source(client)
    client.post("/discovery/browser-scan/results", json={"source_id": source["id"], "jobs": [_job(1)]})
    site = client.post(
        "/discovery/sources", json={"provider": "eightfold", "board_token": "jobs.acme.com/acme.com", "company_name": "Acme"}
    )
    assert site.status_code == 201, site.text
    assert client.post("/discovery/sources", json={"board_url": "https://jobs.nvidia.com/careers?location=Israel"}).json()[
        "board_token"
    ] == "jobs.nvidia.com/nvidia.com"

    def fake(provider, board_token, **kwargs):
        assert provider == "eightfold" and kwargs["keywords"] is not None
        postings = [
            boards._eightfold_posting({"id": 7, "displayJobId": "JR1", "name": "Python Engineer 1", "locations": ["Israel"]}, "jobs.acme.com", "acme.com"),
            boards._eightfold_posting({"id": 8, "displayJobId": "JR9", "name": "Python Engineer 9", "locations": ["Israel"]}, "jobs.acme.com", "acme.com"),
        ]
        result = boards.BoardFetchResult(ok=True, postings=postings, error=None, error_kind=None)
        result.describe = lambda posting: "python work"
        return result

    import sys

    router = sys.modules["app.routers.discovery"]
    main = sys.modules["app.main"]
    main.app.dependency_overrides[router.get_board_fetcher] = lambda: fake
    try:
        run = client.post("/discovery/run", json={"source_ids": [site.json()["id"]]}).json()
    finally:
        main.app.dependency_overrides.pop(router.get_board_fetcher, None)
    result = run["source_results"][0]
    assert (result["fetched"], result["duplicate"], result["created"]) == (2, 1, 1), result
