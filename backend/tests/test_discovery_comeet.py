"""Tests for the Comeet discovery provider.

Covers the fetcher (``job_boards.fetch_postings("comeet", ...)``), the add-time
lookup of Comeet's hosted page, the sources API (token handling, add by URL),
the run pipeline and the database upgrade. Every fixture is invented (Example
Corp, uid ``ZZ.001``, an invented token). No test reaches the network: an
autouse guard makes socket connections and the default opener raise
``AssertionError``, and every request goes through a fake opener.
"""

from __future__ import annotations

import functools
import importlib
import io
import json
import logging
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from app import job_boards
from app.job_boards import BoardFetchResult, NormalizedPosting, fetch_postings

FIXTURES = Path(__file__).parent / "fixtures" / "job_boards"

UID = "ZZ.001"
TOKEN = "ABCDEF0123456789ABCDEF0123456789ABCDE"
MASKED = "…BCDE"
API_URL = f"https://www.comeet.co/careers-api/2.0/company/{UID}/positions?token={TOKEN}&details=true"
PAGE_URL = f"https://www.comeet.com/jobs/example-corp/{UID}"


# ---------------------------------------------------------------------------
# Guard, fakes and helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail loudly on any socket or default-opener use.

    A run records per-source exceptions instead of raising them, so the guard
    also logs each hit and the fixture fails the test at teardown if any were
    swallowed.
    """
    hits: list[str] = []

    def blocked(*args, **kwargs):
        hits.append("blocked")
        raise AssertionError("network access attempted in a Comeet test")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(job_boards, "_default_opener", blocked)
    yield hits
    assert not hits, "a test tried to reach the network"


@pytest.fixture()
def discovery_client(request):
    """Fresh client whose discovery modules are bound to this test's database.

    ``conftest.client`` reloads a fixed list of modules that leaves out the
    discovery ones, so drop them here to rebind them to the new engine.
    """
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


class FakeResponse:
    def __init__(self, body: bytes, status: int = 200, read_error: Exception | None = None):
        self._buf = io.BytesIO(body)
        self.status = status
        self._read_error = read_error

    def read(self, n: int = -1) -> bytes:
        if self._read_error is not None:
            raise self._read_error
        return self._buf.read(n)

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeOpener:
    """Returns (or raises) the scripted outcome for each ``open`` call."""

    def __init__(self, outcome):
        self.outcome = outcome
        self.requests: list[urllib.request.Request] = []
        self.timeouts: list = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        self.timeouts.append(timeout)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        if isinstance(self.outcome, FakeResponse):
            return self.outcome
        return FakeResponse(self.outcome)


def http_error(code: int, url: str = API_URL, body: bytes = b"") -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, f"status {code}", {}, io.BytesIO(body))


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def fetch(opener, *, token=TOKEN, uid=UID, **kwargs) -> BoardFetchResult:
    return fetch_postings("comeet", uid, api_token=token, opener=opener, **kwargs)


def positions_result() -> BoardFetchResult:
    return fetch(FakeOpener(fixture_bytes("comeet_positions.json")))


def by_uid(result: BoardFetchResult) -> dict[str, NormalizedPosting]:
    return {p.external_job_id.split(":", 1)[1]: p for p in result.postings}


def assert_clean(text: str | None) -> None:
    """The text carries neither the token nor a token query."""
    lowered = (text or "").lower()
    assert TOKEN.lower() not in lowered
    assert "token=" not in lowered
    assert "careers-api" not in lowered


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------


def test_comeet_normalizes_fixture():
    result = positions_result()
    assert result.ok is True and result.error is None and result.error_kind is None
    postings = by_uid(result)
    assert list(postings) == [
        "CC.101", "CC.102", "CC.103", "CC.104", "CC.105",
        "CC.106", "CC.107", "CC.108", "CC.112",
    ]  # fmt: skip
    first = postings["CC.101"]
    assert first.provider == "comeet"
    assert first.external_job_id == "ZZ.001:CC.101"
    assert first.title == "Backend Engineer"
    assert first.company_name == "Example Corp"
    assert first.location == "Example City, Exampleland"
    assert first.url == "https://careers.example.com/jobs/CC.101"
    assert first.canonical_url.startswith("https://careers.example.com/jobs/CC.101")
    assert first.description_text == (
        "Description\n\nBuild things for Example Corp.\n\nRequirements\n\n- Python\n- SQL"
    )
    assert first.posted_at is not None and first.posted_at.isoformat() == "2025-02-20T09:30:00+00:00"
    assert postings["CC.102"].posted_at.isoformat() == "2025-02-21T10:00:00+00:00"
    assert postings["CC.104"].posted_at is None


def test_comeet_remote_flag():
    postings = by_uid(positions_result())
    assert postings["CC.101"].remote is True  # location.is_remote
    assert postings["CC.102"].remote is True  # workplace_type Remote
    assert postings["CC.108"].remote is True  # any case
    assert postings["CC.103"].remote is not True  # Hybrid
    assert postings["CC.105"].remote is False  # on-site, is_remote false
    assert postings["CC.104"].remote is None  # nothing stated


def test_comeet_url_falls_back_to_hosted_page():
    postings = by_uid(positions_result())
    hosted = "https://www.comeet.com/jobs/example-corp/ZZ.001/role/"
    assert postings["CC.105"].url == hosted + "CC.105"  # no active page
    assert postings["CC.106"].url == hosted + "CC.106"  # javascript: active page


def test_comeet_drops_unusable_positions_and_skips_bad_detail_sections():
    postings = by_uid(positions_result())
    # No uid, a blank name, no usable URL and a non-object item are dropped.
    assert not {"CC.109", "CC.110", "CC.111", ""} & set(postings)
    assert len(postings) == 9
    assert postings["CC.107"].description_text == (
        "Description\n\nValid section\n\nNo name, value kept\n\n"
        "Odd <name> & co\n\nEscaped heading"
    )
    assert postings["CC.112"].description_text == ""


def test_comeet_ignored_fields_never_surface():
    result = positions_result()
    assert result.postings
    for posting in result.postings:
        assert "SENTINEL" not in repr(posting)
    assert "SENTINEL" in fixture_bytes("comeet_positions.json").decode()


def test_comeet_empty_list_ok_and_other_payloads_are_bad_payload():
    empty = fetch(FakeOpener(fixture_bytes("comeet_empty.json")))
    assert empty.ok is True and empty.postings == []
    for body in (b'{"positions": []}', b'"text"', fixture_bytes("comeet_malformed.json"), b""):
        result = fetch(FakeOpener(body))
        assert result.ok is False and result.error_kind == "bad_payload", body
        assert_clean(result.error)


def test_comeet_oversized_body_is_bad_payload():
    body = b"[" + b" " * (job_boards.MAX_RESPONSE_BYTES + 10) + b"]"
    result = fetch(FakeOpener(body))
    assert result.ok is False and result.error_kind == "bad_payload"


# ---------------------------------------------------------------------------
# Request shape and input validation
# ---------------------------------------------------------------------------


def test_comeet_request_shape():
    opener = FakeOpener(fixture_bytes("comeet_empty.json"))
    fetch(opener)
    assert len(opener.requests) == 1
    request = opener.requests[0]
    assert request.get_method() == "GET"
    assert request.full_url == API_URL
    headers = {k.lower(): v for k, v in request.header_items()}
    assert headers["user-agent"] == "jobapply-local/1"
    assert "cookie" not in headers and "authorization" not in headers
    assert request.data is None
    assert opener.timeouts == [20]
    custom = FakeOpener(fixture_bytes("comeet_empty.json"))
    fetch(custom, timeout=3)
    assert custom.timeouts == [3]


def test_comeet_lowercase_token_and_uid_are_normalised_in_request():
    opener = FakeOpener(fixture_bytes("comeet_empty.json"))
    fetch(opener, token=f"  {TOKEN.lower()} ", uid=" zz.001 ")
    assert [r.full_url for r in opener.requests] == [API_URL]


@pytest.mark.parametrize(
    "uid,token",
    [
        (UID, None),
        (UID, ""),
        (UID, "   "),
        (UID, "ABCDEF012345678"),  # 15 characters
        (UID, "A" * 65),
        (UID, "G" * 20),  # not hex
        (UID, "ABCDEF0123456789&details=false"),
        (UID, 12345),
        ("zz001", TOKEN),
        ("ZZ.00123", TOKEN),
        ("ZZ.", TOKEN),
        ("../x", TOKEN),
        ("ZZ.001/../x", TOKEN),
        ("", TOKEN),
    ],
)
def test_comeet_invalid_uid_or_token_raises_before_any_request(uid, token):
    opener = FakeOpener(fixture_bytes("comeet_empty.json"))
    with pytest.raises(ValueError) as excinfo:
        fetch_postings("comeet", uid, api_token=token, opener=opener)
    assert opener.requests == []
    if isinstance(token, str) and token.strip():
        assert token.strip() not in str(excinfo.value)


@pytest.mark.parametrize("provider", ["greenhouse", "lever", "ashby"])
def test_token_is_rejected_for_other_providers(provider):
    opener = FakeOpener(b"{}")
    with pytest.raises(ValueError) as excinfo:
        fetch_postings(provider, "example-co", api_token=TOKEN, opener=opener)
    assert opener.requests == []
    assert TOKEN not in str(excinfo.value)


def test_validators_and_mask():
    assert job_boards.normalize_comeet_uid(" zz.001 ") == "ZZ.001"
    assert job_boards.normalize_comeet_token(TOKEN.lower()) == TOKEN
    assert job_boards.mask_token(TOKEN) == MASKED
    for bad in ("", "ZZ001", "ZZ.001.002", "ZZ.001 x", None):
        with pytest.raises(ValueError):
            job_boards.normalize_comeet_uid(bad)
    for bad in ("", "xyz", "A" * 15, "A" * 65, None, 5):
        with pytest.raises(ValueError):
            job_boards.normalize_comeet_token(bad)


# ---------------------------------------------------------------------------
# Failures never leak the token
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "code,kind",
    [
        (400, "invalid_source"),
        (404, "not_found"),
        (410, "not_found"),
        (403, "unavailable"),
        (429, "unavailable"),
        (500, "unavailable"),
        (502, "unavailable"),
        (503, "unavailable"),
        (301, "unavailable"),
    ],
)
def test_comeet_status_mapping(code, kind):
    body = fixture_bytes("comeet_error_400.json")
    result = fetch(FakeOpener(http_error(code, body=body)))
    assert result.ok is False and result.postings == []
    assert result.error_kind == kind
    assert str(code) in result.error
    assert_clean(result.error)
    # The vendor's own message is never surfaced.
    assert "Invalid company uid" not in result.error


def test_comeet_non_2xx_response_status_is_mapped_too():
    result = fetch(FakeOpener(FakeResponse(b"[]", status=400)))
    assert result.error_kind == "invalid_source"
    assert_clean(result.error)


@pytest.mark.parametrize(
    "exc",
    [
        urllib.error.URLError(f"cannot reach {API_URL}"),
        urllib.error.URLError(OSError(f"refused for {TOKEN}")),
        OSError(f"socket failed {TOKEN}"),
        TimeoutError(f"slow token={TOKEN}"),
        RuntimeError(f"boom {API_URL}"),
        ValueError(f"unknown url type: '{API_URL}'"),
    ],
)
def test_comeet_transport_error_text_is_scrubbed(exc):
    result = fetch(FakeOpener(exc))
    assert result.ok is False and result.error_kind == "unavailable"
    assert_clean(result.error)


def test_comeet_read_error_text_is_scrubbed():
    response = FakeResponse(b"[]", read_error=OSError(f"reset {TOKEN} token={TOKEN}"))
    result = fetch(FakeOpener(response))
    assert result.error_kind == "unavailable"
    assert_clean(result.error)


def test_existing_providers_keep_their_error_text():
    result = fetch_postings(
        "greenhouse", "example-co", opener=FakeOpener(http_error(404, url="https://x.example/"))
    )
    assert result.error == "board not found (HTTP 404)"


# ---------------------------------------------------------------------------
# Add-time lookup of the hosted page
# ---------------------------------------------------------------------------


def lookup(opener, slug="example-corp", uid=UID, **kwargs):
    return job_boards.lookup_comeet_company(slug, uid, opener=opener, **kwargs)


def page(body: str) -> bytes:
    return body.encode()


def test_lookup_fetches_only_the_rebuilt_hosted_url():
    opener = FakeOpener(fixture_bytes("comeet_hosted_page.html"))
    result = lookup(opener)
    assert len(opener.requests) == 1
    request = opener.requests[0]
    assert request.full_url == PAGE_URL
    assert request.get_method() == "GET"
    headers = {k.lower(): v for k, v in request.header_items()}
    assert headers["user-agent"] == "jobapply-local/1"
    assert headers["accept"].startswith("text/html")
    assert "cookie" not in headers and "authorization" not in headers
    assert opener.timeouts == [20]
    assert result.ok is True
    assert (result.token, result.company_name) == (TOKEN, "Example Corp")


def test_lookup_quotes_the_slug():
    opener = FakeOpener(fixture_bytes("comeet_hosted_page.html"))
    lookup(opener, slug="a b/c?x=1#f")
    assert opener.requests[0].full_url == f"https://www.comeet.com/jobs/a%20b%2Fc%3Fx%3D1%23f/{UID}"


def test_lookup_reads_the_embed_form_and_entity_escaped_json():
    embed = page(
        'x COMEET.init({ "token": "%s", "company-uid": "ZZ.001", '
        '"company-name": "Example Corp", "color": "#fff" });' % TOKEN.lower()
    )
    result = lookup(FakeOpener(embed))
    assert (result.ok, result.token, result.company_name) == (True, TOKEN, "Example Corp")
    escaped = page(
        "&quot;company_uid&quot;: &quot;ZZ.001&quot;, &quot;token&quot;: &quot;%s&quot;, "
        "&quot;company_name&quot;: &quot;Example &amp;amp; Co&quot;" % TOKEN
    )
    result = lookup(FakeOpener(escaped))
    assert (result.ok, result.token) == (True, TOKEN)


def test_lookup_ignores_a_token_key_far_from_the_uid():
    far = "x" * 3000
    body = page('"token": "%s" %s "company_uid": "ZZ.001"' % (TOKEN, far))
    result = lookup(FakeOpener(body))
    assert result.ok is False and result.token is None
    assert result.error
    assert TOKEN not in result.error


def test_lookup_picks_the_token_next_to_the_uid():
    other = "0123456789ABCDEF0123456789ABCDEF01234567"
    body = page(
        '{"token": "%s"} %s {"company_uid": "ZZ.001", "token": "%s"}' % (other, "y" * 1500, TOKEN)
    )
    assert lookup(FakeOpener(body)).token == TOKEN


def test_lookup_name_is_optional_trimmed_and_cut():
    body = '"company_uid": "ZZ.001", "token": "%s"' % TOKEN
    assert lookup(FakeOpener(page(body))).company_name is None
    long_name = page(body + ', "company_name": "  ' + "N" * 700 + '  "')
    assert lookup(FakeOpener(long_name)).company_name == "N" * 512


@pytest.mark.parametrize(
    "fixture", ["comeet_hosted_page_no_token.html", "comeet_hosted_page_other_uid.html"]
)
def test_lookup_rejects_a_page_without_token_or_with_another_uid(fixture):
    result = lookup(FakeOpener(fixture_bytes(fixture)))
    assert result.ok is False and result.token is None
    assert result.error
    assert TOKEN not in result.error and "Other Corp" not in result.error


@pytest.mark.parametrize(
    "outcome",
    [
        http_error(301, url=PAGE_URL),
        http_error(404, url=PAGE_URL),
        http_error(500, url=PAGE_URL),
        urllib.error.URLError(f"unreachable <b>{TOKEN}</b>"),
        OSError(f"reset {TOKEN}"),
        RuntimeError(f"boom {TOKEN}"),
        b"<html>" + b"z" * (job_boards.MAX_RESPONSE_BYTES + 10),
    ],
)
def test_lookup_failures_carry_a_fixed_message(outcome):
    result = lookup(FakeOpener(outcome))
    assert result.ok is False and result.token is None and result.company_name is None
    assert result.error
    assert TOKEN not in result.error
    assert "<" not in result.error


def test_lookup_rejects_bad_arguments_before_any_request():
    opener = FakeOpener(b"")
    for slug, uid in (("", UID), ("example-corp", "nope"), ("example-corp", "")):
        with pytest.raises(ValueError):
            lookup(opener, slug=slug, uid=uid)
    assert opener.requests == []


# ---------------------------------------------------------------------------
# Sources API
# ---------------------------------------------------------------------------


@pytest.fixture()
def router(discovery_client):
    return _mod("app.routers.discovery")


@pytest.fixture()
def install_lookup(discovery_client, router):
    def install(opener):
        discovery_client.app.dependency_overrides[router.get_comeet_lookup] = lambda: (
            lambda slug, uid: job_boards.lookup_comeet_company(slug, uid, opener=opener)
        )

    yield install
    discovery_client.app.dependency_overrides.clear()


def hosted_opener() -> FakeOpener:
    return FakeOpener(fixture_bytes("comeet_hosted_page.html"))


def explicit(**overrides):
    body = {
        "provider": "comeet",
        "board_token": UID,
        "api_token": TOKEN,
        "company_name": "Example Corp",
    }
    body.update(overrides)
    return body


def stored_token(source_id: str):
    models = _mod("app.models")
    with session() as db:
        return db.get(models.DiscoverySource, source_id).api_token


def test_parse_comeet_url_accepts_and_normalises(router):
    for url in (
        "https://www.comeet.com/jobs/example-corp/ZZ.001",
        "https://comeet.com/jobs/example-corp/zz.001/",
        "https://WWW.Comeet.com/jobs/example-corp/ZZ.001/some-role/CC.101?x=1#frag",
        "  https://www.comeet.com/jobs/example-corp/ZZ.001  ",
    ):
        assert router.parse_comeet_url(url) == ("example-corp", UID), url


@pytest.mark.parametrize(
    "url",
    [
        "http://www.comeet.com/jobs/example-corp/ZZ.001",
        "https://www.comeet.co/jobs/example-corp/ZZ.001",
        "https://comeet.com.evil.example/jobs/example-corp/ZZ.001",
        "https://www.comeet.com.evil.example/jobs/example-corp/ZZ.001",
        "https://evilcomeet.com/jobs/example-corp/ZZ.001",
        "https://api.comeet.com/jobs/example-corp/ZZ.001",
        "https://user@www.comeet.com/jobs/example-corp/ZZ.001",
        "https://www.comeet.com:8443/jobs/example-corp/ZZ.001",
        "https://www.comeet.com:443/jobs/example-corp/ZZ.001",
        "https://www.comeet.com/jobs/example-corp/BADUID",
        "https://www.comeet.com/jobs/ZZ.001",
        "https://www.comeet.com/jobs/",
        "https://www.comeet.com/careers/example-corp/ZZ.001",
        "https://www.comeet.com/jobs/exa%2Fmple/ZZ.001",
        "https://www.comeet.com/jobs/../ZZ.001",
        "ftp://www.comeet.com/jobs/example-corp/ZZ.001",
        "not a url",
        "",
    ],
)
def test_parse_comeet_url_rejects(router, url):
    with pytest.raises(ValueError):
        router.parse_comeet_url(url)


def test_add_comeet_by_url_makes_one_request_and_stores_the_token(
    discovery_client, install_lookup
):
    opener = hosted_opener()
    install_lookup(opener)
    r = discovery_client.post(
        "/discovery/sources",
        json={"board_url": "https://www.comeet.com/jobs/example-corp/ZZ.001/some-role/CC.101?x=1"},
    )
    assert r.status_code == 201, r.text
    assert [req.full_url for req in opener.requests] == [PAGE_URL]
    body = r.json()
    assert body["provider"] == "comeet"
    assert body["board_token"] == UID
    assert body["company_name"] == "Example Corp"
    assert body["enabled"] is True
    assert body["api_token_masked"] == MASKED
    assert "api_token" not in body
    assert TOKEN not in r.text
    assert stored_token(body["id"]) == TOKEN


def test_add_comeet_by_url_payload_name_wins_and_bare_host_is_normalised(
    discovery_client, install_lookup
):
    opener = hosted_opener()
    install_lookup(opener)
    r = discovery_client.post(
        "/discovery/sources",
        json={
            "board_url": "https://comeet.com/jobs/example-corp/zz.001",
            "company_name": "Typed Name",
            "enabled": False,
        },
    )
    assert r.status_code == 201, r.text
    assert [req.full_url for req in opener.requests] == [PAGE_URL]
    assert r.json()["company_name"] == "Typed Name"
    assert r.json()["enabled"] is False


def test_add_comeet_by_url_falls_back_to_the_slug_without_a_page_name(
    discovery_client, install_lookup
):
    install_lookup(FakeOpener(page('"company_uid": "ZZ.001", "token": "%s"' % TOKEN)))
    r = discovery_client.post(
        "/discovery/sources",
        json={"board_url": "https://www.comeet.com/jobs/example-corp/ZZ.001"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["company_name"] == "example-corp"


@pytest.mark.parametrize(
    "url",
    [
        "http://www.comeet.com/jobs/example-corp/ZZ.001",
        "https://www.comeet.co/jobs/example-corp/ZZ.001",
        "https://comeet.com.evil.example/jobs/example-corp/ZZ.001",
        "https://user@www.comeet.com/jobs/example-corp/ZZ.001",
        "https://www.comeet.com:8443/jobs/example-corp/ZZ.001",
        "https://www.comeet.com/jobs/example-corp/BADUID",
        "https://www.comeet.com/jobs/ZZ.001",
        "https://example.com/jobs/example-corp/ZZ.001",
    ],
)
def test_add_comeet_by_rejected_url_is_422_without_a_request(discovery_client, install_lookup, url):
    opener = hosted_opener()
    install_lookup(opener)
    r = discovery_client.post("/discovery/sources", json={"board_url": url})
    assert r.status_code == 422, r.text
    assert opener.requests == []
    assert discovery_client.get("/discovery/sources").json() == []


@pytest.mark.parametrize(
    "outcome",
    [
        fixture_bytes("comeet_hosted_page_no_token.html"),
        fixture_bytes("comeet_hosted_page_other_uid.html"),
        http_error(301, url=PAGE_URL),
        http_error(500, url=PAGE_URL),
        OSError("unreachable"),
    ],
)
def test_add_comeet_lookup_failure_is_422_and_says_to_enter_by_hand(
    discovery_client, install_lookup, outcome
):
    opener = FakeOpener(outcome)
    install_lookup(opener)
    r = discovery_client.post(
        "/discovery/sources",
        json={"board_url": "https://www.comeet.com/jobs/example-corp/ZZ.001"},
    )
    assert r.status_code == 422, r.text
    assert len(opener.requests) == 1
    assert "by hand" in r.json()["detail"]["message"]
    assert TOKEN not in r.text
    assert discovery_client.get("/discovery/sources").json() == []


def test_add_comeet_duplicate_is_409_without_the_lookup_request(discovery_client, install_lookup):
    assert discovery_client.post("/discovery/sources", json=explicit()).status_code == 201
    opener = hosted_opener()
    install_lookup(opener)
    r = discovery_client.post(
        "/discovery/sources",
        json={"board_url": "https://www.comeet.com/jobs/example-corp/ZZ.001"},
    )
    assert r.status_code == 409, r.text
    assert opener.requests == []
    assert len(discovery_client.get("/discovery/sources").json()) == 1


def test_explicit_comeet_create_normalises_the_token(discovery_client, install_lookup):
    opener = hosted_opener()
    install_lookup(opener)
    r = discovery_client.post(
        "/discovery/sources", json=explicit(api_token=f" {TOKEN.lower()} ", board_token="zz.001")
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["provider"], body["board_token"]) == ("comeet", UID)
    assert body["api_token_masked"] == MASKED
    assert TOKEN not in r.text and TOKEN.lower() not in r.text
    assert stored_token(body["id"]) == TOKEN
    assert opener.requests == []  # no lookup for the explicit form


@pytest.mark.parametrize(
    "overrides",
    [
        {"api_token": None},
        {"api_token": ""},
        {"api_token": "ABCDEF012345678"},
        {"api_token": "A" * 65},
        {"api_token": "G" * 20},
        {"api_token": "<script>" + "A" * 20},
        {"board_token": "not-a-uid"},
        {"board_token": "ZZ.00123"},
        {"company_name": ""},
        {"provider": "greenhouse", "board_token": "example-co"},
        {"provider": "lever", "board_token": "example-co"},
        {"provider": "ashby", "board_token": "example-co"},
        {"board_url": "https://www.comeet.com/jobs/example-corp/ZZ.001"},
        {"board_url": "https://jobs.lever.co/example-co", "provider": None, "board_token": None},
    ],
)
def test_explicit_comeet_create_validation_never_echoes_the_token(
    discovery_client, install_lookup, overrides
):
    install_lookup(hosted_opener())
    body = explicit(**overrides)
    r = discovery_client.post("/discovery/sources", json=body)
    assert r.status_code == 422, r.text
    token = body.get("api_token")
    if isinstance(token, str) and token:
        assert token not in r.text
    assert discovery_client.get("/discovery/sources").json() == []


def test_a_greenhouse_source_has_no_masked_token(discovery_client):
    r = discovery_client.post(
        "/discovery/sources",
        json={"provider": "greenhouse", "board_token": "example-co", "company_name": "Example Corp"},
    )
    assert r.status_code == 201
    assert r.json()["api_token_masked"] is None


def test_sources_endpoints_return_only_the_masked_token(discovery_client):
    gh = discovery_client.post(
        "/discovery/sources",
        json={"provider": "greenhouse", "board_token": "example-co", "company_name": "Example Corp"},
    ).json()
    created = discovery_client.post("/discovery/sources", json=explicit())
    assert created.status_code == 201
    comeet = created.json()

    listed = discovery_client.get("/discovery/sources")
    patched = discovery_client.patch(f"/discovery/sources/{comeet['id']}", json={"enabled": False})
    for response in (created, listed, patched):
        assert TOKEN not in response.text and TOKEN.lower() not in response.text
        assert "api_token\"" not in response.text
    rows = {row["provider"]: row for row in listed.json()}
    assert rows["comeet"]["api_token_masked"] == MASKED
    assert patched.json()["api_token_masked"] == MASKED
    assert rows["greenhouse"]["api_token_masked"] is None
    assert set(rows["greenhouse"]) == {
        "id", "provider", "board_token", "company_name", "enabled", "last_polled_at",
        "last_error", "created_at", "updated_at", "api_token_masked", "browser",
        "resting",
    }  # fmt: skip
    assert gh["api_token_masked"] is None


def test_patch_cannot_change_the_token(discovery_client):
    comeet = discovery_client.post("/discovery/sources", json=explicit()).json()
    r = discovery_client.patch(f"/discovery/sources/{comeet['id']}", json={"api_token": TOKEN})
    assert r.status_code == 422
    assert TOKEN not in r.text
    assert stored_token(comeet["id"]) == TOKEN


def test_existing_db_without_api_token_upgrades_on_startup(discovery_client):
    import sqlalchemy as sa

    from app import db
    from app.main import create_app

    with db.engine.begin() as conn:
        conn.execute(sa.text("ALTER TABLE discovery_sources DROP COLUMN api_token"))
        conn.execute(
            sa.text(
                "INSERT INTO discovery_sources (id, provider, board_token, company_name, "
                "enabled, created_at, updated_at) VALUES "
                "('legacy-1', 'greenhouse', 'example-co', 'Example Corp', 1, "
                "'2024-01-01 00:00:00', '2024-01-01 00:00:00')"
            )
        )
    cols = {c["name"] for c in sa.inspect(db.engine).get_columns("discovery_sources")}
    assert "api_token" not in cols

    create_app()

    columns = {c["name"]: c for c in sa.inspect(db.engine).get_columns("discovery_sources")}
    assert "api_token" in columns and columns["api_token"]["nullable"] is True
    with db.engine.begin() as conn:
        assert conn.execute(sa.text("SELECT api_token FROM discovery_sources")).scalar() is None
    db.ensure_runtime_columns()  # idempotent
    listed = [r for r in discovery_client.get("/discovery/sources").json() if r["id"] == "legacy-1"]
    assert len(listed) == 1
    assert listed[0]["api_token_masked"] is None
    assert listed[0]["board_token"] == "example-co"


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


def add_source(provider="comeet", board_token=UID, api_token=TOKEN, name="Example Corp") -> str:
    models = _mod("app.models")
    with session() as db:
        src = models.DiscoverySource(
            provider=provider,
            board_token=board_token,
            company_name=name,
            api_token=api_token,
        )
        db.add(src)
        db.commit()
        return src.id


@pytest.fixture()
def use_fetch(discovery_client, router):
    def install(fetch_fn):
        discovery_client.app.dependency_overrides[router.get_board_fetcher] = lambda: fetch_fn

    yield install
    discovery_client.app.dependency_overrides.clear()


def real_fetch(opener):
    def fetch_fn(provider, board_token, **kwargs):
        return job_boards.fetch_postings(provider, board_token, opener=opener, **kwargs)

    return fetch_fn


def all_text(*values) -> str:
    return "\n".join(str(v) for v in values)


def stored_texts() -> str:
    """Every stored string of the watchlist, runs and captures."""
    models = _mod("app.models")
    parts = []
    with session() as db:
        for model in (models.DiscoverySource, models.DiscoveryRun, models.JobCapture):
            for row in db.query(model).all():
                for column in model.__table__.columns:
                    if column.name == "api_token":
                        continue
                    parts.append(str(getattr(row, column.name)))
    return "\n".join(parts)


def test_comeet_board_run_files_and_dedupes(discovery_client, use_fetch):
    add_source()
    opener = FakeOpener(fixture_bytes("comeet_positions.json"))
    use_fetch(real_fetch(opener))

    first = discovery_client.post("/discovery/run")
    assert first.status_code == 201, first.text
    result = first.json()["source_results"][0]
    assert result["provider"] == "comeet"
    assert result["board_token"] == UID
    assert result["error_kind"] is None
    assert (result["fetched"], result["created"], result["duplicate"]) == (9, 9, 0)
    assert len(opener.requests) == 1
    assert opener.requests[0].full_url == API_URL

    models = _mod("app.models")
    with session() as db:
        rows = db.query(models.JobCapture).all()
        assert len(rows) == 9
        assert {r.source_platform for r in rows} == {"comeet"}
        assert {r.capture_method for r in rows} == {"ats_board_poll"}
        assert {r.external_job_id for r in rows} == {f"ZZ.001:CC.{n}" for n in (101, 102, 103, 104, 105, 106, 107, 108, 112)}
        assert all(r.user_confirmed is False for r in rows)
    assert_clean(stored_texts())

    second = discovery_client.post("/discovery/run", json={"again": True}).json()["source_results"][0]
    assert (second["fetched"], second["created"], second["duplicate"]) == (9, 0, 9)
    assert len(opener.requests) == 2


def test_comeet_400_is_invalid_source_and_other_sources_continue(discovery_client, use_fetch):
    comeet_id = add_source()
    add_source(provider="greenhouse", board_token="example-co", api_token=None)
    opener = FakeOpener(http_error(400, body=fixture_bytes("comeet_error_400.json")))

    def fetch_fn(provider, board_token, **kwargs):
        if provider == "comeet":
            return job_boards.fetch_postings(provider, board_token, opener=opener, **kwargs)
        return BoardFetchResult(ok=True)

    use_fetch(fetch_fn)
    results = {
        r["provider"]: r for r in discovery_client.post("/discovery/run").json()["source_results"]
    }
    assert results["comeet"]["error_kind"] == "invalid_source"
    assert results["greenhouse"]["error_kind"] is None
    assert_clean(results["comeet"]["error"])
    models = _mod("app.models")
    with session() as db:
        assert db.get(models.DiscoverySource, comeet_id).last_error == results["comeet"]["error"]


@pytest.mark.parametrize(
    "outcome",
    [
        RuntimeError(f"boom {TOKEN} https://www.comeet.co/x?token={TOKEN}"),
        ValueError(f"bad token {TOKEN.lower()}"),
        BoardFetchResult(ok=False, error=f"failed for token={TOKEN}", error_kind="unavailable"),
    ],
)
def test_token_never_reaches_run_records_last_error_or_logs(
    discovery_client, use_fetch, caplog, outcome
):
    add_source()

    def fetch_fn(provider, board_token, **kwargs):
        assert kwargs == {"api_token": TOKEN}
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    use_fetch(fetch_fn)
    with caplog.at_level(logging.DEBUG):
        response = discovery_client.post("/discovery/run")
    assert response.status_code == 201, response.text
    assert response.json()["source_results"][0]["error_kind"] in ("unavailable", "invalid_source")
    assert_clean(response.text)
    assert_clean(stored_texts())
    assert_clean(discovery_client.get("/discovery/sources").text)
    logged = all_text(
        *(
            [r.getMessage(), r.exc_text or "", r.exc_info and repr(r.exc_info[1]) or ""]
            for r in caplog.records
        )
    )
    assert_clean(logged)


def test_token_never_reaches_a_run_when_the_transport_fails(discovery_client, use_fetch, caplog):
    add_source()
    opener = FakeOpener(urllib.error.URLError(f"cannot reach {API_URL}"))
    use_fetch(real_fetch(opener))
    with caplog.at_level(logging.DEBUG):
        response = discovery_client.post("/discovery/run")
    assert response.json()["source_results"][0]["error_kind"] == "unavailable"
    assert_clean(response.text)
    assert_clean(stored_texts())
    assert_clean(all_text(*(r.getMessage() for r in caplog.records)))


def test_comeet_source_without_a_token_is_invalid_source(discovery_client, use_fetch):
    add_source(api_token=None)
    opener = FakeOpener(b"[]")
    use_fetch(real_fetch(opener))
    result = discovery_client.post("/discovery/run").json()["source_results"][0]
    assert result["error_kind"] == "invalid_source"
    assert opener.requests == []


def test_two_argument_fetch_still_works_for_the_existing_providers(discovery_client, use_fetch):
    add_source(provider="greenhouse", board_token="example-co", api_token=None)
    calls = []

    def fetch_fn(provider, board_token):
        calls.append((provider, board_token))
        return BoardFetchResult(ok=True)

    use_fetch(fetch_fn)
    result = discovery_client.post("/discovery/run").json()["source_results"][0]
    assert result["error_kind"] is None
    assert calls == [("greenhouse", "example-co")]
