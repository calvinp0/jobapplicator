"""The Workday fetcher: narrowing on the site, paging, pacing and descriptions.

No test reaches the network: every fetch takes a fake opener.
"""

from __future__ import annotations

import io
import json
import urllib.error
from datetime import datetime, timezone

import pytest

from app import job_boards
from app.job_boards import fetch_postings

TOKEN = "acme.wd5.myworkdayjobs.com/External"
API = "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/External"

FACETS = [
    {"facetParameter": "jobFamilyGroup", "values": [{"descriptor": "Israel Engineering", "id": "fam1", "count": 9}]},
    {
        "facetParameter": "locationMainGroup",
        "values": [
            {
                "facetParameter": "locationHierarchy1",
                "descriptor": "Country",
                "values": [
                    {"descriptor": "Israel", "id": "il", "count": 40},
                    {"descriptor": "United States", "id": "us", "count": 900},
                ],
            },
            {
                "facetParameter": "locations",
                "descriptor": "Sites",
                "values": [
                    {"descriptor": "Israel, Yokneam", "id": "yok", "count": 25},
                    {"descriptor": "Israel, Tel Aviv", "id": "tlv", "count": 15},
                    {"descriptor": "US, CA, Santa Clara", "id": "sc", "count": 500},
                ],
            },
        ],
    },
]


def job(n: int, **over) -> dict:
    return {
        "title": f"Engineer {n}",
        "externalPath": f"/job/Israel-Yokneam/Engineer-{n}_JR{n:04d}",
        "locationsText": "Israel, Yokneam",
        "postedOn": "Posted 3 Days Ago",
        "bulletFields": [f"JR{n:04d}"],
        **over,
    }


class Site:
    """Answers list and detail requests; records them and the pauses."""

    def __init__(self, pages=None, fail_at=None, status=429):
        self.pages = pages or {}
        self.requests: list[tuple[str, str, dict | None]] = []
        self.pauses: list[float] = []
        self.fail_at = fail_at
        self.status = status

    def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)

    def open(self, request, timeout=None):
        body = json.loads(request.data) if request.data else None
        self.requests.append((request.get_method(), request.full_url, body))
        if self.fail_at == len(self.requests):
            raise urllib.error.HTTPError(request.full_url, self.status, "x", {}, io.BytesIO(b""))
        if body is None:
            answer = {"jobPostingInfo": {"jobDescription": "<p>Build <b>things</b>.</p><ul><li>Python</li></ul>"}}
        else:
            key = (body["searchText"], body["offset"], json.dumps(body["appliedFacets"], sort_keys=True))
            answer = self.pages.get(key) or self.pages.get((body["searchText"], body["offset"])) or {
                "total": 0,
                "jobPostings": [],
            }
        return _Response(json.dumps(answer).encode())


class _Response(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fetch(site: Site, **kwargs):
    return fetch_postings("workday", TOKEN, opener=site, sleep=site.sleep, **kwargs)


def test_token_must_be_a_workday_site():
    assert job_boards.normalize_workday_token(" ACME.wd5.MyWorkdayJobs.com/External ") == TOKEN
    for bad in ("acme.wd5.myworkdayjobs.com", "evil.com/External", "acme.wd5.myworkdayjobs.com/a/b", "", None,
                "acme.wd5.myworkdayjobs.com.evil.com/External", "acme.wd5.myworkdayjobs.com/Ex?x=1"):
        with pytest.raises(ValueError):
            job_boards.normalize_workday_token(bad)
    with pytest.raises(ValueError):
        fetch_postings("workday", "evil.com/External", opener=Site())


def test_one_list_with_no_narrowing_pages_until_the_total():
    site = Site({("", 0): {"total": 25, "jobPostings": [job(n) for n in range(20)]},
                 ("", 20): {"total": 0, "jobPostings": [job(n) for n in range(20, 25)]}})
    result = fetch(site)
    assert result.ok and len(result.postings) == 25
    assert [(m, u, b["offset"], b["limit"]) for m, u, b in site.requests] == [
        ("POST", f"{API}/jobs", 0, 20),
        ("POST", f"{API}/jobs", 20, 20),
    ]
    # One at a time, with a pause before every request after the first.
    assert site.pauses == [job_boards.WORKDAY_PAUSE_SECONDS]
    first = result.postings[0]
    assert (first.provider, first.external_job_id, first.title) == ("workday", "JR0000", "Engineer 0")
    assert first.url == "https://acme.wd5.myworkdayjobs.com/External/job/Israel-Yokneam/Engineer-0_JR0000"
    assert first.location == "Israel, Yokneam" and first.description_text == "" and first.remote is None
    assert first.posted_at is not None and first.posted_at.tzinfo is not None


def test_wanted_locations_become_the_sites_own_filter_and_keywords_its_searches():
    applied = json.dumps({"locations": ["yok", "tlv"]}, sort_keys=True)
    site = Site({
        ("", 0): {"total": 1000, "jobPostings": [], "facets": FACETS},
        ("python", 0, applied): {"total": 2, "jobPostings": [job(1), job(2, locationsText="2 Locations")]},
        ("hpc", 0, applied): {"total": 2, "jobPostings": [job(2, locationsText="2 Locations"), job(3)]},
    })
    result = fetch(site, locations=["Israel", "haifa"], keywords=["python", " ", "hpc"])
    assert result.ok
    # The site filter with the most matching labels wins; a non-location filter never does.
    assert [b["appliedFacets"] for _, _, b in site.requests] == [{}, {"locations": ["yok", "tlv"]}, {"locations": ["yok", "tlv"]}]
    assert [b["searchText"] for _, _, b in site.requests] == ["", "python", "hpc"]
    # A posting two searches found is listed once.
    assert [p.external_job_id for p in result.postings] == ["JR0001", "JR0002", "JR0003"]
    # "2 Locations" says nothing: the matched places are added so a location rule can see them.
    assert result.postings[1].location == "2 Locations (Israel, Yokneam, Israel, Tel Aviv)"
    assert result.postings[0].location == "Israel, Yokneam"


def test_wanted_locations_the_employer_has_no_jobs_in_list_nothing():
    site = Site({("", 0): {"total": 1000, "jobPostings": [job(1)], "facets": FACETS}})
    result = fetch(site, locations=["brisbane"], keywords=["python"])
    assert result.ok and result.postings == []
    assert len(site.requests) == 1


def test_a_security_check_fails_the_fetch_and_nothing_follows_it():
    site = Site({("", 0): {"total": 60, "jobPostings": [job(n) for n in range(20)]}}, fail_at=2)
    result = fetch(site)
    assert not result.ok and result.error_kind == job_boards.ERROR_RATE_LIMITED
    assert result.postings == [] and len(site.requests) == 2


def test_the_list_is_capped():
    class Endless(Site):
        def open(self, request, timeout=None):
            offset = json.loads(request.data)["offset"]
            self.pages = {("", offset): {"jobPostings": [job(offset + n) for n in range(20)]}}
            return super().open(request, timeout)

    site = Endless()
    result = fetch(site)
    assert result.ok and len(site.requests) == job_boards.WORKDAY_MAX_LIST_REQUESTS
    assert len(result.postings) == 20 * job_boards.WORKDAY_MAX_LIST_REQUESTS


def test_postings_without_an_id_a_title_or_a_safe_path_are_left_out():
    site = Site({("", 0): {"total": 6, "jobPostings": [
        job(1),
        job(2, bulletFields=[]),
        job(3, title=" "),
        job(4, externalPath="/job/../../wday/authgwy/x"),
        job(5, externalPath="https://evil.example/job/x"),
        job(6, externalPath=None),
        "nonsense",
    ]}})
    assert [p.external_job_id for p in fetch(site).postings] == ["JR0001"]


def test_describe_reads_one_posting_and_stops_after_a_security_check():
    site = Site({("", 0): {"total": 2, "jobPostings": [job(1), job(2)]}}, fail_at=3)
    result = fetch(site)
    first, second = result.postings
    text = result.describe(first)
    assert "Build things." in text and "Python" in text
    assert site.requests[-1][:2] == ("GET", f"{API}/job/Israel-Yokneam/Engineer-1_JR0001")
    assert result.describe(second) == ""  # the site answered 429
    assert result.describe(first) == ""  # and is not asked again
    assert len(site.requests) == 3 and len(site.pauses) == 2


@pytest.mark.parametrize(
    "label, days",
    [("Posted Today", 0), ("Posted Yesterday", 1), ("posted 3 days ago", 3), ("Posted 1 Day Ago", 1)],
)
def test_posted_labels(label, days):
    now = datetime(2026, 12, 15, 9, 30, tzinfo=timezone.utc)
    assert job_boards._workday_posted(label, now) == datetime(2026, 12, 15 - days, tzinfo=timezone.utc)


def test_a_label_that_gives_no_day_is_no_date():
    now = datetime(2026, 12, 15, tzinfo=timezone.utc)
    for label in ("Posted 30+ Days Ago", "", None, "Soon"):
        assert job_boards._workday_posted(label, now) is None


def test_a_place_filter_is_recognised_under_the_names_sites_give_it():
    from app.job_boards import _workday_location_facets

    for name in (
        "locations",
        "locationMainGroup",
        "Location_Country",
        "Country",
        "CF_-_REC_-_LRV_-_Job_Posting_Anchor_-_Country_from_Job_Posting_Location_Extended",
    ):
        facets = [
            {"facetParameter": "jobFamilyGroup", "values": [{"descriptor": "Israel Sales", "id": "x"}]},
            {"facetParameter": name, "values": [{"descriptor": "Israel", "id": "il"}, {"descriptor": "India", "id": "in"}]},
        ]
        assert _workday_location_facets(facets, ["israel"]) == (name, ["il"], ["Israel"])
