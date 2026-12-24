"""Companies with no board yet, and the look for one (nothing is requested here)."""

from __future__ import annotations

import sys

import pytest


@pytest.fixture()
def discovery_client(request):
    for name in ("app.discovery", "app.routers.discovery", "app.discovery_settings"):
        sys.modules.pop(name, None)
    return request.getfixturevalue("client")


def _mod(name):
    return sys.modules[name]


def _seen(company, title, method="gmail_job_alert"):
    with _mod("app.db").SessionLocal() as db:
        db.add(
            _mod("app.models").JobCapture(
                source_platform="linkedin", capture_method=method, company=company, title=title, description_text="",
                external_url="https://www.linkedin.com/jobs/view/1", source_url="https://www.linkedin.com/jobs/view/1",
            )
        )
        db.commit()


def test_companies_without_a_board_are_listed_most_jobs_first(discovery_client):
    discovery_client.post("/discovery/sources", json={"provider": "lever", "board_token": "acme", "company_name": "Acme"})
    _seen("Acme Ltd", "Engineer")
    _seen("Globex", "Analyst", "aggregator_search")
    _seen("Initech", "MLOps Engineer")
    _seen("Initech Ltd.", "Data Engineer")
    _seen("Hooli", "Engineer", "ats_board_poll")
    rows = discovery_client.get("/discovery/unwatched-companies").json()
    assert [(r["company"].split()[0], r["jobs"]) for r in rows] == [("Initech", 2), ("Globex", 1)]


def test_a_board_is_looked_for_under_the_companys_name(discovery_client):
    boards = _mod("app.job_boards")
    asked = []

    def posting(title, location):
        return boards.NormalizedPosting(
            provider="ashby", external_job_id=title, title=title, company_name="Big Example", location=location,
            remote=None, url="https://x.example", canonical_url="https://x.example", description_text="", posted_at=None,
        )

    def fetch(provider, token, **_):
        asked.append((provider, token))
        if (provider, token) == ("ashby", "big-example"):
            return boards.BoardFetchResult(ok=True, postings=[posting("Sales", "Paris"), posting("Engineer", "Tel Aviv, Israel")])
        return boards.BoardFetchResult(ok=False, postings=[], error="none", error_kind="not_found")

    router = _mod("app.routers.discovery")
    discovery_client.app.dependency_overrides[router.get_board_fetcher] = lambda: fetch
    try:
        discovery_client.put("/discovery/filters", json={"locations": ["israel"], "include_keywords": ["python"], "remote_ok": False})
        found = discovery_client.post("/discovery/find-board", json={"company": "Big Example Ltd"}).json()
    finally:
        discovery_client.app.dependency_overrides.clear()
    assert asked[:2] == [("greenhouse", "bigexample"), ("greenhouse", "big-example")]
    assert found == [
        {"provider": "ashby", "board_token": "big-example", "jobs": 2, "in_your_places": 1, "examples": ["Engineer"]}
    ]
