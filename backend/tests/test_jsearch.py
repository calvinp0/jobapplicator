"""JSearch searches as a discovery source (ADR-016).

No test reaches the network: every request goes to a fake opener that records
it and answers from a fixture or a status code.
"""

from __future__ import annotations

import importlib
import io
import json
import socket
import sys
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from app import job_boards

FIXTURE = Path(__file__).parent / "fixtures" / "job_boards" / "jsearch_search_v2.json"
UTC = timezone.utc
NOW = datetime(2025, 3, 1, 12, 0, 0, tzinfo=UTC)
KEY = "test-key-0123456789abcd"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network access attempted in a JSearch test")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(job_boards, "_default_opener", blocked)
    monkeypatch.delenv("JSEARCH_API_KEY", raising=False)


@pytest.fixture()
def discovery_client(request):
    for mod_name in (
        "app.discovery",
        "app.routers.discovery",
        "app.discovery_settings",
        "app.jsearch_settings",
        "app.jsearch",
    ):
        sys.modules.pop(mod_name, None)
    return request.getfixturevalue("client")


def _mod(name: str):
    return importlib.import_module(name)


def session():
    return sys.modules["app.db"].SessionLocal()


class _Resp:
    def __init__(self, body: bytes, status: int = 200):
        self._buf = io.BytesIO(body)
        self.status = status

    def read(self, n=-1):
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Opener:
    """Answers every request with ``body``, or raises HTTP ``status``."""

    def __init__(self, body: bytes | None = None, status: int = 200):
        self.body = FIXTURE.read_bytes() if body is None else body
        self.status = status
        self.requests: list = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        if self.status != 200:
            raise urllib.error.HTTPError(request.full_url, self.status, "error", {}, None)
        return _Resp(self.body)


def _jsearch():
    return _mod("app.jsearch")


# ---------------------------------------------------------------------------
# The search token
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("il:python developer in Haifa", "il:python developer in Haifa"),
        ("  US :  data   engineer  ", "us:data engineer"),
    ],
)
def test_token_is_country_then_query(raw, expected):
    assert _jsearch().normalize_token(raw) == expected


@pytest.mark.parametrize("raw", ["python developer", "isr:python", "1l:python", "il:", "il:x", f"il:{'q' * 201}"])
def test_bad_token_is_refused(raw):
    with pytest.raises(ValueError):
        _jsearch().normalize_token(raw)


@pytest.mark.parametrize(
    "age, window",
    [
        (None, "month"),
        (timedelta(hours=20), "today"),
        (timedelta(days=2), "3days"),
        (timedelta(days=6), "week"),
        (timedelta(days=30), "month"),
    ],
)
def test_date_window_covers_the_time_since_the_last_check(age, window):
    last = None if age is None else NOW - age
    assert _jsearch().date_posted_since(last, NOW) == window


def test_naive_last_check_is_read_as_utc():
    naive = (NOW - timedelta(hours=2)).replace(tzinfo=None)
    assert _jsearch().date_posted_since(naive, NOW) == "today"


# ---------------------------------------------------------------------------
# One request per search
# ---------------------------------------------------------------------------


def test_fetch_sends_one_get_with_the_key_in_a_header():
    opener = Opener()
    result = _jsearch().fetch("il:python developer in Haifa", key=KEY, date_posted="week", opener=opener)
    assert result.ok, result.error
    assert len(opener.requests) == 1
    request = opener.requests[0]
    assert request.get_method() == "GET"
    parts = urlsplit(request.full_url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://api.openwebninja.com/jsearch/search-v2"
    assert parse_qs(parts.query) == {
        "query": ["python developer in Haifa"],
        "country": ["il"],
        "date_posted": ["week"],
        "num_pages": ["1"],
    }
    # The key travels in a header only, never in the URL.
    assert request.get_header("X-api-key") == KEY
    assert KEY not in request.full_url


def test_fetch_without_a_key_sends_nothing():
    opener = Opener()
    result = _jsearch().fetch("il:python", key=None, opener=opener)
    assert not result.ok
    assert result.error_kind == "needs_key"
    assert opener.requests == []


def test_postings_are_mapped_and_unusable_rows_dropped():
    result = _jsearch().fetch("il:python", key=KEY, opener=Opener())
    assert [p.title for p in result.postings] == ["Backend Python Developer", "Python Engineer, Platform"]
    first, second = result.postings

    assert first.provider == "jsearch"
    assert first.external_job_id == "Zx9aExample1=="
    assert first.company_name == "Example Labs"
    assert first.location == "Haifa, Haifa District, Israel"
    assert first.remote is False
    assert first.description_text.startswith("Build data services in Python.")
    assert first.posted_at == datetime(2025, 2, 27, 8, 0, tzinfo=UTC)
    # No direct option: JSearch's apply link, canonicalized so an alert-email
    # capture of the same LinkedIn job is found by URL.
    assert first.url.startswith("https://www.linkedin.com/jobs/view/4123456789")
    assert first.canonical_url == "https://www.linkedin.com/jobs/view/4123456789"

    # The employer's own site wins over the aggregator's link.
    assert second.url == "https://boards.greenhouse.io/acmerobotics/jobs/7001"
    assert second.remote is True
    assert second.location == "IL"
    assert second.posted_at == datetime.fromtimestamp(1740700000, tz=UTC)


def test_list_shaped_data_is_read_too():
    payload = json.loads(FIXTURE.read_text())
    payload["data"] = payload["data"]["jobs"]
    result = _jsearch().fetch("il:python", key=KEY, opener=Opener(json.dumps(payload).encode()))
    assert result.ok
    assert len(result.postings) == 2


@pytest.mark.parametrize("body", [b"not json", b'{"data": 5}', b'{"status": "OK"}'])
def test_unexpected_response_is_a_bad_payload(body):
    result = _jsearch().fetch("il:python", key=KEY, opener=Opener(body))
    assert not result.ok
    assert result.error_kind == "bad_payload"


@pytest.mark.parametrize(
    "status, kind",
    [(401, "key_rejected"), (403, "key_rejected"), (429, "rate_limited"), (500, "unavailable")],
)
def test_http_errors_say_what_to_do_and_never_quote_the_key(status, kind):
    result = _jsearch().fetch("il:python", key=KEY, opener=Opener(status=status))
    assert not result.ok
    assert result.error_kind == kind
    assert KEY not in (result.error or "")


def test_fetch_postings_routes_jsearch_and_refuses_a_comeet_token():
    result = job_boards.fetch_postings("jsearch", "IL:python", jsearch_key=KEY, opener=Opener())
    assert result.ok
    with pytest.raises(ValueError):
        job_boards.fetch_postings("jsearch", "il:python", api_token="0" * 16, opener=Opener())


# ---------------------------------------------------------------------------
# The key in Settings
# ---------------------------------------------------------------------------


def test_key_is_saved_and_shown_only_by_its_last_four(discovery_client):
    client = discovery_client
    assert client.get("/settings/jsearch").json() == {
        "configured": False,
        "source": "none",
        "key_last4": None,
    }
    r = client.put("/settings/jsearch", json={"api_key": f"  {KEY}  "})
    assert r.status_code == 200, r.text
    assert r.json() == {"configured": True, "source": "settings", "key_last4": KEY[-4:]}
    assert KEY not in r.text
    assert KEY not in client.get("/settings/jsearch").text

    r = client.delete("/settings/jsearch")
    assert r.json()["configured"] is False


def test_environment_key_is_used_when_none_is_saved(discovery_client, monkeypatch):
    monkeypatch.setenv("JSEARCH_API_KEY", KEY)
    assert discovery_client.get("/settings/jsearch").json() == {
        "configured": True,
        "source": "environment",
        "key_last4": KEY[-4:],
    }


@pytest.mark.parametrize("bad", ["short", "has a space in it", "x" * 201])
def test_a_bad_key_is_refused_without_echoing_it(discovery_client, bad):
    r = discovery_client.put("/settings/jsearch", json={"api_key": bad})
    assert r.status_code == 422
    assert bad not in r.text


# ---------------------------------------------------------------------------
# Adding a search
# ---------------------------------------------------------------------------


def test_a_search_is_added_as_a_source_named_by_its_query(discovery_client):
    r = discovery_client.post(
        "/discovery/sources",
        json={"provider": "jsearch", "board_token": "IL:  python developer  in Haifa"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["provider"] == "jsearch"
    assert body["board_token"] == "il:python developer in Haifa"
    assert body["company_name"] == "python developer in Haifa"

    again = discovery_client.post(
        "/discovery/sources",
        json={"provider": "jsearch", "board_token": "il:python developer in Haifa"},
    )
    assert again.status_code == 409


def test_a_search_without_a_country_is_refused(discovery_client):
    r = discovery_client.post(
        "/discovery/sources", json={"provider": "jsearch", "board_token": "python developer"}
    )
    assert r.status_code == 422
    assert "country" in r.text


# ---------------------------------------------------------------------------
# A run
# ---------------------------------------------------------------------------


def _add_search(token="il:python developer in Haifa", last_polled_at=None) -> str:
    models = _mod("app.models")
    with session() as db:
        src = models.DiscoverySource(
            provider="jsearch",
            board_token=token,
            company_name=token.partition(":")[2],
            enabled=True,
            last_polled_at=last_polled_at,
        )
        db.add(src)
        db.commit()
        return src.id


def _run(fetch):
    discovery = _mod("app.discovery")
    with session() as db:
        result = discovery.run_discovery(db, fetch=fetch, now=NOW)
        return result.status, result.source_results


def _captures():
    models = _mod("app.models")
    with session() as db:
        return db.query(models.JobCapture).order_by(models.JobCapture.title).all()


def _real_fetch(opener):
    real = job_boards.fetch_postings

    def fetch(provider, board_token, **kwargs):
        return real(provider, board_token, opener=opener, **kwargs)

    return fetch


def test_a_run_files_search_results_as_unconfirmed_aggregator_captures(discovery_client):
    discovery_client.put("/settings/jsearch", json={"api_key": KEY})
    _add_search(last_polled_at=NOW - timedelta(days=3))
    opener = Opener()

    status, results = _run(_real_fetch(opener))

    assert status == "completed"
    assert len(opener.requests) == 1
    # Asked only for what is new since the search's last check.
    assert parse_qs(urlsplit(opener.requests[0].full_url).query)["date_posted"] == ["3days"]
    rows = _captures()
    assert [c.title for c in rows] == ["Backend Python Developer", "Python Engineer, Platform"]
    for capture in rows:
        assert capture.capture_method == "aggregator_search"
        assert capture.source_platform == "jsearch"
        assert capture.user_confirmed is False
        assert KEY not in (capture.diagnostics_json or "")
    assert KEY not in json.dumps(results, default=str)


def test_search_results_are_never_held_back_by_the_limit(discovery_client):
    """What a search leaves behind may not come round again, unlike a board's."""
    discovery_client.put("/settings/jsearch", json={"api_key": KEY})
    filters = discovery_client.get("/discovery/filters").json()
    discovery_client.put("/discovery/filters", json={**filters, "max_new_per_run": 1})
    _add_search()

    _, results = _run(_real_fetch(Opener()))

    assert len(_captures()) == 2
    assert (results[0]["created"], results[0]["over_limit"]) == (2, 0)


def test_a_search_rests_between_runs_unless_it_failed_or_is_asked_for(discovery_client):
    discovery_client.put("/settings/jsearch", json={"api_key": KEY})
    source_id = _add_search(last_polled_at=NOW - timedelta(days=1))
    models, discovery = _mod("app.models"), _mod("app.discovery")

    def requests(**kwargs):
        opener = Opener()
        with session() as db:
            discovery.run_discovery(db, fetch=_real_fetch(opener), now=NOW, **kwargs)
        with session() as db:
            db.get(models.DiscoverySource, source_id).last_polled_at = NOW - timedelta(days=1)
            db.commit()
        return len(opener.requests)

    assert requests() == 0
    assert requests(source_ids=[source_id]) == 1
    with session() as db:
        db.get(models.DiscoverySource, source_id).last_error = "rate limited"
        db.commit()
    assert requests() == 1


def test_a_company_search_always_asks_for_the_month(discovery_client):
    discovery_client.put("/settings/jsearch", json={"api_key": KEY})
    _add_search("il:@Google", last_polled_at=NOW - timedelta(days=3))
    opener = Opener()

    _run(_real_fetch(opener))

    assert parse_qs(urlsplit(opener.requests[0].full_url).query)["date_posted"] == ["month"]


def test_a_run_without_a_key_sends_nothing_and_says_so(discovery_client):
    _add_search()
    opener = Opener()

    status, results = _run(_real_fetch(opener))

    assert status == "completed"
    assert opener.requests == []
    assert results[0]["error_kind"] == "needs_key"
    assert _captures() == []


def test_a_used_up_quota_is_that_search_error_not_a_failed_run(discovery_client):
    discovery_client.put("/settings/jsearch", json={"api_key": KEY})
    _add_search()

    status, results = _run(_real_fetch(Opener(status=429)))

    assert status == "completed"
    assert results[0]["error_kind"] == "rate_limited"
    assert KEY not in json.dumps(results, default=str)


def test_a_posting_already_filed_from_an_alert_email_is_not_filed_again(discovery_client):
    discovery_client.put("/settings/jsearch", json={"api_key": KEY})
    models = _mod("app.models")
    with session() as db:
        db.add(
            models.JobCapture(
                source_platform="linkedin",
                capture_method="gmail_job_alert",
                source_url="https://www.linkedin.com/jobs/view/4123456789",
                external_url="https://www.linkedin.com/jobs/view/4123456789",
                canonical_url="https://www.linkedin.com/jobs/view/4123456789",
                external_job_id="4123456789",
                company="Example Labs",
                title="Backend Python Developer (alert)",
                description_text="",
                captured_at=NOW - timedelta(days=1),
                user_confirmed=False,
            )
        )
        db.commit()
    _add_search()

    _run(_real_fetch(Opener()))

    titles = [c.title for c in _captures()]
    assert titles == ["Backend Python Developer (alert)", "Python Engineer, Platform"]


def test_the_same_posting_from_two_searches_is_filed_once(discovery_client):
    discovery_client.put("/settings/jsearch", json={"api_key": KEY})
    _add_search("il:python developer in Haifa")
    _add_search("il:python engineer")

    status, results = _run(_real_fetch(Opener()))

    assert status == "completed"
    assert len(_captures()) == 2
