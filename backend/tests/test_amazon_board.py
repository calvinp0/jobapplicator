"""The Amazon careers-site fetcher (amazon.jobs).

No test reaches the network: every fetch takes a fake opener. The response
shape follows the search feed amazon.jobs' own search page reads
(``/en/search.json``); every value here is invented.
"""

from __future__ import annotations

import io
import json
import urllib.error
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from app import job_boards
from app.job_boards import fetch_postings


def job(n: int, **over) -> dict:
    return {
        "id_icims": str(3000000 + n),
        "title": f"Software Development Engineer {n}",
        "company_name": "Example Labs Ltd.",
        "normalized_location": "Haifa, ISR",
        "location": "IL, Haifa",
        "country_code": "ISR",
        "job_path": f"/en/jobs/{3000000 + n}/software-development-engineer-{n}",
        "posted_date": "December 18, 2026",
        "description": "Build <b>storage</b> services.<br/>Own them in production.",
        "basic_qualifications": "- 3+ years of non-internship development experience<br/>- Python or Java",
        "preferred_qualifications": "- Experience with distributed systems",
        **over,
    }


class Site:
    def __init__(self, jobs, hits=None, fail_at=None, status=429):
        self.jobs = jobs
        self.hits = len(jobs) if hits is None else hits
        self.requests: list[dict[str, list[str]]] = []
        self.pauses: list[float] = []
        self.fail_at = fail_at
        self.status = status

    def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)

    def open(self, request, timeout=None):
        parts = urlsplit(request.full_url)
        assert (parts.scheme, parts.netloc, parts.path) == ("https", "www.amazon.jobs", "/en/search.json")
        params = parse_qs(parts.query, keep_blank_values=True)
        self.requests.append(params)
        if self.fail_at == len(self.requests):
            raise urllib.error.HTTPError(request.full_url, self.status, "No", {}, None)
        start = int(params["offset"][0])
        size = int(params["result_limit"][0])
        body = {"hits": self.hits, "jobs": self.jobs[start : start + size]}
        response = io.BytesIO(json.dumps(body).encode())
        response.status = 200
        response.__enter__ = lambda *a: response
        response.__exit__ = lambda *a: False
        return response


def fetch(site: Site, token: str = "ISR"):
    return fetch_postings("amazon", token, opener=site, sleep=site.sleep)


def test_reads_one_country_and_maps_each_posting():
    site = Site([job(1)])
    result = fetch(site)

    assert result.ok, result.error
    (posting,) = result.postings
    assert posting.provider == "amazon"
    assert posting.external_job_id == "3000001"
    assert posting.title == "Software Development Engineer 1"
    assert posting.company_name == "Example Labs Ltd."
    assert posting.location == "Haifa, ISR (Israel)"
    assert posting.url == "https://www.amazon.jobs/en/jobs/3000001/software-development-engineer-1"
    assert posting.posted_at == datetime(2026, 12, 18, tzinfo=timezone.utc)
    # The description carries the qualifications, which the fit score needs.
    assert "Build storage services." in posting.description_text
    assert "Basic qualifications\n" in posting.description_text
    assert "3+ years of non-internship development experience" in posting.description_text
    assert "Preferred qualifications\n" in posting.description_text
    assert "<b>" not in posting.description_text
    (params,) = site.requests
    assert params["normalized_country_code[]"] == ["ISR"]
    assert params["sort"] == ["recent"]


def test_several_countries_go_in_one_query():
    site = Site([job(1)])
    fetch(site, "isr, aus")
    assert site.requests[0]["normalized_country_code[]"] == ["ISR", "AUS"]


def test_pages_until_every_hit_is_read_pausing_between_requests():
    site = Site([job(n) for n in range(250)])
    result = fetch(site)
    assert len(result.postings) == 250
    assert [p["offset"][0] for p in site.requests] == ["0", "100", "200"]
    assert site.pauses == [job_boards.AMAZON_PAUSE_SECONDS] * 2


def test_stops_at_the_request_cap():
    site = Site([job(n) for n in range(5000)])
    result = fetch(site)
    assert len(site.requests) == job_boards.AMAZON_MAX_LIST_REQUESTS
    assert len(result.postings) == job_boards.AMAZON_MAX_LIST_REQUESTS * job_boards.AMAZON_PAGE_SIZE


def test_drops_postings_without_an_id_title_or_amazon_path():
    site = Site(
        [
            job(1),
            job(2, id_icims=None),
            job(3, title="  "),
            job(4, job_path="https://evil.example.com/jobs/4"),
            job(5, job_path="/en/jobs/abc"),
            "not a job",
        ]
    )
    assert [p.external_job_id for p in fetch(site).postings] == ["3000001"]


def test_an_unreadable_date_leaves_posted_at_empty():
    (posting,) = fetch(Site([job(1, posted_date="yesterday")])).postings
    assert posting.posted_at is None


def test_a_refusal_on_the_first_page_is_reported():
    result = fetch(Site([job(1)], fail_at=1))
    assert not result.ok
    assert result.error_kind == job_boards.ERROR_RATE_LIMITED


def test_a_refusal_after_the_first_page_keeps_what_was_read():
    result = fetch(Site([job(n) for n in range(150)], fail_at=2))
    assert result.ok
    assert len(result.postings) == 100


def test_a_payload_without_jobs_is_bad():
    class Odd(Site):
        def open(self, request, timeout=None):
            response = io.BytesIO(b'{"error": "nope"}')
            response.status = 200
            response.__enter__ = lambda *a: response
            response.__exit__ = lambda *a: False
            return response

    result = fetch(Odd([]))
    assert result.error_kind == job_boards.ERROR_BAD_PAYLOAD


@pytest.mark.parametrize("token", ["IL", "ISRAEL", "ISR;AUS", "123", ","])
def test_a_token_that_is_not_country_codes_is_refused(token):
    with pytest.raises(ValueError):
        job_boards.normalize_amazon_token(token)


def test_amazon_is_a_provider():
    assert "amazon" in job_boards.PROVIDERS


# ---- Adding an Amazon board -------------------------------------------------


@pytest.mark.parametrize(
    "url, token",
    [
        ("https://www.amazon.jobs/en/search?country=ISR", "ISR"),
        ("https://amazon.jobs/en/search?base_query=python&country=isr", "ISR"),
        ("https://www.amazon.jobs/en/search?normalized_country_code%5B%5D=ISR&normalized_country_code%5B%5D=AUS", "ISR,AUS"),
    ],
)
def test_an_amazon_jobs_address_gives_its_countries(url, token):
    from app.routers.discovery import parse_board_url

    assert parse_board_url(url) == ("amazon", token)


@pytest.mark.parametrize(
    "url",
    ["https://www.amazon.jobs/en/search?base_query=python", "https://www.amazon.jobs/en/search?country=Israel"],
)
def test_an_amazon_jobs_address_without_a_country_code_is_refused(url):
    from app.routers.discovery import parse_board_url

    with pytest.raises(ValueError, match="amazon.jobs"):
        parse_board_url(url)


def test_a_place_already_naming_its_country_is_kept_as_it_is():
    (posting,) = fetch(Site([job(1, normalized_location="Somewhere, Israel")])).postings
    assert posting.location == "Somewhere, Israel"


def test_an_unknown_country_code_leaves_the_place_alone():
    (posting,) = fetch(Site([job(1, normalized_location="Town, XXY", country_code="XXY")])).postings
    assert posting.location == "Town, XXY"
