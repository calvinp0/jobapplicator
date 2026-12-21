"""The WP Job Manager board reader (WordPress job boards, such as NBN's).

No test reaches the network: every fetch takes a fake opener. The response
shapes follow the WordPress REST API's ``job-listings`` and
``job_listing_region`` routes; every value here is invented.
"""

from __future__ import annotations

import io
import json
import urllib.error
from urllib.parse import parse_qs, urlsplit

import pytest

from app import job_boards
from app.job_boards import fetch_postings

SITE = "www.nbn.org.il/jobboard"
REGIONS = [
    {"id": 69, "name": "Central Region, Israel", "parent": 0},
    {"id": 71, "name": "Tel Aviv", "parent": 69},
    {"id": 8350, "name": "Jerusalem Area", "parent": 0},
    {"id": 44, "name": "Jerusalem", "parent": 8350},
    {"id": 85, "name": "From Home", "parent": 0},
]


def listing(n: int, **over) -> dict:
    meta = {
        "_company_name": "Example Labs",
        "_job_location": "",
        "_application": "jobs@example.com",
        "_filled": 0,
        "_remote_position": "",
        **over.pop("meta", {}),
    }
    return {
        "id": 100040000 + n,
        "date_gmt": "2026-12-20T06:40:57",
        "link": f"https://www.nbn.org.il/jobboard/job/devops-engineer-{n}/",
        "title": {"rendered": f"DevOps Engineer {n} &#8211; Cloud"},
        "content": {"rendered": "<p>Run <b>Kubernetes</b> clusters.</p><ul><li>Python</li></ul>"},
        "meta": meta,
        "job_listing_region": [69, 71],
        **over,
    }


class Site:
    def __init__(self, listings, regions=REGIONS, page_size=None, fail=None, past_end=400):
        self.listings = listings
        self.regions = regions
        self.page_size = page_size
        self.fail = fail
        self.past_end = past_end
        self.paths: list[tuple[str, dict]] = []
        self.pauses: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.pauses.append(seconds)

    def _reply(self, body):
        response = io.BytesIO(json.dumps(body).encode())
        response.status = 200
        return response

    def open(self, request, timeout=None):
        parts = urlsplit(request.full_url)
        assert (parts.scheme, parts.netloc) == ("https", "www.nbn.org.il")
        params = parse_qs(parts.query)
        self.paths.append((parts.path, params))
        if self.fail and self.fail(parts.path, params):
            raise urllib.error.HTTPError(request.full_url, 503, "No", {}, None)
        if parts.path == "/jobboard/wp-json/wp/v2/job_listing_region":
            return self._reply(self.regions)
        assert parts.path == "/jobboard/wp-json/wp/v2/job-listings"
        assert params["_fields"] == ["id,date_gmt,link,title,content,meta,job_listing_region"]
        size = self.page_size or int(params["per_page"][0])
        page = int(params["page"][0])
        chunk = self.listings[(page - 1) * size : page * size]
        if not chunk and page > 1 and self.past_end == 400:
            raise urllib.error.HTTPError(request.full_url, 400, "rest_post_invalid_page_number", {}, None)
        return self._reply(chunk)


def fetch(site: Site):
    return fetch_postings("wpjobmanager", SITE, opener=site, sleep=site.sleep)


def test_maps_each_listing_with_its_own_employer_and_its_regions():
    result = fetch(Site([listing(1)]))

    assert result.ok, result.error
    (posting,) = result.postings
    assert posting.provider == "wpjobmanager"
    assert posting.external_job_id == f"{SITE}:100040001"
    assert posting.title == "DevOps Engineer 1 – Cloud"
    assert posting.company_name == "Example Labs"
    # The place first, then the region it sits in; that one names the country.
    assert posting.location == "Tel Aviv, Central Region, Israel"
    assert posting.url == "https://www.nbn.org.il/jobboard/job/devops-engineer-1/"
    assert "Kubernetes" in posting.description_text and "Python" in posting.description_text
    assert posting.posted_at.isoformat() == "2026-12-20T06:40:57+00:00"
    # The apply contact is never kept.
    assert "jobs@example.com" not in repr(posting)


def test_adds_the_site_s_country_to_a_place_that_does_not_name_it():
    jerusalem = listing(1, job_listing_region=[8350, 44])
    own = listing(2, meta={"_job_location": "Haifa"})
    none = listing(3, job_listing_region=[])
    home = listing(4, job_listing_region=[85], meta={"_remote_position": 1})
    postings = {p.external_job_id.rsplit(":", 1)[1]: p for p in fetch(Site([jerusalem, own, none, home])).postings}

    assert postings["100040001"].location == "Jerusalem, Jerusalem Area, Israel"
    assert postings["100040002"].location == "Haifa, Israel"
    assert postings["100040003"].location is None
    assert postings["100040004"].location == "From Home, Israel" and postings["100040004"].remote is True


def test_pages_until_wordpress_says_past_the_last_page():
    site = Site([listing(n) for n in range(1, 251)])
    result = fetch(site)

    assert result.ok, result.error
    assert len(result.postings) == 250
    pages = [p["page"][0] for path, p in site.paths if path.endswith("job-listings")]
    assert pages == ["1", "2", "3", "4"]
    assert all(seconds == job_boards.WPJM_PAUSE_SECONDS for seconds in site.pauses)


def test_pages_until_an_empty_page_when_the_site_caps_page_size():
    site = Site([listing(n) for n in range(1, 71)], page_size=35, past_end=200)
    result = fetch(site)

    assert len(result.postings) == 70
    pages = [p["page"][0] for path, p in site.paths if path.endswith("job-listings")]
    assert pages == ["1", "2", "3"]


def test_skips_filled_jobs_and_links_to_another_site():
    filled = listing(1, meta={"_filled": 1})
    elsewhere = listing(2, link="https://evil.example.com/job/2/")
    kept = listing(3)
    result = fetch(Site([filled, elsewhere, kept]))
    assert [p.title for p in result.postings] == ["DevOps Engineer 3 – Cloud"]


def test_reads_listings_when_the_regions_cannot_be_read():
    site = Site([listing(1)], fail=lambda path, params: path.endswith("job_listing_region"))
    (posting,) = fetch(site).postings
    # No region names: only the country is known.
    assert posting.location is None


def test_a_failure_on_the_first_page_is_reported_and_a_later_one_keeps_what_was_read():
    first = Site([listing(1)], fail=lambda path, params: path.endswith("job-listings"))
    result = fetch(first)
    assert not result.ok and result.error == "vendor returned HTTP 503"

    later = Site(
        [listing(n) for n in range(1, 151)],
        fail=lambda path, params: path.endswith("job-listings") and params["page"] == ["2"],
    )
    result = fetch(later)
    assert result.ok and len(result.postings) == 100


@pytest.mark.parametrize(
    "token",
    ["evil.example.com/jobboard", "www.nbn.org.il/other", "www.nbn.org.il", "", "127.0.0.1/jobboard"],
)
def test_only_sites_on_the_list_are_read(token):
    with pytest.raises(ValueError):
        job_boards.normalize_wpjm_token(token)


def test_a_listed_site_normalizes():
    assert job_boards.normalize_wpjm_token(" WWW.NBN.ORG.IL/JobBoard/ ") == SITE
