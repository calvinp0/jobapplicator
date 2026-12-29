"""Tests for the LinkedIn job-alert check: ``POST /discovery/alerts/check``.

Nothing here reaches Gmail, Google or any other host. Every test runs with the
Gmail OAuth environment and token path pointed at invented values in a temp
directory, socket connects fail loudly, and the functions that build real
Google credentials or a Gmail service raise if they are ever called. The check
is driven through a fake mailbox that the router receives as a dependency.

Alert emails are invented (Example Corp, example.com, made-up job ids), see
``fixtures/job_alerts``. Parser tests run against those fixtures.

The discovery and Gmail modules are rebound to each test's database by the
``alert_client`` fixture, so nothing from ``app`` is imported at module level
here (see ``test_discovery_import.py``).
"""

from __future__ import annotations

import base64
import importlib
import json
import logging
import socket
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

UTC = timezone.utc
NOW = datetime(2025, 3, 1, 12, 0, 0, tzinfo=UTC)
FIXTURES = Path(__file__).parent / "fixtures" / "job_alerts"

SENDER = "LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>"
SUBJECT = "SUBJECT-SENTINEL 3 new jobs for Widget Engineer"
RECIPIENT = "operator@example.com"

RESULT_KEYS = {
    "source_id",
    "provider",
    "board_token",
    "company_name",
    "fetched",
    "filtered_out",
    "duplicate",
    "created",
    "over_limit",
    "error_kind",
    "error",
}


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Guards, fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def isolated_gmail(monkeypatch, tmp_path):
    """Invented OAuth config, a token path in tmp, and no sockets."""
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-id.example.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-example")
    monkeypatch.setenv(
        "GOOGLE_REDIRECT_URI", "http://localhost:8000/gmail/oauth/callback"
    )
    monkeypatch.setenv("GMAIL_TOKEN_PATH", str(tmp_path / "gmail" / "token.json"))
    hits: list[str] = []

    def blocked(*args, **kwargs):
        hits.append("blocked")
        raise AssertionError("network access attempted in a job-alert test")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    yield hits
    assert not hits, "a test tried to reach the network or build a real Gmail client"


@pytest.fixture()
def alert_client(request, monkeypatch, isolated_gmail):
    """Fresh client with discovery and Gmail modules bound to this test's database."""
    for mod_name in (
        "app.discovery",
        "app.routers.discovery",
        "app.discovery_settings",
        "app.gmail_job_alerts",
        "app.gmail_settings",
    ):
        sys.modules.pop(mod_name, None)
    client = request.getfixturevalue("client")
    gmail_client = importlib.import_module("app.gmail_client")

    def forbidden(*args, **kwargs):
        # Recorded as well as raised: the check swallows a Gmail failure into a
        # failed run, so the teardown of ``isolated_gmail`` is what fails the test.
        isolated_gmail.append("real Gmail client")
        raise AssertionError("real Gmail client construction attempted")

    client.real_readonly_service = getattr(gmail_client, "_readonly_service", None)
    monkeypatch.setattr(gmail_client, "_credentials_from_token", forbidden)
    monkeypatch.setattr(gmail_client, "_readonly_service", forbidden)
    yield client
    client.app.dependency_overrides.clear()
    assert "googleapiclient" not in sys.modules


@pytest.fixture()
def alerts(alert_client):
    return importlib.import_module("app.gmail_job_alerts")


def _mod(name: str):
    return importlib.import_module(name)


def session():
    return sys.modules["app.db"].SessionLocal()


def connect(scopes=None):
    """Store a fake read-only token in the temp token path."""
    gmail_client = _mod("app.gmail_client")
    gmail_client.save_token(
        {
            "token": "fake-access-token",
            "refresh_token": "fake-refresh-token",
            "scopes": scopes or [gmail_client.GMAIL_READONLY_SCOPE],
            "email": None,
        }
    )


class FakeMailbox:
    """In-memory stand-in for the Gmail mailbox; records every call."""

    def __init__(self):
        self.messages: dict[str, tuple[str, str | None, str | None]] = {}
        self.queries: list[tuple[str, int]] = []
        self.gets: list[str] = []
        self.fail_list: Exception | None = None
        self.fail_get_on: str | None = None

    def add(self, mid: str, *, html=None, text=None, sender=SENDER):
        self.messages[mid] = (sender, html, text)
        return mid

    def list_message_ids(self, query: str, max_results: int) -> list[str]:
        self.queries.append((query, max_results))
        if self.fail_list is not None:
            raise self.fail_list
        return list(self.messages)[:max_results]

    def get_message(self, message_id: str):
        self.gets.append(message_id)
        if message_id == self.fail_get_on:
            raise RuntimeError("fake Gmail failure")
        sender, html, text = self.messages[message_id]
        gmail_client = _mod("app.gmail_client")
        return gmail_client.GmailMessageContent(
            from_header=sender, html=html, text=text
        )


def install(client, mailbox: FakeMailbox) -> FakeMailbox:
    router = _mod("app.routers.discovery")
    client.app.dependency_overrides[router.get_alert_mailbox] = lambda: mailbox
    return mailbox


def check(client):
    return client.post("/discovery/alerts/check")


def captures():
    models = _mod("app.models")
    with session() as db:
        return db.query(models.JobCapture).order_by(models.JobCapture.external_job_id).all()


def processed_ids() -> set[str]:
    models = _mod("app.models")
    with session() as db:
        return {
            row.gmail_message_id for row in db.query(models.ProcessedAlertMessage).all()
        }


def count(model_name: str) -> int:
    models = _mod("app.models")
    with session() as db:
        return db.query(getattr(models, model_name)).count()


def set_filters(client, **filters):
    r = client.put("/discovery/filters", json=filters)
    assert r.status_code == 200, r.text


def simple_html(*jobs: tuple[int, str, str]) -> str:
    """One paragraph per ``(id, title, "Company · Location")``."""
    rows = "".join(
        f'<p><a href="https://www.linkedin.com/comm/jobs/view/{jid}/?trackingId=t">{title}</a>'
        f"<br>{detail}</p>"
        for jid, title, detail in jobs
    )
    return f"<html><body>{rows}</body></html>"


def parse(alerts, html, text):
    """The postings of one parsed message."""
    return alerts.parse_job_alert(html, text).postings


def only_result(data: dict) -> dict:
    [res] = data["source_results"]
    return res


def posting_tuples(postings):
    return [
        (p.external_job_id, p.canonical_url, p.title, p.company, p.location)
        for p in postings
    ]


def url(jid: int) -> str:
    return f"https://www.linkedin.com/jobs/view/{jid}"


# ---------------------------------------------------------------------------
# Parser: fixtures
# ---------------------------------------------------------------------------


def test_parse_table_layout_fixture(alerts):
    postings = parse(alerts, read_fixture("table_layout.html"), None)
    assert posting_tuples(postings) == [
        ("4100000001", url(4100000001), "Senior Widget Engineer", "Example Corp", "Example City, EX"),
        ("4100000002", url(4100000002), "Widget Test Engineer", "Example Labs", "Remote"),
        ("4100000003", url(4100000003), "Staff Widget Engineer", "Example Corp", "Sample Town, EX"),
    ]


def test_parse_plain_links_fixture(alerts):
    postings = parse(alerts, read_fixture("plain_links.html"), None)
    assert posting_tuples(postings) == [
        ("4100000011", url(4100000011), "Widget Analyst", "Example Corp", "Remote"),
        ("4100000012", url(4100000012), "Widget Designer", "Example Labs", "Example City, EX"),
        ("4100000013", url(4100000013), "Widget Lead", "Example Corp", "Sample Town, EX"),
    ]


def test_parse_text_only_fixture(alerts):
    postings = parse(alerts, None, read_fixture("text_only.txt"))
    assert posting_tuples(postings) == [
        ("4100000021", url(4100000021), "Widget Support Engineer", "Example Corp", "Example City, EX"),
        ("4100000022", url(4100000022), "Widget Planner", "Example Labs", "Remote"),
        ("4100000023", url(4100000023), "Widget Buyer", "Example Corp", "Sample Town, EX"),
    ]


def test_html_part_wins_and_text_is_the_fallback(alerts):
    html = read_fixture("plain_links.html")
    text = read_fixture("text_only.txt")
    both = parse(alerts, html, text)
    assert [p.external_job_id for p in both] == ["4100000011", "4100000012", "4100000013"]
    # An HTML part with no job link falls back to the text part.
    fallback = parse(alerts, "<html><body><p>Hello</p></body></html>", text)
    assert [p.external_job_id for p in fallback] == ["4100000021", "4100000022", "4100000023"]
    assert parse(alerts, None, None) == []
    assert parse(alerts, "", "") == []


def test_parse_adversarial_fixture(alerts):
    result = alerts.parse_job_alert(read_fixture("adversarial.html"), None)
    assert posting_tuples(result.postings) == [
        ("4100000031", url(4100000031), "Valid Widget Role", "Example Corp", "Example City, EX"),
        ("4100000033", url(4100000033), "Second Valid Role", "Example Labs", "Sample Town, EX"),
    ]
    # The job link with an image and no text has no title: skipped and counted.
    assert result.untitled == 1


def test_postings_are_plain_values_without_markup(alerts):
    for name in ("table_layout.html", "plain_links.html", "adversarial.html"):
        for p in parse(alerts, read_fixture(name), None):
            for value in (p.title, p.company, p.location):
                assert value is None or ("<" not in value and "&" not in value)
                assert value is None or value == " ".join(value.split())


def test_parse_caps_body_size(alerts):
    early = simple_html((4100000051, "Early Role", "Example Corp · Remote"))
    padding = "<p>" + ("x " * 10) + "</p>"
    late = simple_html((4100000052, "Late Role", "Example Corp · Remote"))
    big = early + padding * (alerts.MAX_BODY_CHARS // len(padding) + 2) + late
    ids = [p.external_job_id for p in parse(alerts, big, None)]
    assert ids == ["4100000051"]


def test_parse_strings_cut_to_column_limits(alerts):
    long = "W" * 2000
    html = simple_html((4100000053, long, f"{long} · {long}"))
    [p] = parse(alerts, html, None)
    assert (len(p.title), len(p.company), len(p.location)) == (512, 512, 512)


def test_parse_strips_control_and_invisible_characters(alerts):
    html = (
        '<p><a href="https://www.linkedin.com/jobs/view/4100000054">'
        "Widget​   Engineer\x07</a><br>Example‌ Corp</p>"
    )
    [p] = parse(alerts, html, None)
    assert p.title == "Widget Engineer"
    assert p.company == "Example Corp"


def test_parse_caps_postings_per_message(alerts):
    jobs = [(4100001000 + n, f"Role {n}", "Example Corp · Remote") for n in range(150)]
    postings = parse(alerts, simple_html(*jobs), None)
    assert len(postings) == alerts.MAX_POSTINGS_PER_MESSAGE


def test_parse_never_keeps_recipient_text_from_a_footer(alerts):
    html = (
        '<p><a href="https://www.linkedin.com/jobs/view/4100000056">Footer Role</a></p>'
        f"<p>This email was intended for Jane Doe ({RECIPIENT})</p>"
        "<p>123 Secret Street</p><p>Springfield</p>"
    )
    [p] = parse(alerts, html, None)
    assert (p.title, p.company, p.location) == ("Footer Role", None, None)

    # An address line between the title and the company line is dropped too.
    html = (
        '<p><a href="https://www.linkedin.com/jobs/view/4100000057">Mixed Role</a>'
        f"<br>Sent to {RECIPIENT}<br>Example Corp</p>"
    )
    [p] = parse(alerts, html, None)
    assert RECIPIENT not in " ".join(filter(None, (p.title, p.company, p.location)))

    text = (
        f"Hi Jane Doe, {RECIPIENT}\n\n"
        "https://www.linkedin.com/comm/jobs/view/4100000058/?trackingId=t\n"
    )
    assert parse(alerts, None, text) == []
    text = (
        f"You are receiving this to {RECIPIENT}\n\n"
        "Text Role\nExample Corp\nhttps://www.linkedin.com/comm/jobs/view/4100000059/\n"
    )
    [p] = parse(alerts, None, text)
    assert (p.title, p.company) == ("Text Role", "Example Corp")
    assert RECIPIENT not in repr(p)

    # A footer line ends its paragraph in text, as it does in HTML.
    text = (
        "Role A\nThis email was intended for Jane Doe\n123 Secret Street\n"
        "https://www.linkedin.com/jobs/view/4100000007"
    )
    assert parse(alerts, None, text) == []
    text = (
        "Role B\nExample Corp\nhttps://www.linkedin.com/jobs/view/4100000008\n\n"
        "This email was intended for Jane Doe\n123 Secret Street\n\n"
        "https://www.linkedin.com/jobs/view/4100000009\n"
    )
    found = parse(alerts, None, text)
    assert [p.title for p in found] == ["Role B"]
    assert "Secret Street" not in repr(found)
    # A greeting in the link's own paragraph is not a title, nor are the lines after it.
    for same_paragraph in (
        "Hi Jane Doe,\nhttps://www.linkedin.com/jobs/view/4100000020",
        "Hello Jane Doe\n123 Secret Street\nhttps://www.linkedin.com/jobs/view/4100000021",
        "Hi,\n\nhttps://www.linkedin.com/jobs/view/4100000022",
    ):
        found = parse(alerts, None, same_paragraph)
        assert "Jane" not in repr(found) and "Secret Street" not in repr(found)
        assert all(p.title not in ("Hi,", "Hi") for p in found)
    # A greeting paragraph is not a title.
    text = "Hi Jane Doe,\n\nhttps://www.linkedin.com/jobs/view/4100000010\n"
    assert parse(alerts, None, text) == []


def test_footer_text_is_in_no_stored_column(alert_client):
    connect()
    box = install(alert_client, FakeMailbox())
    box.add(
        "msg-footer",
        html=(
            '<p><a href="https://www.linkedin.com/jobs/view/4100000060">Footer Role</a></p>'
            f"<p>This email was intended for Jane Doe ({RECIPIENT})</p><p>123 Secret Street</p>"
        ),
        text=f"Hi Jane Doe, {RECIPIENT}\n\nhttps://www.linkedin.com/jobs/view/4100000061\n",
    )
    assert only_result(check(alert_client).json())["created"] == 1
    [capture] = captures()
    stored = json.dumps(
        {c.name: str(getattr(capture, c.name)) for c in capture.__table__.columns}
    )
    for secret in (RECIPIENT, "Jane Doe", "Secret Street"):
        assert secret not in stored


def test_parse_survives_malformed_html(alerts):
    html = '<p><a href="https://www.linkedin.com/jobs/view/4100000055">Broken<br>Example Corp<div><<<>>>&#xZZ;<a href="'
    postings = parse(alerts, html, None)
    assert [p.external_job_id for p in postings] == ["4100000055"]


# ---------------------------------------------------------------------------
# Parser: links, sender, query
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "href, expected",
    [
        ("https://www.linkedin.com/jobs/view/4100000001", "4100000001"),
        ("https://www.linkedin.com/jobs/view/4100000001/", "4100000001"),
        ("https://www.linkedin.com/comm/jobs/view/4100000001/?trackingId=a&refId=b", "4100000001"),
        ("http://www.linkedin.com/jobs/view/4100000001?trk=x", "4100000001"),
        ("https://uk.linkedin.com/jobs/view/4100000001", "4100000001"),
        ("https://linkedin.com/jobs/view/4100000001", "4100000001"),
        ("HTTPS://WWW.LINKEDIN.COM/jobs/view/4100000001", "4100000001"),
        ("  https://www.linkedin.com/jobs/view/4100000001  ", "4100000001"),
        ("https://www.linkedin.com/jobs/view/1234567890123456789", "1234567890123456789"),
        ("https://linkedin.com.example.com/jobs/view/4100000001", None),
        ("https://evil-linkedin.com/jobs/view/4100000001", None),
        ("https://notlinkedin.com/jobs/view/4100000001", None),
        ("https://www.linkedin.com.evil.example/jobs/view/4100000001", None),
        ("https://linkedin.com@example.com/jobs/view/4100000001", None),
        ("https://user@www.linkedin.com/jobs/view/1", None),
        ("https://user:pw@www.linkedin.com/jobs/view/1", None),
        ("https://example.com\\@www.linkedin.com/jobs/view/42", None),
        ("https://www.linkedin.com\\jobs/view/42", None),
        ("https://example.com/?u=https://www.linkedin.com/jobs/view/4100000001", None),
        ("https://example.com/redirect?url=https%3A%2F%2Fwww.linkedin.com%2Fjobs%2Fview%2F4100000001", None),
        ("javascript:void(0)//www.linkedin.com/jobs/view/4100000001", None),
        ("ftp://www.linkedin.com/jobs/view/4100000001", None),
        ("//www.linkedin.com/jobs/view/4100000001", None),
        ("/jobs/view/4100000001", None),
        ("https://www.linkedin.com/jobs/view/12345678901234567890", None),
        ("https://www.linkedin.com/jobs/view/٤٥٦", None),
        ("https://www.linkedin.com/jobs/view/senior-engineer-at-example-4100000001", None),
        ("https://www.linkedin.com/jobs/view/", None),
        ("https://www.linkedin.com/jobs/search/?currentJobId=4100000001", None),
        ("http://[::1", None),
        ("https://www.linkedin.com/jobs/view/4100000001/" + "a" * 3000, None),
        ("", None),
        (None, None),
    ],
)
def test_job_id_from_link(alerts, href, expected):
    assert alerts.job_id_from_link(href) == expected


def test_canonical_job_url_has_no_trailing_slash_or_query(alerts):
    assert alerts.canonical_job_url("4100000001") == url(4100000001)


def test_sender_allowed(alerts):
    assert alerts.sender_allowed("LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>")
    assert alerts.sender_allowed("JobAlerts-NoReply@LinkedIn.com")
    assert alerts.sender_allowed('"Jobs" <jobs-listings@linkedin.com>')
    for sender in (
        "",
        None,
        "jobalerts-noreply@linkedin.com.example.com",
        "jobalerts-noreply@example.com",
        "xjobalerts-noreply@linkedin.com",
        "someone@linkedin.com",
        # An allowlisted address in the display name does not pass.
        '"jobalerts-noreply@linkedin.com" <attacker@example.com>',
        "jobalerts-noreply@linkedin.com <attacker@example.com>",
        "not an address",
    ):
        assert not alerts.sender_allowed(sender), sender


def test_build_query_names_only_the_allowlist_and_lookback(alerts):
    senders = alerts.ALERT_SENDERS
    assert len(senders) >= 1 and all(s == s.lower() for s in senders)
    assert alerts.LOOKBACK_DAYS == 14
    assert alerts.build_query() == (
        "from:(" + " OR ".join(senders) + f") newer_than:{alerts.LOOKBACK_DAYS}d"
    )


def test_limits_match_the_contract(alerts):
    assert alerts.MAX_MESSAGES_PER_CHECK == 50
    assert alerts.CAPTURE_METHOD == "gmail_job_alert"


# ---------------------------------------------------------------------------
# gmail_client: list ids, fetch one message
# ---------------------------------------------------------------------------


def b64(value: str | bytes) -> str:
    raw = value.encode("utf-8") if isinstance(value, str) else value
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def part(mime: str, data: str | None = None, **extra) -> dict:
    out = {"mimeType": mime, "body": {"data": data} if data is not None else {}}
    out.update(extra)
    return out


class FakeGmailService:
    """Records calls; ``users().messages()`` is the only surface it offers."""

    def __init__(self, listed=None, by_id=None):
        self.listed = listed or {}
        self.by_id = by_id or {}
        self.calls: list[tuple] = []

    def users(self):
        return self

    def messages(self):
        return _FakeMessages(self)


class _FakeMessages:
    def __init__(self, service):
        self.service = service

    def list(self, **kwargs):
        self.service.calls.append(("list", kwargs))
        return _Exec(self.service.listed)

    def get(self, **kwargs):
        self.service.calls.append(("get", kwargs))
        return _Exec(self.service.by_id[kwargs["id"]])

    def attachments(self):
        raise AssertionError("attachments must not be fetched")

    def send(self, **kwargs):
        raise AssertionError("send must not be called")


class _Exec:
    def __init__(self, payload):
        self.payload = payload

    def execute(self):
        return self.payload


def test_list_message_ids_uses_one_list_call(alert_client, monkeypatch):
    gmail_client = _mod("app.gmail_client")
    service = FakeGmailService(
        listed={"messages": [{"id": "m1", "threadId": "t"}, {"id": "m2"}, {"nope": 1}]}
    )
    monkeypatch.setattr(gmail_client, "_readonly_service", lambda: service)
    assert gmail_client.list_message_ids("from:(a@example.com)", 5) == ["m1", "m2"]
    assert service.calls == [
        ("list", {"userId": "me", "q": "from:(a@example.com)", "maxResults": 5})
    ]


def test_list_message_ids_clamps_max_results(alert_client, monkeypatch):
    gmail_client = _mod("app.gmail_client")
    service = FakeGmailService(listed={})
    monkeypatch.setattr(gmail_client, "_readonly_service", lambda: service)
    assert gmail_client.list_message_ids("q", 10_000) == []
    assert service.calls[0][1]["maxResults"] == gmail_client.MAX_LIST_MESSAGE_IDS
    service.calls.clear()
    assert gmail_client.list_message_ids("q", 0) == []
    assert service.calls == []


def test_get_message_content_requests_full_format_once(alert_client, monkeypatch):
    gmail_client = _mod("app.gmail_client")
    message = {
        "id": "m1",
        "snippet": "SNIPPET-SENTINEL",
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [
                {"name": "Subject", "value": SUBJECT},
                {"name": "From", "value": SENDER},
                {"name": "To", "value": RECIPIENT},
            ],
            "parts": [
                part("text/plain", b64("plain body")),
                part("text/html", b64("<p>html body</p>")),
            ],
        },
    }
    service = FakeGmailService(by_id={"m1": message})
    monkeypatch.setattr(gmail_client, "_readonly_service", lambda: service)
    content = gmail_client.get_message_content("m1")
    assert service.calls == [("get", {"userId": "me", "id": "m1", "format": "full"})]
    assert content.from_header == SENDER
    assert (content.html, content.text) == ("<p>html body</p>", "plain body")
    # Only the From header and the two bodies are kept.
    assert sorted(vars(content)) == ["from_header", "html", "text"]


def test_content_from_message_walks_nested_multipart(alert_client):
    gmail_client = _mod("app.gmail_client")
    message = {
        "id": "m1",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [{"name": "from", "value": SENDER}],
            "parts": [
                {
                    "mimeType": "multipart/related",
                    "parts": [
                        {
                            "mimeType": "multipart/alternative",
                            "parts": [
                                part("text/plain", b64("nested plain")),
                                part("text/html", b64("<b>nested html</b>")),
                            ],
                        },
                        part("image/png", b64(b"\x89PNG"), filename="logo.png"),
                    ],
                },
                part("text/html", b64("<b>attached html</b>"), filename="a.html"),
                part("text/plain", None),
            ],
        },
    }
    content = gmail_client._content_from_message(message)
    assert content.from_header == SENDER
    assert content.html == "<b>nested html</b>"
    assert content.text == "nested plain"


def test_content_from_message_single_part_and_charset(alert_client):
    gmail_client = _mod("app.gmail_client")
    latin = "café à la carte".encode("latin-1")
    message = {
        "id": "m1",
        "payload": {
            "mimeType": "text/plain",
            "headers": [
                {"name": "From", "value": SENDER},
                {"name": "Content-Type", "value": 'text/plain; charset="iso-8859-1"'},
            ],
            "body": {"data": b64(latin)},
        },
    }
    content = gmail_client._content_from_message(message)
    assert content.text == "café à la carte"
    assert content.html is None
    bad_charset = {
        "id": "m2",
        "payload": {
            "mimeType": "text/plain",
            "headers": [{"name": "Content-Type", "value": "text/plain; charset=nonsense-9"}],
            "body": {"data": b64("plain é")},
        },
    }
    assert gmail_client._content_from_message(bad_charset).text == "plain é"


def test_content_from_message_defensive_decoding(alert_client):
    gmail_client = _mod("app.gmail_client")
    message = {
        "id": "m1",
        "payload": {
            "mimeType": "multipart/alternative",
            "parts": [
                part("text/plain", "!!!"),
                part("text/html", 12345),
            ],
        },
    }
    content = gmail_client._content_from_message(message)
    assert content.from_header is None
    assert content.html is None
    # Nothing raised; garbage bytes decode with replacement at worst.
    assert content.text is None or isinstance(content.text, str)
    assert gmail_client._content_from_message({"id": "m"}).html is None
    assert gmail_client._content_from_message({"id": "m", "payload": "x"}).text is None


@pytest.mark.parametrize("charset", ["idna", "undefined", "nonsense-9", "utf-7-bogus"])
def test_content_from_message_unusable_charset_falls_back_to_utf8(alert_client, charset):
    """Codecs that cannot take errors="replace" must not raise either."""
    gmail_client = _mod("app.gmail_client")
    message = {
        "id": "m",
        "payload": {
            "mimeType": "text/plain",
            "headers": [{"name": "Content-Type", "value": f"text/plain; charset={charset}"}],
            "body": {"data": b64("plain é")},
        },
    }
    assert gmail_client._content_from_message(message).text == "plain é"


def test_content_from_message_caps_part_size_depth_and_count(alert_client):
    gmail_client = _mod("app.gmail_client")
    big = "a" * (gmail_client.MAX_MESSAGE_PART_BYTES * 2)
    content = gmail_client._content_from_message(
        {"id": "m", "payload": part("text/plain", b64(big))}
    )
    assert len(content.text) <= gmail_client.MAX_MESSAGE_PART_BYTES

    deep = part("text/html", b64("<p>deep</p>"))
    for _ in range(gmail_client.MAX_MIME_DEPTH + 3):
        deep = {"mimeType": "multipart/mixed", "parts": [deep]}
    assert gmail_client._content_from_message({"id": "m", "payload": deep}).html is None

    wide = {
        "mimeType": "multipart/mixed",
        "parts": [part("image/png", None) for _ in range(gmail_client.MAX_MIME_PARTS + 5)]
        + [part("text/html", b64("<p>late</p>"))],
    }
    assert gmail_client._content_from_message({"id": "m", "payload": wide}).html is None


def test_readonly_service_refuses_missing_token_and_write_scopes(alert_client):
    gmail_client = _mod("app.gmail_client")
    real = alert_client.real_readonly_service
    # No token file exists in the temp path.
    with pytest.raises(gmail_client.GmailNotConnectedError):
        real()
    connect(["https://www.googleapis.com/auth/gmail.modify"])
    with pytest.raises(gmail_client.GmailScopeError):
        real()


def test_search_messages_is_unchanged(alert_client):
    gmail_client = _mod("app.gmail_client")
    assert gmail_client.MAX_TEST_SEARCH_RESULTS == 10
    assert gmail_client.GMAIL_SCOPES == (gmail_client.GMAIL_READONLY_SCOPE,)


# ---------------------------------------------------------------------------
# The check: filing
# ---------------------------------------------------------------------------


def mailbox_with_fixtures(client) -> FakeMailbox:
    box = install(client, FakeMailbox())
    box.add("msg-table", html=read_fixture("table_layout.html"))
    box.add("msg-plain", html=read_fixture("plain_links.html"))
    box.add("msg-text", text=read_fixture("text_only.txt"))
    return box


def test_check_files_unconfirmed_alert_captures(alert_client):
    connect()
    mailbox_with_fixtures(alert_client)
    r = check(alert_client)
    assert r.status_code == 201, r.text
    data = r.json()
    assert len(data["id"]) == 36
    assert data["trigger"] == "alert_check"
    assert data["status"] == "completed"
    assert data["finished_at"] is not None
    res = only_result(data)
    assert res["source_id"] is None and res["board_token"] is None
    assert res["provider"] == "gmail_job_alert"
    assert res["company_name"] == "LinkedIn job alerts"
    assert (res["fetched"], res["created"], res["duplicate"]) == (9, 9, 0)
    assert (res["filtered_out"], res["over_limit"]) == (0, 0)
    assert res["error_kind"] is None and res["error"] is None
    assert res["skipped"] == 0
    assert data["totals"]["created"] == 9 and data["totals"]["sources"] == 1

    rows = captures()
    assert len(rows) == 9
    first = next(c for c in rows if c.external_job_id == "4100000001")
    assert first.source_platform == "linkedin"
    assert first.capture_method == "gmail_job_alert"
    assert first.user_confirmed is False
    assert first.dismissed_at is None
    assert first.title == "Senior Widget Engineer"
    assert first.company == "Example Corp"
    assert first.location == "Example City, EX"
    assert first.description_text == ""
    assert first.application_method is None
    assert first.source_url == first.canonical_url == first.external_url == url(4100000001)
    for column in ("raw_text", "page_title", "page_text", "selected_text"):
        assert getattr(first, column) is None
    assert json.loads(first.diagnostics_json) == {
        "discovery_run_id": data["id"],
        "gmail_message_id": "msg-table",
    }
    assert count("Job") == 0
    assert processed_ids() == {"msg-table", "msg-plain", "msg-text"}


def test_check_query_names_only_the_allowlist(alert_client, alerts):
    connect()
    box = mailbox_with_fixtures(alert_client)
    assert check(alert_client).status_code == 201
    [(query, max_results)] = box.queries
    assert query == alerts.build_query()
    assert max_results == alerts.MAX_LISTED_IDS
    assert "newer_than:14d" in query


def test_non_allowlisted_sender_is_not_parsed(alert_client):
    connect()
    box = install(alert_client, FakeMailbox())
    box.add(
        "msg-other",
        html=simple_html((4100000061, "Spoofed Role", "Example Corp · Remote")),
        sender="Jobs <jobs@example.com>",
    )
    box.add(
        "msg-display-name",
        html=simple_html((4100000062, "Display Name Role", "Example Corp · Remote")),
        sender='"jobalerts-noreply@linkedin.com" <attacker@example.com>',
    )
    box.add(
        "msg-good",
        html=simple_html((4100000063, "Real Role", "Example Corp · Remote")),
    )
    data = check(alert_client).json()
    assert [c.external_job_id for c in captures()] == ["4100000063"]
    assert only_result(data)["fetched"] == 1
    # The rejected messages are not read again; their ids are all that is kept.
    assert processed_ids() == {"msg-other", "msg-display-name", "msg-good"}


def test_check_reads_at_most_50_messages(alert_client):
    connect()
    box = install(alert_client, FakeMailbox())
    for n in range(60):
        box.add(f"msg-{n:02d}", html=simple_html((4100002000 + n, f"Role {n}", "Example Corp · Remote")))
    set_filters(alert_client, max_new_per_run=100)
    data = check(alert_client).json()
    assert len(box.gets) == 50
    assert only_result(data)["created"] == 50
    assert len(processed_ids()) == 50
    # The next check picks up the rest.
    box.gets.clear()
    data = check(alert_client).json()
    assert len(box.gets) == 10
    assert only_result(data)["created"] == 10


def test_second_check_fetches_no_body_and_files_nothing(alert_client):
    connect()
    box = mailbox_with_fixtures(alert_client)
    assert check(alert_client).status_code == 201
    box.gets.clear()
    data = check(alert_client).json()
    assert box.gets == []
    res = only_result(data)
    assert (res["fetched"], res["created"]) == (0, 0)
    assert count("JobCapture") == 9
    assert count("DiscoveryRun") == 2


def test_over_limit_message_is_not_marked_processed_and_is_picked_up_next(alert_client):
    connect()
    box = install(alert_client, FakeMailbox())
    box.add(
        "msg-two",
        html=simple_html(
            (4100000071, "First Role", "Example Corp · Remote"),
            (4100000072, "Second Role", "Example Corp · Remote"),
        ),
    )
    box.add("msg-one", html=simple_html((4100000073, "Third Role", "Example Corp · Remote")))
    set_filters(alert_client, max_new_per_run=1)
    res = only_result(check(alert_client).json())
    assert (res["fetched"], res["created"], res["over_limit"]) == (3, 1, 2)
    # Neither message filed everything: both had a posting cut.
    assert processed_ids() == set()
    assert [c.external_job_id for c in captures()] == ["4100000071"]

    set_filters(alert_client, max_new_per_run=50)
    box.gets.clear()
    res = only_result(check(alert_client).json())
    assert sorted(box.gets) == ["msg-one", "msg-two"]
    assert (res["fetched"], res["duplicate"], res["created"], res["over_limit"]) == (3, 1, 2, 0)
    assert [c.external_job_id for c in captures()] == ["4100000071", "4100000072", "4100000073"]
    assert processed_ids() == {"msg-one", "msg-two"}


def test_message_without_cut_postings_is_marked_processed_despite_cap(alert_client):
    connect()
    box = install(alert_client, FakeMailbox())
    box.add("msg-a", html=simple_html((4100000081, "Role A", "Example Corp · Remote")))
    box.add("msg-b", html=simple_html((4100000082, "Role B", "Example Corp · Remote")))
    set_filters(alert_client, max_new_per_run=1)
    check(alert_client)
    assert processed_ids() == {"msg-a"}


def test_same_job_in_two_messages_files_once(alert_client):
    connect()
    box = install(alert_client, FakeMailbox())
    box.add("msg-1", html=simple_html((4100000091, "Shared Role", "Example Corp · Remote")))
    box.add("msg-2", html=simple_html((4100000091, "Shared Role", "Example Corp · Remote")))
    res = only_result(check(alert_client).json())
    # The shared pipeline owns the dedupe: the first message files it, the
    # repeat in the second is a duplicate.
    assert (res["fetched"], res["created"], res["duplicate"]) == (2, 1, 1)
    assert count("JobCapture") == 1
    assert processed_ids() == {"msg-1", "msg-2"}


def test_message_with_no_postings_is_marked_processed(alert_client):
    connect()
    box = install(alert_client, FakeMailbox())
    box.add("msg-empty", html="<p>Nothing to see</p>", text="Nothing to see")
    res = only_result(check(alert_client).json())
    assert res["fetched"] == 0
    assert processed_ids() == {"msg-empty"}


def test_extension_linkedin_capture_is_duplicate_and_unchanged(alert_client):
    connect()
    models = _mod("app.models")
    with session() as db:
        by_id = models.JobCapture(
            source_platform="linkedin",
            capture_method="browser_extension_current_page",
            external_job_id="4100000101",
            external_url="https://www.linkedin.com/jobs/collections/recommended/",
            canonical_url="https://www.linkedin.com/jobs/collections/recommended/",
            title="Existing By Id",
            description_text="Full description",
            user_confirmed=False,
        )
        by_url = models.JobCapture(
            source_platform="linkedin",
            capture_method="browser_extension_current_page",
            external_job_id=None,
            external_url=url(4100000102),
            canonical_url=url(4100000102),
            title="Existing By Url",
            description_text="Another description",
            user_confirmed=False,
        )
        db.add_all([by_id, by_url])
        db.commit()
        before = {
            r.id: {c.name: getattr(r, c.name) for c in r.__table__.columns}
            for r in (by_id, by_url)
        }
    box = install(alert_client, FakeMailbox())
    box.add(
        "msg-1",
        html=simple_html(
            (4100000101, "Alert Title One", "Example Corp · Remote"),
            (4100000102, "Alert Title Two", "Example Corp · Remote"),
            (4100000103, "Fresh Role", "Example Corp · Remote"),
        ),
    )
    res = only_result(check(alert_client).json())
    assert (res["fetched"], res["duplicate"], res["created"]) == (3, 2, 1)
    with session() as db:
        for row_id, snap in before.items():
            row = db.get(models.JobCapture, row_id)
            assert {c.name: getattr(row, c.name) for c in row.__table__.columns} == snap


def test_filters_match_title_only_and_null_location(alert_client):
    connect()
    box = install(alert_client, FakeMailbox())
    box.add(
        "msg-1",
        html=simple_html(
            (4100000111, "Widget Engineer", "Example Corp · Remote"),
            (4100000112, "Sales Lead", "Example Corp · Example City, EX"),
            (4100000113, "Widget Intern", "Example Corp"),
        ),
    )
    # Include/exclude keywords see the title only: the description is empty.
    set_filters(alert_client, include_keywords=["widget"], exclude_keywords=["intern"])
    res = only_result(check(alert_client).json())
    assert (res["fetched"], res["filtered_out"], res["created"]) == (3, 2, 1)
    assert [c.external_job_id for c in captures()] == ["4100000111"]


def test_location_filter_matches_text_and_remote_ok_never_admits(alert_client):
    connect()
    box = install(alert_client, FakeMailbox())
    box.add(
        "msg-1",
        html=simple_html(
            (4100000121, "Role A", "Example Corp · Remote"),
            (4100000122, "Role B", "Example Corp · Example City, EX"),
            (4100000123, "Role C", "Example Corp"),
            (4100000124, "Role D", "Example Corp · Sample Town, EX"),
        ),
    )
    set_filters(alert_client, locations=["remote", "example city"], remote_ok=True)
    res = only_result(check(alert_client).json())
    # Location text matches an entry; a null location fails; remote_ok is moot.
    assert [c.external_job_id for c in captures()] == ["4100000121", "4100000122"]
    assert (res["created"], res["filtered_out"]) == (2, 2)


def test_untitled_links_are_counted_in_the_result_only(alert_client):
    connect()
    box = install(alert_client, FakeMailbox())
    box.add("msg-1", html=read_fixture("adversarial.html"))
    data = check(alert_client).json()
    res = only_result(data)
    assert (res["fetched"], res["created"]) == (2, 2)
    assert res["skipped"] == 1
    assert [c.external_job_id for c in captures()] == ["4100000031", "4100000033"]


def test_board_and_import_results_keep_exact_keys(alert_client):
    connect()
    install(alert_client, FakeMailbox())
    data = check(alert_client).json()
    assert set(only_result(data)) == RESULT_KEYS | {"skipped"}
    r = alert_client.post(
        "/discovery/import",
        json={
            "source_label": "Example saved search",
            "postings": [
                {
                    "source_platform": "linkedin",
                    "external_job_id": "4100000131",
                    "title": "Imported Role",
                    "external_url": url(4100000131),
                }
            ],
        },
    )
    assert r.status_code == 201, r.text
    assert set(only_result(r.json())) == RESULT_KEYS


# ---------------------------------------------------------------------------
# The check: refusals and failures
# ---------------------------------------------------------------------------


def test_not_configured_returns_409_and_records_no_run(alert_client, monkeypatch):
    monkeypatch.delenv("GOOGLE_CLIENT_ID")
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET")
    box = install(alert_client, FakeMailbox())
    r = check(alert_client)
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert "not configured" in detail["message"]
    assert "GOOGLE_CLIENT_ID" in detail["missing"]
    assert count("DiscoveryRun") == 0
    assert box.queries == [] and box.gets == []


def test_not_connected_returns_409_and_records_no_run(alert_client):
    box = install(alert_client, FakeMailbox())
    r = check(alert_client)
    assert r.status_code == 409, r.text
    assert "not connected" in r.json()["detail"]["message"]
    assert count("DiscoveryRun") == 0
    assert box.queries == [] and box.gets == []


def test_write_scope_token_counts_as_not_connected(alert_client):
    connect(["https://www.googleapis.com/auth/gmail.modify"])
    box = install(alert_client, FakeMailbox())
    r = check(alert_client)
    assert r.status_code == 409, r.text
    assert count("DiscoveryRun") == 0 and box.queries == []


def test_run_in_progress_returns_409_and_reads_nothing(alert_client):
    connect()
    models = _mod("app.models")
    with session() as db:
        db.add(
            models.DiscoveryRun(
                trigger="manual",
                status="running",
                started_at=datetime.now(UTC) - timedelta(minutes=1),
            )
        )
        db.commit()
    box = mailbox_with_fixtures(alert_client)
    r = check(alert_client)
    assert r.status_code == 409, r.text
    assert box.queries == [] and box.gets == []
    assert count("JobCapture") == 0


@pytest.mark.parametrize("failing", ["list", "get"])
def test_gmail_failure_gives_failed_run_and_no_captures(alert_client, failing):
    connect()
    box = mailbox_with_fixtures(alert_client)
    if failing == "list":
        box.fail_list = RuntimeError("fake Gmail failure")
    else:
        box.fail_get_on = "msg-plain"  # after the first message was read fine
    r = check(alert_client)
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["trigger"] == "alert_check"
    assert data["status"] == "failed"
    assert data["finished_at"] is not None
    assert data["source_results"] == []
    assert count("JobCapture") == 0
    assert count("ProcessedAlertMessage") == 0


def test_failed_check_can_be_retried(alert_client):
    connect()
    box = mailbox_with_fixtures(alert_client)
    box.fail_list = RuntimeError("fake Gmail failure")
    assert check(alert_client).json()["status"] == "failed"
    box.fail_list = None
    data = check(alert_client).json()
    assert data["status"] == "completed"
    assert only_result(data)["created"] == 9


def test_parser_failure_leaves_message_unprocessed(alert_client, alerts, monkeypatch):
    connect()
    box = install(alert_client, FakeMailbox())
    box.add("msg-bad", html=simple_html((4100000141, "Bad Role", "Example Corp · Remote")))
    box.add("msg-good", html=simple_html((4100000142, "Good Role", "Example Corp · Remote")))
    real = alerts.parse_job_alert

    def flaky(html, text):
        if html and "4100000141" in html:
            raise ValueError("parser blew up")
        return real(html, text)

    monkeypatch.setattr(alerts, "parse_job_alert", flaky)
    data = check(alert_client).json()
    assert data["status"] == "completed"
    assert [c.external_job_id for c in captures()] == ["4100000142"]
    assert processed_ids() == {"msg-good"}


# ---------------------------------------------------------------------------
# Privacy and network
# ---------------------------------------------------------------------------


def test_no_raw_content_stored_or_logged(alert_client, caplog):
    connect()
    caplog.set_level(logging.DEBUG)
    box = install(alert_client, FakeMailbox())
    box.add("msg-table", html=read_fixture("table_layout.html"), text="BODY-SENTINEL text part")
    box.add("msg-text", text=read_fixture("text_only.txt"))
    box.messages["msg-text"] = (
        "SUBJECT-SENTINEL <jobalerts-noreply@linkedin.com>",
        None,
        read_fixture("text_only.txt"),
    )
    assert check(alert_client).status_code == 201
    models = _mod("app.models")
    from sqlalchemy import String, Text

    sentinels = (
        "SENTINEL",
        RECIPIENT,
        "linkedin.com@",
        "jobalerts-noreply",
        "trackingId",
        "<",
        "href",
        "See all jobs",
        "You are receiving",
    )
    with session() as db:
        for model in (models.JobCapture, models.ProcessedAlertMessage, models.DiscoveryRun):
            text_columns = [
                c.name
                for c in model.__table__.columns
                if isinstance(c.type, (String, Text))
            ]
            for row in db.query(model).all():
                for name in text_columns:
                    value = getattr(row, name)
                    for needle in sentinels:
                        assert value is None or needle not in value, (model, name, needle)
    for record in caplog.records:
        message = record.getMessage()
        for needle in ("SENTINEL", RECIPIENT, "jobalerts-noreply", "Widget"):
            assert needle not in message, message
        assert not (record.exc_info and "SENTINEL" in str(record.exc_info[1]))


def test_processed_table_holds_only_id_and_timestamp(alert_client):
    models = _mod("app.models")
    assert models.ProcessedAlertMessage.__tablename__ == "gmail_alert_messages"
    assert [c.name for c in models.ProcessedAlertMessage.__table__.columns] == [
        "gmail_message_id",
        "processed_at",
    ]


def test_no_real_gmail_or_network(alert_client, isolated_gmail):
    connect()
    gmail_client = _mod("app.gmail_client")
    with pytest.raises(AssertionError):
        gmail_client._readonly_service()
    with pytest.raises(AssertionError):
        gmail_client._credentials_from_token({})
    with pytest.raises(AssertionError):
        socket.create_connection(("example.com", 443))
    isolated_gmail.clear()
    assert "googleapiclient" not in sys.modules


def test_default_mailbox_calls_the_gmail_client_functions(alert_client, alerts, monkeypatch):
    gmail_client = _mod("app.gmail_client")
    calls = []
    monkeypatch.setattr(
        gmail_client, "list_message_ids", lambda q, n: calls.append(("list", q, n)) or ["m1"]
    )
    monkeypatch.setattr(
        gmail_client, "get_message_content", lambda mid: calls.append(("get", mid)) or "content"
    )
    box = alerts.GmailAlertMailbox()
    assert box.list_message_ids("q", 3) == ["m1"]
    assert box.get_message("m1") == "content"
    assert calls == [("list", "q", 3), ("get", "m1")]


def test_check_job_alerts_runs_without_the_router(alert_client, alerts):
    connect()
    box = mailbox_with_fixtures(alert_client)
    with session() as db:
        run = alerts.check_job_alerts(db, fetch=box, now=NOW)
        assert run.trigger == "alert_check" and run.status == "completed"
        assert _aware(run.started_at) == NOW
        assert run.totals["created"] == 9


def _aware(value):
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


# ---------------------------------------------------------------------------
# The check that follows a search (``POST /discovery/run`` with ``alerts``)
# ---------------------------------------------------------------------------


def test_a_search_reads_the_alert_emails_when_asked(alert_client):
    connect()
    mailbox = install(alert_client, FakeMailbox())
    mailbox.add("m1", html=simple_html((4000000001, "Platform Engineer", "Example Corp")))

    plain = alert_client.post("/discovery/run").json()
    assert plain["alerts"] is None and captures() == []

    body = alert_client.post("/discovery/run", json={"alerts": True}).json()
    assert body["status"] == "completed" and body["trigger"] == "manual"
    assert body["alerts"]["error"] is None
    assert body["alerts"]["run"]["totals"]["created"] == 1
    assert len(captures()) == 1


def test_a_search_still_answers_when_gmail_is_not_connected(alert_client):
    install(alert_client, FakeMailbox())
    response = alert_client.post("/discovery/run", json={"alerts": True})
    assert response.status_code == 201
    assert response.json()["alerts"]["run"] is None
    assert response.json()["alerts"]["error"]["status"] == 409


def test_a_search_still_answers_when_the_check_breaks(alert_client, monkeypatch):
    connect()
    install(alert_client, FakeMailbox())
    monkeypatch.setattr(
        _mod("app.gmail_job_alerts"), "check_job_alerts",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("broken")),
    )
    response = alert_client.post("/discovery/run", json={"alerts": True})
    assert response.status_code == 201
    assert response.json()["alerts"]["error"]["status"] == 500
