"""Tests for the Greenhouse, Lever and Ashby job-board fetchers.

Every test injects a fake opener. An autouse guard makes any socket
connection, and the module's default opener, raise ``AssertionError`` so a
test cannot reach the network by accident.
"""

from __future__ import annotations

import ast
import http.client
import io
import json
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from app import job_boards
from app.job_boards import (
    MAX_EXTERNAL_ID_LENGTH,
    MAX_RESPONSE_BYTES,
    MAX_URL_LENGTH,
    BoardFetchResult,
    NormalizedPosting,
    fetch_postings,
    html_to_text,
)
from app.url_canonicalizer import canonicalize_job_url

FIXTURES = Path(__file__).parent / "fixtures" / "job_boards"
TESTS_ROOT = Path(__file__).parent

# Captured before the autouse guard replaces it.
_REAL_DEFAULT_OPENER = job_boards._default_opener

UTC = timezone.utc


# ---------------------------------------------------------------------------
# Fakes and guard
# ---------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200, read_error: Exception | None = None):
        self._buf = io.BytesIO(body)
        self.status = status
        self._read_error = read_error
        self.read_sizes: list = []
        self.closed = False

    def read(self, n: int = -1) -> bytes:
        self.read_sizes.append(n)
        if self._read_error is not None:
            raise self._read_error
        return self._buf.read(n)

    def close(self) -> None:
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class FakeOpener:
    """Returns (or raises) the scripted outcome for each ``open`` call."""

    def __init__(self, outcome):
        self.outcome = outcome
        self.requests: list[urllib.request.Request] = []
        self.timeouts: list = []
        self.response: FakeResponse | None = None

    def open(self, request, timeout=None):
        self.requests.append(request)
        self.timeouts.append(timeout)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        if isinstance(self.outcome, FakeResponse):
            self.response = self.outcome
            return self.outcome
        self.response = FakeResponse(self.outcome)
        return self.response


def http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://example.invalid/", code, f"status {code}", {}, io.BytesIO(b"")
    )


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network access attempted in a job_boards test")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(job_boards, "_default_opener", blocked)


def run(provider: str, body, token: str = "example-co", **kwargs):
    opener = FakeOpener(body)
    result = fetch_postings(provider, token, opener=opener, **kwargs)
    return result, opener


def canon(url: str) -> str:
    return canonicalize_job_url(url).canonical_url


PROVIDERS = ["greenhouse", "lever", "ashby"]

REQUEST_URLS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/example-co/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/example-co?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/example-co",
}
API_HOSTS = {
    "greenhouse": "boards-api.greenhouse.io",
    "lever": "api.lever.co",
    "ashby": "api.ashbyhq.com",
}


# ---------------------------------------------------------------------------
# Normal boards
# ---------------------------------------------------------------------------


def test_greenhouse_normal_board():
    result, opener = run("greenhouse", fixture_bytes("greenhouse_board.json"))
    assert result.ok is True
    assert result.error is None and result.error_kind is None
    url1 = "https://boards.example.com/example-co/jobs/1001?gh_src=abc"
    url2 = "https://boards.example.com/example-co/jobs/1002"
    url3 = "https://boards.example.com/example-co/jobs/1003"
    assert result.postings == [
        NormalizedPosting(
            provider="greenhouse",
            external_job_id="example-co:1001",
            title="Senior Backend Engineer",
            company_name=None,
            location="Remote - Example Land",
            remote=None,
            url=url1,
            canonical_url=canon(url1),
            description_text=(
                "Build things at Example Corp & friends.\n\n"
                "- Write Python\n- Review code\n  - Kindly\n\n"
                "Apply today."
            ),
            posted_at=datetime(2025, 3, 4, 15, 15, 30, tzinfo=UTC),
        ),
        NormalizedPosting(
            provider="greenhouse",
            external_job_id="example-co:1002",
            title="Data Analyst",
            company_name=None,
            location="Springfield",
            remote=None,
            url=url2,
            canonical_url=canon(url2),
            description_text="Analyze data.\nSecond line.",
            posted_at=datetime(2025, 3, 5, 8, 0, 0, tzinfo=UTC),
        ),
        NormalizedPosting(
            provider="greenhouse",
            external_job_id="example-co:1003",
            title="Designer",
            company_name=None,
            location=None,
            remote=None,
            url=url3,
            canonical_url=canon(url3),
            description_text="",
            posted_at=None,
        ),
    ]
    assert len(opener.requests) == 1


def test_lever_normal_board():
    result, opener = run("lever", fixture_bytes("lever_board.json"))
    assert result.ok is True
    base = "https://jobs.example.com/example-co/aaaa1111-0000-4000-8000-00000000000"
    ident = "example-co:aaaa1111-0000-4000-8000-00000000000"

    def posting(n, title, location, remote, description):
        return NormalizedPosting(
            provider="lever",
            external_job_id=f"{ident}{n}",
            title=title,
            company_name=None,
            location=location,
            remote=remote,
            url=f"{base}{n}",
            canonical_url=canon(f"{base}{n}"),
            description_text=description,
            posted_at=None,
        )

    assert result.postings == [
        posting(
            1,
            "Platform Engineer",
            "Example City",
            True,
            "We build the platform & more.\n\nSecond paragraph.\n\n"
            "What you will do\n\n- Ship code\n- Run services\n\n"
            "What we ask\n\n- Care\n\n"
            "Equal opportunity employer.",
        ),
        posting(2, "Office Manager", "Example City", False, "Plain only description."),
        posting(3, "Hybrid Analyst", "Example Town", False, "Hybrid role."),
        posting(4, "Unspecified Role", None, None, ""),
        posting(5, "No Workplace Type", None, None, ""),
    ]
    assert len(opener.requests) == 1


def test_ashby_normal_board():
    result, opener = run("ashby", fixture_bytes("ashby_board.json"))
    assert result.ok is True
    base = "https://jobs.example.com/example-co/11111111-aaaa-4000-8000-00000000000"
    ident = "example-co:example-co/11111111-aaaa-4000-8000-00000000000"

    def posting(n, title, location, remote, description, posted_at):
        return NormalizedPosting(
            provider="ashby",
            external_job_id=f"{ident}{n}",
            title=title,
            company_name=None,
            location=location,
            remote=remote,
            url=f"{base}{n}",
            canonical_url=canon(f"{base}{n}"),
            description_text=description,
            posted_at=posted_at,
        )

    assert result.postings == [
        posting(
            1,
            "Staff Engineer",
            "Example City",
            True,
            "About\n\nWe make widgets & gadgets.\n\n- Lead designs\n- Mentor",
            datetime(2025, 2, 1, 12, 0, tzinfo=UTC),
        ),
        posting(
            2,
            "Field Technician",
            "Example Town",
            False,
            "Fix things on site.",
            datetime(2025, 2, 2, 14, 30, tzinfo=UTC),
        ),
        posting(3, "Hybrid Product Manager", "Example City", False, "Hybrid.", None),
        posting(4, "Legacy Remote Role", "Anywhere", None, "", None),
        posting(5, "Legacy Onsite Role", "Example City", False, "", None),
    ]
    assert len(opener.requests) == 1


# ---------------------------------------------------------------------------
# Empty and malformed payloads
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("provider", PROVIDERS)
def test_empty_board_is_ok(provider):
    result, _ = run(provider, fixture_bytes(f"{provider}_empty.json"))
    assert result == BoardFetchResult(ok=True, postings=[], error=None, error_kind=None)


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize(
    "body_name",
    ["malformed.json", None],
)
def test_malformed_payload_is_bad_payload(provider, body_name):
    body = fixture_bytes(f"{provider}_{body_name}") if body_name else b"<html>not json</html>"
    result, _ = run(provider, body)
    assert result.ok is False
    assert result.error_kind == "bad_payload"
    assert result.postings == []
    assert result.error


@pytest.mark.parametrize(
    "provider,body",
    [
        ("greenhouse", b"[]"),
        ("greenhouse", b'{"nojobs": 1}'),
        ("lever", b'{"jobs": []}'),
        ("ashby", b"[]"),
        ("ashby", b'{"apiVersion": "1"}'),
        ("greenhouse", b"\xff\xfe"),
        ("lever", b""),
    ],
)
def test_wrong_top_level_shape_is_bad_payload(provider, body):
    result, _ = run(provider, body)
    assert (result.ok, result.error_kind, result.postings) == (False, "bad_payload", [])
    assert result.error


@pytest.mark.parametrize(
    "provider,body",
    [
        ("lever", b"[" * 200000 + b"]" * 200000),
        ("greenhouse", b'{"jobs": ' + b"[" * 200000 + b"]" * 200000 + b"}"),
        ("ashby", b'{"jobs": ' + b"[" * 200000 + b"]" * 200000 + b"}"),
        ("lever", b'{"a": ' * 100000 + b"1" + b"}" * 100000),
    ],
    ids=["lever-array", "greenhouse-array", "ashby-array", "lever-object"],
)
def test_deeply_nested_json_is_bad_payload(provider, body):
    result, _ = run(provider, body)
    assert (result.ok, result.error_kind, result.postings) == (False, "bad_payload", [])
    assert result.error


# ---------------------------------------------------------------------------
# Request shape
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("provider", PROVIDERS)
def test_request_shape(provider):
    result, opener = run(provider, fixture_bytes(f"{provider}_empty.json"), timeout=7)
    assert result.ok
    assert len(opener.requests) == 1
    request = opener.requests[0]
    assert request.full_url == REQUEST_URLS[provider]
    assert request.get_method() == "GET"
    assert request.data is None
    headers = {k.lower(): v for k, v in request.header_items()}
    assert headers["user-agent"] == "jobapply-local/1"
    assert "cookie" not in headers
    assert "authorization" not in headers
    assert opener.timeouts == [7]


@pytest.mark.parametrize("provider", PROVIDERS)
def test_default_timeout_is_20(provider):
    _, opener = run(provider, fixture_bytes(f"{provider}_empty.json"))
    assert opener.timeouts == [20]


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize(
    "token,segment",
    [
        ("a/../b?x=1#f", "a%2F..%2Fb%3Fx%3D1%23f"),
        ("evil.example/x", "evil.example%2Fx"),
        ("x@evil.example", "x%40evil.example"),
        ("a b", "a%20b"),
        ("..", "%2E%2E"),
        (".", "%2E"),
    ],
)
def test_hostile_token_cannot_change_host_or_path(provider, token, segment):
    result, opener = run(provider, fixture_bytes(f"{provider}_empty.json"), token=token)
    assert result.ok
    url = opener.requests[0].full_url
    assert url == REQUEST_URLS[provider].replace("example-co", segment)
    assert urlsplit(url).hostname == API_HOSTS[provider]


def test_token_is_trimmed_and_blank_or_unknown_provider_raise_without_request():
    opener = FakeOpener(b"{}")
    with pytest.raises(ValueError):
        fetch_postings("greenhouse", "   ", opener=opener)
    with pytest.raises(ValueError):
        fetch_postings("workday", "example-co", opener=opener)
    assert opener.requests == []
    _, opener = run("greenhouse", fixture_bytes("greenhouse_empty.json"), token="  example-co ")
    assert opener.requests[0].full_url == REQUEST_URLS["greenhouse"]


# ---------------------------------------------------------------------------
# Failure mapping
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize(
    "code,kind",
    [
        (404, "not_found"),
        (410, "not_found"),
        (429, "rate_limited"),
        (500, "unavailable"),
        (502, "unavailable"),
        (503, "unavailable"),
        (400, "unavailable"),
        (401, "unavailable"),
        (403, "unavailable"),
        (405, "unavailable"),
        (301, "unavailable"),
        (302, "unavailable"),
    ],
)
def test_http_status_mapping(provider, code, kind):
    result, opener = run(provider, http_error(code))
    assert result.ok is False
    assert result.error_kind == kind
    assert result.postings == []
    assert result.error
    if kind == "unavailable":
        assert str(code) in result.error
    assert len(opener.requests) == 1


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.URLError("name resolution failed"),
        TimeoutError("timed out"),
        ConnectionResetError("reset"),
        ConnectionRefusedError("refused"),
        http.client.RemoteDisconnected("closed"),
    ],
)
def test_transport_errors_are_unavailable(provider, exc):
    result, _ = run(provider, exc)
    assert (result.ok, result.error_kind, result.postings) == (False, "unavailable", [])
    assert result.error


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize(
    "exc",
    [
        http.client.IncompleteRead(b"abc"),
        ConnectionResetError("reset"),
        TimeoutError("timed out"),
    ],
)
def test_read_errors_are_unavailable(provider, exc):
    result, opener = run(provider, FakeResponse(b"", read_error=exc))
    assert (result.ok, result.error_kind, result.postings) == (False, "unavailable", [])
    assert opener.response.closed


@pytest.mark.parametrize("provider", PROVIDERS)
def test_non_2xx_status_on_returned_response_is_mapped(provider):
    result, _ = run(provider, FakeResponse(b"{}", status=429))
    assert result.error_kind == "rate_limited"
    result, _ = run(provider, FakeResponse(b"{}", status=503))
    assert result.error_kind == "unavailable"


@pytest.mark.parametrize("provider", PROVIDERS)
def test_oversized_body_is_bad_payload(provider):
    response = FakeResponse(b" " * (MAX_RESPONSE_BYTES + 1))
    result, _ = run(provider, response)
    assert (result.ok, result.error_kind, result.postings) == (False, "bad_payload", [])
    assert "exceeds" in result.error
    assert response.read_sizes
    assert all(0 < n <= MAX_RESPONSE_BYTES + 1 for n in response.read_sizes)


def test_body_at_the_cap_is_still_parsed():
    body = b"[]" + b" " * (MAX_RESPONSE_BYTES - 2)
    result, _ = run("lever", body)
    assert result.ok is True and result.postings == []


# ---------------------------------------------------------------------------
# Dropping unusable postings
# ---------------------------------------------------------------------------


def jobs_body(*jobs: dict) -> bytes:
    return json.dumps({"jobs": list(jobs)}).encode()


def test_url_length_limit():
    prefix = "https://example.com/"
    ok_url = prefix + "a" * (MAX_URL_LENGTH - len(prefix))
    long_url = ok_url + "a"
    assert len(ok_url) == MAX_URL_LENGTH
    kept, _ = run("greenhouse", jobs_body({"id": 1, "title": "T", "absolute_url": ok_url}))
    dropped, _ = run("greenhouse", jobs_body({"id": 1, "title": "T", "absolute_url": long_url}))
    assert [p.url for p in kept.postings] == [ok_url]
    assert dropped.ok is True and dropped.postings == []


def test_external_id_length_limit_counts_the_prefix():
    token = "example-co"
    room = MAX_EXTERNAL_ID_LENGTH - len(token) - 1
    url = "https://example.com/j"
    kept, _ = run("greenhouse", jobs_body({"id": "i" * room, "title": "T", "absolute_url": url}))
    dropped, _ = run("greenhouse", jobs_body({"id": "i" * (room + 1), "title": "T", "absolute_url": url}))
    assert len(kept.postings) == 1
    assert len(kept.postings[0].external_job_id) == MAX_EXTERNAL_ID_LENGTH
    assert dropped.ok is True and dropped.postings == []


@pytest.mark.parametrize(
    "job",
    [
        {"id": True, "title": "T", "absolute_url": "https://example.com/j"},
        {"id": "", "title": "T", "absolute_url": "https://example.com/j"},
        {"id": None, "title": "T", "absolute_url": "https://example.com/j"},
        {"id": 1, "title": None, "absolute_url": "https://example.com/j"},
        {"id": 1, "title": "T", "absolute_url": "ftp://example.com/j"},
        {"id": 1, "title": "T", "absolute_url": "https:///nohost"},
        {"id": 1, "title": "T", "absolute_url": "http://[::1"},
        {"id": 1, "title": "T", "absolute_url": 5},
        {"id": 1, "title": "T"},
    ],
)
def test_unusable_greenhouse_postings_are_dropped(job):
    result, _ = run("greenhouse", jobs_body(job))
    assert result.ok is True and result.postings == []


def test_http_url_is_allowed():
    result, _ = run("greenhouse", jobs_body({"id": 1, "title": "T", "absolute_url": "http://example.com/j"}))
    assert [p.url for p in result.postings] == ["http://example.com/j"]


# ---------------------------------------------------------------------------
# Provider-specific mapping
# ---------------------------------------------------------------------------


def _lever(job: dict) -> bytes:
    return json.dumps([job]).encode()


@pytest.mark.parametrize(
    "workplace,expected",
    [("remote", True), ("on-site", False), ("hybrid", False), ("unspecified", None), (None, None), ("other", None)],
)
def test_lever_remote_mapping(workplace, expected):
    job = {"id": "x", "text": "T", "hostedUrl": "https://example.com/j"}
    if workplace is not None:
        job["workplaceType"] = workplace
    result, _ = run("lever", _lever(job))
    assert [p.remote for p in result.postings] == [expected]


@pytest.mark.parametrize(
    "extra,expected",
    [
        ({"workplaceType": "Remote", "isRemote": True}, True),
        ({"workplaceType": "OnSite", "isRemote": False}, False),
        ({"workplaceType": "Hybrid", "isRemote": True}, False),
        ({"isRemote": True}, None),
        ({"isRemote": False}, False),
        ({}, None),
        ({"workplaceType": "Other"}, None),
    ],
)
def test_ashby_remote_mapping(extra, expected):
    job = {"title": "T", "jobUrl": "https://example.com/b/job-1", **extra}
    result, _ = run("ashby", jobs_body(job))
    assert [p.remote for p in result.postings] == [expected]


def test_greenhouse_remote_is_always_none():
    job = {"id": 1, "title": "Remote Role", "location": {"name": "Remote"}, "absolute_url": "https://example.com/j"}
    result, _ = run("greenhouse", jobs_body(job))
    assert result.postings[0].remote is None


def test_ashby_id_comes_from_the_jobUrl_path():
    job = {"title": "T", "jobUrl": "https://example.com/example-co/abc-123/?utm_source=x"}
    result, _ = run("ashby", jobs_body(job))
    assert result.postings[0].external_job_id == "example-co:example-co/abc-123"


def test_ashby_jobs_sharing_a_last_segment_get_distinct_ids():
    jobs = [
        {"title": "X", "jobUrl": "https://example.com/example-co/x/application"},
        {"title": "Y", "jobUrl": "https://example.com/example-co/y/application"},
    ]
    result, _ = run("ashby", jobs_body(*jobs))
    ids = [p.external_job_id for p in result.postings]
    assert ids == ["example-co:example-co/x/application", "example-co:example-co/y/application"]


def test_ashby_job_without_path_segment_is_dropped():
    result, _ = run("ashby", jobs_body({"title": "T", "jobUrl": "https://example.com/"}))
    assert result.ok is True and result.postings == []


def test_ashby_unlisted_job_is_skipped_and_listed_is_kept():
    jobs = [
        {"title": "A", "isListed": False, "jobUrl": "https://example.com/b/a"},
        {"title": "B", "isListed": True, "jobUrl": "https://example.com/b/b"},
    ]
    result, _ = run("ashby", jobs_body(*jobs))
    assert [p.title for p in result.postings] == ["B"]


def test_lever_falls_back_to_plain_description():
    job = {"id": "x", "text": "T", "hostedUrl": "https://example.com/j", "descriptionPlain": "  Plain.  "}
    result, _ = run("lever", _lever(job))
    assert result.postings[0].description_text == "Plain."


@pytest.mark.parametrize(
    "value,expected",
    [
        ("2025-01-02T03:04:05Z", datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)),
        ("2025-01-02T03:04:05+00:00", datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)),
        ("2025-01-02T03:04:05-05:00", datetime(2025, 1, 2, 8, 4, 5, tzinfo=UTC)),
        ("2025-01-02T03:04:05", datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)),
        ("garbage", None),
        ("", None),
        (12345, None),
    ],
)
def test_posted_at_parsing(value, expected):
    job = {"title": "T", "jobUrl": "https://example.com/b/j", "publishedAt": value}
    result, _ = run("ashby", jobs_body(job))
    assert len(result.postings) == 1
    posted = result.postings[0].posted_at
    assert posted == expected
    if posted is not None:
        assert posted.utcoffset() == timedelta(0)


# ---------------------------------------------------------------------------
# HTML to text
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "html,expected",
    [
        ("", ""),
        ("plain", "plain"),
        ("<p>One</p><p>Two</p>", "One\n\nTwo"),
        ("<p>a</p>\n\n\n\n<p>b</p>", "a\n\nb"),
        ("a<br>b<br/>c", "a\nb\nc"),
        ("<ul><li>x</li><li>y</li></ul>", "- x\n- y"),
        ("<ol><li>x</li><li>y</li></ol>", "- x\n- y"),
        ("<ul><li>x<ul><li>y<ul><li>z</li></ul></li></ul></li></ul>", "- x\n  - y\n    - z"),
        ("<p>before</p><ul><li>x</li></ul><p>after</p>", "before\n\n- x\n\nafter"),
        ("a<script>var x = '<p>';</script>b", "ab"),
        ("a<style>p { color: red }</style>b", "ab"),
        ("A &amp; B &lt; C &#39;q&#39;", "A & B < C 'q'"),
        ("x&nbsp;&nbsp;y", "x y"),
        ("  lots   of \n  space  ", "lots of space"),
        ("<div>one</div><div>two</div>", "one\n\ntwo"),
        ("<h2>Head</h2><p>Body</p>", "Head\n\nBody"),
        ("<ul><li><p>x</p></li><li><p>y</p></li></ul>", "- x\n- y"),
        ("<ul><li><div>x</div></li><li><h3>y</h3></li></ul>", "- x\n- y"),
        ("<p>a</p><ul><li><p>x</p></li></ul><p>b</p>", "a\n\n- x\n\nb"),
        (
            "<ul><li><p>x</p><ul><li><p>y</p></li></ul></li><li><p>z</p></li></ul>",
            "- x\n  - y\n- z",
        ),
        ("<ul><li><p>A</p><p>A2</p></li><li>B</li></ul>", "- A\nA2\n- B"),
        ("<p>Intro</p><ul><li><p>A</p><p>A2</p></li><li>B</li></ul><p>After</p>", "Intro\n\n- A\nA2\n- B\n\nAfter"),
        ("<li>stray<p>a</p><p>b</p>", "- stray\n\na\n\nb"),
        ("<table><tr><td>c1</td><td>c2</td></tr><tr><th>d1</th><th>d2</th></tr></table>", "c1 c2\n\nd1 d2"),
    ],
)
def test_html_to_text(html, expected):
    assert html_to_text(html) == expected


def test_deeply_nested_lists_give_bounded_output():
    depth = 4000
    markup = "<ul><li>x" * depth
    out = html_to_text(markup)
    assert out.count("- x") == depth
    # Indentation is clamped, so size is linear in the input.
    assert len(out) < depth * 24


def test_deep_list_followed_by_many_blocks_converts_in_bounded_time():
    n = 8000
    started = time.perf_counter()
    out = html_to_text("<ul>" * n + "<p>a</p>" * n)
    assert time.perf_counter() - started < 2.0
    assert out.count("a") == n


def test_greenhouse_content_is_unescaped_once_then_parsed():
    assert job_boards._greenhouse_html("&lt;p&gt;A &amp;amp; B&lt;/p&gt;") == "A & B"
    out = job_boards._greenhouse_html("&lt;p&gt;x&lt;/p&gt;")
    assert "<" not in out and "&lt;" not in out


# ---------------------------------------------------------------------------
# Default opener
# ---------------------------------------------------------------------------


def test_default_opener_refuses_redirects_and_has_no_cookie_jar():
    opener = _REAL_DEFAULT_OPENER()
    handlers = opener.handlers
    assert not any(isinstance(h, urllib.request.HTTPCookieProcessor) for h in handlers)
    assert not any(type(h) is urllib.request.HTTPRedirectHandler for h in handlers)
    redirect = [h for h in handlers if isinstance(h, job_boards._NoRedirect)]
    assert len(redirect) == 1
    request = urllib.request.Request("https://api.lever.co/v0/postings/x")
    assert redirect[0].redirect_request(request, io.BytesIO(b""), 302, "Found", {}, "https://evil.example/") is None


# ---------------------------------------------------------------------------
# No-network guard
# ---------------------------------------------------------------------------


def test_guard_blocks_default_opener_and_assertion_propagates():
    with pytest.raises(AssertionError, match="network access"):
        fetch_postings("lever", "example-co", opener=None)


def test_fetcher_does_not_swallow_assertion_errors_from_the_opener():
    with pytest.raises(AssertionError, match="boom"):
        fetch_postings("ashby", "example-co", opener=FakeOpener(AssertionError("boom")))


def test_guard_blocks_sockets():
    with pytest.raises(AssertionError, match="network access"):
        socket.create_connection(("example.com", 80))


def _fetch_postings_calls(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        if name == "fetch_postings":
            yield node


def test_every_fetch_postings_call_in_the_suite_passes_an_opener():
    total = 0
    for path in sorted(TESTS_ROOT.rglob("*.py")):
        for call in _fetch_postings_calls(path):
            total += 1
            keywords = {kw.arg for kw in call.keywords}
            assert "opener" in keywords, f"{path.name}:{call.lineno} calls fetch_postings without opener="
    assert total > 0
