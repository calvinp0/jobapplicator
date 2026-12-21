"""Deloitte Israel's careers site: the sitemap, then each job page (ADR-017)."""

from __future__ import annotations

import io
import urllib.error

import pytest

from app import job_boards


SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://careers.deloitte.co.il/position/10-f6c-en/</loc><lastmod>2026-12-21T11:00:30+00:00</lastmod></url>
<url><loc>https://careers.deloitte.co.il/position/75-577-en/</loc><lastmod>2026-12-21T11:00:30+00:00</lastmod></url>
<url><loc>https://careers.deloitte.co.il/he/position/10-f6c-he/</loc></url>
<url><loc>https://careers.deloitte.co.il/about/</loc></url>
<url><loc>https://evil.example.com/position/1-en/</loc></url>
</urlset>"""


def page(title: str, place: str = "Tel Aviv, Israel", area: str = "Risk IT", body: str = "") -> str:
    body = body or (
        "<p>Deloitte's the leading consulting firm.</p><p><strong>Key Responsibilities</strong></p>"
        "<ul><li>Support client engagements</li></ul><h2>Requirements</h2><ul><li>Python and Linux</li></ul>"
    )
    return f"""<html><head><title>{title} | Deloitte Careers</title><script>var x = 1;</script></head>
<body><nav><a href="/">Home</a><a href="/positions/">Positions</a></nav>
<a href="/department/audit-assurance-en/">&lt; Back</a>
<h1>{title}</h1>
<div class="meta"><span><img alt="location"> {place}</span><span><img alt="interest"> {area}</span></div>
<a href="#apply">Apply</a>
<h2>Description</h2>{body}
<h3>Share this job</h3><a href="#apply">Apply</a>
<footer><h4>Services</h4><ul><li>Audit</li></ul></footer></body></html>"""


class Site:
    """Answers the sitemap and job pages; records every URL asked for."""

    def __init__(self, pages: dict[str, object], sitemap: str = SITEMAP):
        self.pages = {job_boards.DELOITTE_SITEMAP: sitemap, **pages}
        self.asked: list[str] = []

    def open(self, request, timeout=None):
        url = request.full_url
        self.asked.append(url)
        answer = self.pages.get(url, 404)
        if isinstance(answer, int):
            raise urllib.error.HTTPError(url, answer, "error", {}, None)
        return _Response(answer.encode())


class _Response(io.BytesIO):
    headers: dict = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


URL1 = "https://careers.deloitte.co.il/position/10-f6c-en/"
URL2 = "https://careers.deloitte.co.il/position/75-577-en/"


@pytest.fixture(autouse=True)
def _forget_pages():
    job_boards._deloitte_pages.clear()
    yield
    job_boards._deloitte_pages.clear()


def fetch(site: Site, clock=lambda: 1000.0):
    pauses: list[float] = []
    result = job_boards._fetch_deloitte(site, 5, pauses.append, clock)
    return result, pauses


def test_reads_each_english_job_page_from_the_sitemap():
    site = Site({URL1: page("AI assurance &amp; soc 2 Consultant"), URL2: page("Administrative Assistant", area="Adminstration")})
    result, pauses = fetch(site)
    assert result.ok
    first, second = result.postings
    assert first.title == "AI assurance & soc 2 Consultant"
    assert (first.provider, first.external_job_id, first.company_name) == ("deloitte", "10-f6c", "Deloitte Israel")
    assert first.location == "Tel Aviv, Israel"
    assert first.url == URL1
    assert "Support client engagements" in first.description_text
    assert "Python and Linux" in first.description_text
    for unwanted in ("Share this job", "Services", "Audit", "var x", "Apply"):
        assert unwanted not in first.description_text
    assert second.external_job_id == "75-577"
    # Only the sitemap and the two English pages; one pause before each page.
    assert site.asked == [job_boards.DELOITTE_SITEMAP, URL1, URL2]
    assert pauses == [job_boards.DELOITTE_PAUSE_SECONDS] * 2


def test_a_page_read_today_is_not_read_again():
    site = Site({URL1: page("One"), URL2: page("Two")})
    fetch(site, clock=lambda: 1000.0)
    site.asked.clear()
    result, pauses = fetch(site, clock=lambda: 1000.0 + 3600)
    assert [p.title for p in result.postings] == ["One", "Two"]
    assert site.asked == [job_boards.DELOITTE_SITEMAP] and pauses == []
    # A day later the pages are read again.
    site.asked.clear()
    fetch(site, clock=lambda: 1000.0 + job_boards.DELOITTE_PAGE_MEMORY_SECONDS + 1)
    assert site.asked == [job_boards.DELOITTE_SITEMAP, URL1, URL2]


def test_a_page_in_another_layout_is_skipped_and_a_closed_page_is_passed_over():
    site = Site({URL1: "<html><body><h1>Odd</h1><p>No sections here.</p></body></html>", URL2: page("Two")})
    result, _ = fetch(site)
    assert [p.title for p in result.postings] == ["Two"]
    site = Site({URL2: page("Two")})  # URL1 answers 404
    result, _ = fetch(site)
    assert [p.title for p in result.postings] == ["Two"]


def test_no_page_in_the_expected_layout_is_an_error():
    odd = "<html><body><h1>Odd</h1></body></html>"
    result, _ = fetch(Site({URL1: odd, URL2: odd}))
    assert not result.ok and "layout may have changed" in result.error


def test_rate_limited_midway_keeps_what_was_read():
    result, _ = fetch(Site({URL1: page("One"), URL2: 429}))
    assert result.ok and [p.title for p in result.postings] == ["One"]
    job_boards._deloitte_pages.clear()
    result, _ = fetch(Site({URL1: 429, URL2: page("Two")}))
    assert not result.ok and result.error_kind == job_boards.ERROR_RATE_LIMITED


def test_a_place_without_the_country_gets_it():
    result, _ = fetch(Site({URL1: page("One", place="Haifa"), URL2: page("Two", place="Yokne'am Illit, Israel")}))
    assert [p.location for p in result.postings] == ["Haifa, Israel", "Yokne'am Illit, Israel"]


def test_only_the_deloitte_site_is_accepted():
    assert job_boards.normalize_deloitte_token("https://careers.deloitte.co.il/") == "careers.deloitte.co.il"
    with pytest.raises(ValueError):
        job_boards.normalize_deloitte_token("careers.example.com")
    with pytest.raises(ValueError):
        job_boards.fetch_postings("deloitte", "evil.example.com", opener=Site({}))
