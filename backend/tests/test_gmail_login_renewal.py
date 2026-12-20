"""An expired Gmail login is renewed before a call, and a refused one is
reported as ``GmailLoginExpiredError`` with no text from Google in it."""

from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timedelta

import pytest

from app import gmail_client

if importlib.util.find_spec("google.oauth2") is None:  # pragma: no cover
    pytest.skip("the Gmail extras are not installed", allow_module_level=True)


@pytest.fixture(autouse=True)
def google_unloaded_after():
    """Other tests check that importing the app never loads Google's
    libraries, so drop whatever these tests loaded."""
    before = set(sys.modules)
    yield
    for name in set(sys.modules) - before:
        if name.split(".")[0] in ("google", "googleapiclient", "google_auth_oauthlib"):
            sys.modules.pop(name, None)


def _credentials_class():
    from google.oauth2.credentials import Credentials

    return Credentials


def _blob(expiry: datetime | None) -> dict:
    return {
        "token": "access-token",
        "refresh_token": "refresh-token",
        "token_uri": "https://oauth2.googleapis.com/token",
        "client_id": "client.apps.googleusercontent.com",
        "client_secret": "secret",
        "scopes": [gmail_client.GMAIL_READONLY_SCOPE],
        "expiry": expiry.isoformat() if expiry else None,
    }


def test_a_current_token_is_used_without_renewing(monkeypatch):
    calls = []
    monkeypatch.setattr(_credentials_class(), "refresh", lambda self, request: calls.append(1))
    creds = gmail_client._credentials_from_token(_blob(datetime.utcnow() + timedelta(hours=1)))
    assert creds.token == "access-token"
    assert calls == []


def test_an_expired_token_is_renewed_first(monkeypatch):
    calls = []
    monkeypatch.setattr(_credentials_class(), "refresh", lambda self, request: calls.append(1))
    gmail_client._credentials_from_token(_blob(datetime.utcnow() - timedelta(days=200)))
    assert calls == [1]


def test_a_refused_login_is_reported_as_expired_without_google_text(monkeypatch):
    from google.auth.exceptions import RefreshError

    def refuse(self, request):
        raise RefreshError(
            "invalid_grant: Token has been expired or revoked.",
            {"error": "invalid_grant", "error_description": "Token has been expired or revoked."},
        )

    monkeypatch.setattr(_credentials_class(), "refresh", refuse)
    with pytest.raises(gmail_client.GmailLoginExpiredError) as caught:
        gmail_client._credentials_from_token(_blob(datetime.utcnow() - timedelta(days=200)))
    assert isinstance(caught.value, gmail_client.GmailNotConnectedError)
    assert str(caught.value) == gmail_client.LOGIN_EXPIRED_MESSAGE
    assert caught.value.__cause__ is None


@pytest.mark.parametrize("value", [None, "", "not a date"])
def test_an_unreadable_expiry_is_left_unset(value):
    assert gmail_client._stored_expiry(value) is None


def test_a_zoned_expiry_becomes_naive_utc():
    assert gmail_client._stored_expiry("2026-05-26T10:59:41+02:00") == datetime(2026, 5, 26, 8, 59, 41)
