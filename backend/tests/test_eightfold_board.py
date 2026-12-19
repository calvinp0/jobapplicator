"""The Eightfold careers-site fetcher (Microsoft, NVIDIA).

No test reaches the network: every fetch takes a fake opener.
"""

from __future__ import annotations

import io
import json
import urllib.error
from urllib.parse import parse_qs, urlsplit

import pytest

from app import job_boards
from app.job_boards import fetch_postings

TOKEN = "apply.careers.example.com/example.com"


def job(n: int, **over) -> dict:
    return {
        "id": 1000 + n,
        "displayJobId": f"JR{n}",
        "name": f"Engineer {n}",
        "locations": ["Israel, Haifa"],
        "postedTs": 1796385534,
        "positionUrl": f"/careers/job/{1000 + n}",
        **over,
    }


class Site:
    def __init__(self, results, fail_at=None):
        self.results = results  # (query, location) -> list of jobs
        self.requests: list[tuple[str, dict]] = []
        self.pauses: list[float] = []
        self.fail_at = fail_at

    def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)

    def open(self, request, timeout=None):
        parts = urlsplit(request.full_url)
        params = {k: v[0] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
        self.requests.append((parts.path, params))
        if self.fail_at == len(self.requests):
            raise urllib.error.HTTPError(request.full_url, 429, "Too Many", {}, None)
        if parts.path.endswith("/position_details"):
            body = {"data": {"jobDescription": f"<p>About <b>{params['position_id']}</b></p>"}}
        else:
            jobs = self.results.get((params["query"], params["location"]), [])
            start = int(params["start"])
            body = {"data": {"count": len(jobs), "positions": jobs[start : start + 10]}}
        response = io.BytesIO(json.dumps(body).encode())
        response.status = 200
        response.__enter__ = lambda *a: response
        response.__exit__ = lambda *a: False
        return response


def fetch(site, **kwargs):
    return fetch_postings("eightfold", TOKEN, opener=site, sleep=site.sleep, **kwargs)


def test_token_is_host_and_domain():
    assert job_boards.normalize_eightfold_token(" Jobs.Example.com/Example.com ") == "jobs.example.com/example.com"
    for bad in ("jobs.example.com", "https://jobs.example.com/example.com", "a/b", "x.com/y.com/z", None):
        with pytest.raises(ValueError):
            job_boards.normalize_eightfold_token(bad)


def test_searches_each_keyword_in_the_place_with_most_jobs_and_pages_through():
    twelve = [job(n) for n in range(12)]
    site = Site(
        {
            ("", "israel"): twelve,
            ("", "haifa"): twelve[:3],
            ("", "worldwide"): [job(n, locations=["US, CA, Santa Clara"]) for n in range(50, 90)],
            ("python", "israel"): twelve,
            ("hpc", "israel"): [job(3), job(40, displayJobId=None, atsJobId=None), {"id": "x"}, "junk"],
        }
    )
    result = fetch(site, locations=["haifa", "worldwide", "israel", "norway"], keywords=["python", "hpc"])

    assert result.ok
    ids = [p.external_job_id for p in result.postings]
    assert ids == [f"JR{n}" for n in range(12)] + ["1040"]
    first = result.postings[0]
    assert first.provider == "eightfold" and first.title == "Engineer 0" and first.location == "Israel, Haifa"
    assert first.url == "https://apply.careers.example.com/careers?pid=1000&domain=example.com"
    assert first.posted_at is not None and first.description_text == ""
    searches = [(p["query"], p["location"], p["start"]) for path, p in site.requests]
    assert searches == [
        ("", "haifa", "0"), ("", "worldwide", "0"), ("", "israel", "0"), ("", "norway", "0"),
        ("python", "israel", "0"), ("python", "israel", "10"),
        ("hpc", "israel", "0"),
    ]
    assert all(p["domain"] == "example.com" for _, p in site.requests)
    assert site.pauses == [job_boards.EIGHTFOLD_PAUSE_SECONDS] * 6

    assert "About 1003" in result.describe(result.postings[3]) and "<b>" not in result.describe(result.postings[3])


def test_nothing_is_searched_when_no_wanted_place_has_jobs():
    site = Site({("python", ""): [job(1)]})
    result = fetch(site, locations=["norway"], keywords=["python"])
    assert result.ok and result.postings == [] and len(site.requests) == 1


def test_a_refusal_fails_the_fetch_and_stops_descriptions():
    site = Site({("", ""): [job(1)]}, fail_at=1)
    result = fetch(site)
    assert not result.ok and result.error_kind == job_boards.ERROR_RATE_LIMITED

    site = Site({("", ""): [job(1)]}, fail_at=2)
    result = fetch(site)
    assert result.ok and result.describe(result.postings[0]) == ""
    assert result.describe(result.postings[0]) == "" and len(site.requests) == 2
