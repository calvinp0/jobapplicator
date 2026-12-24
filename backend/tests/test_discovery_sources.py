from __future__ import annotations

import json
import socket
import sys
from datetime import datetime

import pytest


@pytest.fixture()
def discovery_client(request):
    """Fresh client whose discovery modules are bound to this test's database.

    ``conftest.client`` reloads a fixed list of modules; the discovery router
    and settings module are not in it, so drop them here to rebind them to the
    new engine.
    """
    for mod_name in ("app.routers.discovery", "app.discovery_settings"):
        sys.modules.pop(mod_name, None)
    return request.getfixturevalue("client")


def _explicit(**overrides):
    body = {
        "provider": "greenhouse",
        "board_token": "example-co",
        "company_name": "Example Corp",
    }
    body.update(overrides)
    return body


# ---- sources: create ----


def test_create_source_explicit_fields(discovery_client):
    r = discovery_client.post("/discovery/sources", json=_explicit())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["provider"] == "greenhouse"
    assert body["board_token"] == "example-co"
    assert body["company_name"] == "Example Corp"
    assert body["enabled"] is True
    assert body["last_polled_at"] is None
    assert body["last_error"] is None
    assert len(body["id"]) == 36


def test_source_datetimes_are_timezone_aware(discovery_client):
    body = discovery_client.post("/discovery/sources", json=_explicit()).json()
    for field in ("created_at", "updated_at"):
        assert datetime.fromisoformat(body[field]).tzinfo is not None


@pytest.mark.parametrize(
    "url,provider",
    [
        ("https://boards.greenhouse.io/example-co", "greenhouse"),
        ("https://jobs.lever.co/example-co", "lever"),
        ("https://jobs.ashbyhq.com/example-co", "ashby"),
    ],
)
def test_create_source_from_board_url(discovery_client, url, provider):
    r = discovery_client.post("/discovery/sources", json={"board_url": url})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["provider"] == provider
    assert body["board_token"] == "example-co"
    assert body["company_name"] == "example-co"
    assert body["enabled"] is True


def test_create_source_from_board_url_with_name_and_disabled(discovery_client):
    r = discovery_client.post(
        "/discovery/sources",
        json={
            "board_url": "https://jobs.lever.co/example-co",
            "company_name": "Example Corp",
            "enabled": False,
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["company_name"] == "Example Corp"
    assert body["enabled"] is False


def test_board_url_trailing_path_and_query_use_first_segment(discovery_client):
    r = discovery_client.post(
        "/discovery/sources",
        json={"board_url": "https://jobs.lever.co/example-co/abc123?x=1"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["board_token"] == "example-co"


def test_create_source_with_enabled_false_explicit(discovery_client):
    r = discovery_client.post("/discovery/sources", json=_explicit(enabled=False))
    assert r.status_code == 201
    assert r.json()["enabled"] is False


def test_duplicate_source_returns_409(discovery_client):
    assert discovery_client.post("/discovery/sources", json=_explicit()).status_code == 201
    again = discovery_client.post("/discovery/sources", json=_explicit())
    assert again.status_code == 409
    via_url = discovery_client.post(
        "/discovery/sources",
        json={"board_url": "https://boards.greenhouse.io/example-co"},
    )
    assert via_url.status_code == 409
    assert len(discovery_client.get("/discovery/sources").json()) == 1


def test_same_token_under_different_provider_is_allowed(discovery_client):
    assert discovery_client.post("/discovery/sources", json=_explicit()).status_code == 201
    r = discovery_client.post("/discovery/sources", json=_explicit(provider="lever"))
    assert r.status_code == 201


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/example-co",
        "https://boards.greenhouse.io/",
        "https://jobs.lever.co",
        "not a url",
        "ftp://jobs.lever.co/example-co",
        "boards.greenhouse.io/example-co",
        "https://jobs.lever.co/%20",
    ],
)
def test_unsupported_board_url_returns_422_naming_providers(discovery_client, url):
    r = discovery_client.post("/discovery/sources", json={"board_url": url})
    assert r.status_code == 422, r.text
    for name in ("greenhouse", "lever", "ashby"):
        assert name in r.text
    assert discovery_client.get("/discovery/sources").json() == []


@pytest.mark.parametrize(
    "body",
    [
        _explicit(provider="workday"),
        {"provider": "greenhouse", "company_name": "Example Corp"},
        _explicit(board_token="   "),
        {"provider": "greenhouse", "board_token": "example-co"},
        _explicit(company_name="  "),
        {},
        {
            "board_url": "https://boards.greenhouse.io/example-co",
            "provider": "lever",
        },
        {
            "board_url": "https://boards.greenhouse.io/example-co",
            "board_token": "other-co",
        },
    ],
)
def test_explicit_create_validation_422(discovery_client, body):
    r = discovery_client.post("/discovery/sources", json=body)
    assert r.status_code == 422, r.text
    assert discovery_client.get("/discovery/sources").json() == []


def test_board_token_is_trimmed(discovery_client):
    r = discovery_client.post("/discovery/sources", json=_explicit(board_token=" example-co "))
    assert r.status_code == 201
    assert r.json()["board_token"] == "example-co"


def test_parse_board_url_is_pure_and_makes_no_network_call(discovery_client, monkeypatch):
    def _no_network(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", _no_network)
    monkeypatch.setattr(socket, "create_connection", _no_network)

    from app.routers.discovery import parse_board_url

    assert parse_board_url("https://jobs.ashbyhq.com/example-co") == ("ashby", "example-co")
    with pytest.raises(ValueError, match="greenhouse"):
        parse_board_url("https://example.com/example-co")
    r = discovery_client.post(
        "/discovery/sources", json={"board_url": "https://boards.greenhouse.io/example-co"}
    )
    assert r.status_code == 201


# ---- sources: list / patch / delete ----


def test_list_sources_returns_created_in_order(discovery_client):
    assert discovery_client.get("/discovery/sources").json() == []
    for token in ("alpha-co", "beta-co", "gamma-co"):
        discovery_client.post(
            "/discovery/sources", json=_explicit(board_token=token, company_name=token)
        )
    tokens = [s["board_token"] for s in discovery_client.get("/discovery/sources").json()]
    assert tokens == ["alpha-co", "beta-co", "gamma-co"]


def test_patch_toggles_enabled_and_renames(discovery_client):
    created = discovery_client.post("/discovery/sources", json=_explicit()).json()
    sid = created["id"]

    r = discovery_client.patch(f"/discovery/sources/{sid}", json={"enabled": False})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["enabled"] is False
    assert body["company_name"] == "Example Corp"

    r = discovery_client.patch(f"/discovery/sources/{sid}", json={"company_name": "Example Co"})
    assert r.status_code == 200
    assert r.json()["company_name"] == "Example Co"
    assert r.json()["enabled"] is False

    listed = discovery_client.get("/discovery/sources").json()
    assert listed[0]["company_name"] == "Example Co"


def test_patch_updates_updated_at(discovery_client):
    created = discovery_client.post("/discovery/sources", json=_explicit()).json()
    patched = discovery_client.patch(
        f"/discovery/sources/{created['id']}", json={"enabled": False}
    ).json()
    assert patched["updated_at"] != created["updated_at"]
    assert patched["created_at"] == created["created_at"]


@pytest.mark.parametrize("body", [{"board_token": "other-co"}, {"provider": "lever"}])
def test_patch_rejects_provider_or_token_change(discovery_client, body):
    created = discovery_client.post("/discovery/sources", json=_explicit()).json()
    r = discovery_client.patch(f"/discovery/sources/{created['id']}", json=body)
    assert r.status_code == 422
    assert discovery_client.get("/discovery/sources").json()[0] == created


def test_patch_blank_company_name_422(discovery_client):
    created = discovery_client.post("/discovery/sources", json=_explicit()).json()
    r = discovery_client.patch(f"/discovery/sources/{created['id']}", json={"company_name": "  "})
    assert r.status_code == 422
    assert discovery_client.get("/discovery/sources").json()[0]["company_name"] == "Example Corp"


def test_delete_source_204_then_absent(discovery_client):
    created = discovery_client.post("/discovery/sources", json=_explicit()).json()
    r = discovery_client.delete(f"/discovery/sources/{created['id']}")
    assert r.status_code == 204
    assert r.content == b""
    assert discovery_client.get("/discovery/sources").json() == []
    # The same board can be added again after deletion.
    assert discovery_client.post("/discovery/sources", json=_explicit()).status_code == 201


def test_unknown_source_id_404(discovery_client):
    assert discovery_client.patch("/discovery/sources/nope", json={"enabled": False}).status_code == 404
    assert discovery_client.delete("/discovery/sources/nope").status_code == 404


# ---- filters ----

DEFAULT_FILTERS = {
    "include_keywords": [],
    "exclude_keywords": [],
    "locations": [],
    "remote_ok": True,
    "max_new_per_run": 1000,
}


def test_filters_defaults_on_fresh_db(discovery_client):
    r = discovery_client.get("/discovery/filters")
    assert r.status_code == 200
    assert r.json() == DEFAULT_FILTERS


def test_filters_put_round_trip_trims_and_drops_blanks(discovery_client):
    payload = {
        "include_keywords": ["  python ", "", "ml"],
        "exclude_keywords": ["intern", "   "],
        "locations": [" Example City "],
        "remote_ok": False,
        "max_new_per_run": 10,
    }
    r = discovery_client.put("/discovery/filters", json=payload)
    assert r.status_code == 200, r.text
    expected = {
        "include_keywords": ["python", "ml"],
        "exclude_keywords": ["intern"],
        "locations": ["Example City"],
        "remote_ok": False,
        "max_new_per_run": 10,
    }
    assert r.json() == expected
    assert discovery_client.get("/discovery/filters").json() == expected

    from app.db import SessionLocal
    from app.models import AppSetting

    with SessionLocal() as session:
        row = session.get(AppSetting, "discovery_filters")
        assert row is not None
        assert json.loads(row.value) == expected


@pytest.mark.parametrize("bad", [0, -3, True, "5", 2.0])
def test_filters_max_new_per_run_invalid_422_and_unchanged(discovery_client, bad):
    discovery_client.put("/discovery/filters", json={**DEFAULT_FILTERS, "max_new_per_run": 7})
    r = discovery_client.put("/discovery/filters", json={**DEFAULT_FILTERS, "max_new_per_run": bad})
    assert r.status_code == 422
    assert discovery_client.get("/discovery/filters").json()["max_new_per_run"] == 7


def test_filters_put_replaces_whole(discovery_client):
    discovery_client.put(
        "/discovery/filters",
        json={**DEFAULT_FILTERS, "include_keywords": ["python"], "max_new_per_run": 5},
    )
    r = discovery_client.put("/discovery/filters", json={"remote_ok": False})
    assert r.status_code == 200
    assert r.json() == {**DEFAULT_FILTERS, "remote_ok": False}


def test_filters_corrupt_stored_value_falls_back_to_defaults(discovery_client):
    from app.db import SessionLocal
    from app.models import AppSetting

    with SessionLocal() as session:
        session.add(AppSetting(key="discovery_filters", value="not json"))
        session.commit()
    assert discovery_client.get("/discovery/filters").json() == DEFAULT_FILTERS


@pytest.mark.parametrize(
    "url",
    [
        "https://acme.wd5.myworkdayjobs.com/External",
        "https://ACME.wd5.myworkdayjobs.com/en-US/External",
        "https://acme.wd5.myworkdayjobs.com/en-US/External/job/City/Engineer_JR0001?source=x",
        "https://acme.wd5.myworkdayjobs.com/External?locationHierarchy1=abc",
    ],
)
def test_create_workday_source_from_any_page_of_the_site(discovery_client, url):
    r = discovery_client.post("/discovery/sources", json={"board_url": url})
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["provider"], body["board_token"], body["company_name"]) == (
        "workday",
        "acme.wd5.myworkdayjobs.com/External",
        "Acme",
    )


def test_workday_source_by_fields_is_checked_and_a_bad_site_is_refused(discovery_client):
    ok = discovery_client.post(
        "/discovery/sources",
        json={"provider": "workday", "board_token": "Acme.wd5.myworkdayjobs.com/External", "company_name": "Acme"},
    )
    assert ok.status_code == 201 and ok.json()["board_token"] == "acme.wd5.myworkdayjobs.com/External"
    again = discovery_client.post(
        "/discovery/sources", json={"board_url": "https://acme.wd5.myworkdayjobs.com/External"}
    )
    assert again.status_code == 409
    for payload in (
        {"board_url": "https://acme.wd5.myworkdayjobs.com/"},
        {"board_url": "http://acme.wd5.myworkdayjobs.com/External"},
        {"provider": "workday", "board_token": "evil.com/External", "company_name": "Evil"},
    ):
        assert discovery_client.post("/discovery/sources", json=payload).status_code == 422, payload


def test_create_an_amazon_board_from_its_search_address(discovery_client):
    r = discovery_client.post(
        "/discovery/sources",
        json={"board_url": "https://www.amazon.jobs/en/search?country=isr"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["provider"], body["board_token"], body["company_name"]) == ("amazon", "ISR", "Amazon")


def test_create_an_amazon_board_by_hand_checks_the_countries(discovery_client):
    bad = discovery_client.post(
        "/discovery/sources",
        json={"provider": "amazon", "board_token": "Israel", "company_name": "Amazon"},
    )
    assert bad.status_code == 422
    good = discovery_client.post(
        "/discovery/sources",
        json={"provider": "amazon", "board_token": "isr, aus", "company_name": "Amazon"},
    )
    assert good.status_code == 201, good.text
    assert good.json()["board_token"] == "ISR,AUS"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.nbn.org.il/jobboard/",
        "https://nbn.org.il/jobboard/job-category/hi-tech/",
        "https://www.nbn.org.il/",
    ],
)
def test_create_the_nbn_job_board_from_any_of_its_addresses(discovery_client, url):
    r = discovery_client.post("/discovery/sources", json={"board_url": url})
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["provider"], body["board_token"], body["company_name"]) == (
        "wpjobmanager",
        "www.nbn.org.il/jobboard",
        "Nefesh B'Nefesh (job board)",
    )


def test_a_wp_job_manager_board_by_hand_must_be_on_the_list(discovery_client):
    bad = discovery_client.post(
        "/discovery/sources",
        json={"provider": "wpjobmanager", "board_token": "evil.example.com/jobboard", "company_name": "X"},
    )
    assert bad.status_code == 422
    assert "not a WP Job Manager board" in bad.text


def test_the_unsupported_address_message_names_every_kind_of_board(discovery_client):
    r = discovery_client.post("/discovery/sources", json={"board_url": "https://jobs.example.com/careers"})
    assert r.status_code == 422
    assert "amazon.jobs" in r.text and "nbn.org.il" in r.text and "careers.deloitte.co.il" in r.text


@pytest.mark.parametrize(
    "url",
    ["https://careers.deloitte.co.il/", "https://careers.deloitte.co.il/positions/", "https://careers.deloitte.co.il/position/10-f6c-en/"],
)
def test_create_deloitte_israel_from_any_of_its_careers_addresses(discovery_client, url):
    r = discovery_client.post("/discovery/sources", json={"board_url": url})
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["provider"], body["board_token"], body["company_name"]) == (
        "deloitte",
        "careers.deloitte.co.il",
        "Deloitte Israel",
    )


def test_the_careers_site_reader_by_hand_takes_only_deloitte(discovery_client):
    bad = discovery_client.post(
        "/discovery/sources",
        json={"provider": "deloitte", "board_token": "careers.example.com", "company_name": "X"},
    )
    assert bad.status_code == 422
