"""Mobileye (Lever's European server), Microsoft (by browser), Google (JSearch)."""

from __future__ import annotations

import json
import sys

import pytest

from app import job_boards, jsearch, posting_check
from app.application_form import form_platform, job_id_from_url

MICROSOFT = "apply.careers.microsoft.com/microsoft.com"
POSTING = "7aa00e13-3ae1-4dd7-a853-cb5b2a535c6a"


@pytest.fixture()
def client(request):
    for name in ("app.discovery", "app.routers.discovery", "app.discovery_settings", "app.company_roles", "app.routers.company_roles"):
        sys.modules.pop(name, None)
    return request.getfixturevalue("client")


class _Opener:
    def __init__(self, payload):
        self.payload, self.urls = payload, []

    def open(self, request, timeout=None):
        self.urls.append(request.full_url)
        body = json.dumps(self.payload).encode()

        class Response:
            status = 200
            _left = body

            def read(self, n=-1):
                out, self._left = (self._left, b"") if n < 0 else (self._left[:n], self._left[n:])
                return out

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        return Response()


def _add(client, url):
    response = client.post("/discovery/sources", json={"board_url": url})
    assert response.status_code == 201, response.text
    return response.json()


def _ms_job(n, **over):
    return {"id": n, "displayJobId": f"2000{n}", "name": f"Python Engineer {n}", "locations": ["Israel, Haifa"],
            "postedTs": 1_795_000_000, "description": "<p>Write python.</p>", **over}


def test_lever_europe_is_read_from_its_own_server():
    opener = _Opener([{"id": POSTING, "text": "Engineer", "hostedUrl": f"https://jobs.eu.lever.co/mobileye/{POSTING}",
                       "categories": {"location": "Jerusalem, Israel"}, "description": "<p>Work</p>"}])
    result = job_boards.fetch_postings("lever", "mobileye@eu", opener=opener)
    assert opener.urls == ["https://api.eu.lever.co/v0/postings/mobileye?mode=json"]
    posting = result.postings[0]
    assert posting.external_job_id == f"mobileye:{POSTING}" and posting.location == "Jerusalem, Israel"
    # The same id a page capture and the application form give it.
    assert job_id_from_url(posting.url + "/apply") == posting.external_job_id
    assert form_platform(posting.url) == "lever"
    assert posting_check.api_url(posting.url, posting.external_job_id, "lever").startswith("https://api.eu.lever.co/")
    assert posting_check.api_url("https://jobs.lever.co/a/b", "a:b", "lever").startswith("https://api.lever.co/")


@pytest.mark.parametrize("url", ["https://careers.mobileye.com/jobs", f"https://jobs.eu.lever.co/mobileye/{POSTING}"])
def test_mobileye_is_added_from_its_careers_address(client, url):
    source = _add(client, url)
    assert (source["provider"], source["board_token"], source["company_name"], source["browser"]) == (
        "lever", "mobileye@eu", "Mobileye", False)


@pytest.mark.parametrize("url", ["https://www.google.com/about/careers/applications/jobs/results/?location=Israel", "https://careers.google.com/"])
def test_google_becomes_a_company_search(client, url):
    source = _add(client, url)
    assert (source["provider"], source["board_token"], source["company_name"]) == ("jsearch", "il:@Google", "Google")
    assert client.post("/discovery/sources", json={"board_url": "https://www.google.com/search?q=jobs"}).status_code == 422


def test_a_company_search_keeps_only_that_employer():
    names = ["Google", "Google Israel", "Googleplex Partners", "Acme", None]
    opener = _Opener({"data": {"jobs": [
        {"job_id": str(i), "job_title": "Engineer", "employer_name": n, "job_apply_link": f"https://x.example/{i}"}
        for i, n in enumerate(names)]}})
    result = jsearch.fetch("il:@Google", key="k" * 10, opener=opener)
    assert [p.company_name for p in result.postings] == ["Google", "Google Israel"]
    assert "query=jobs+at+Google&" in opener.urls[0]
    with pytest.raises(ValueError):
        jsearch.normalize_token("il:@ ")


def test_microsoft_is_left_to_the_browser(client):
    source = _add(client, "https://apply.careers.microsoft.com/careers")
    nvidia = _add(client, "https://jobs.nvidia.com/careers")
    assert source["browser"] is True and nvidia["browser"] is False
    result = client.post("/discovery/run", json={"source_ids": [source["id"]]}).json()["source_results"][0]
    assert result["error_kind"] == "needs_browser"
    plan = client.get("/discovery/browser-scan/plan").json()
    assert plan["sources"] == [{"id": source["id"], "company_name": "Microsoft", "kind": "eightfold", "domain": "microsoft.com",
                                "site_url": "https://apply.careers.microsoft.com/careers",
                                "api_url": "https://apply.careers.microsoft.com/api/pcsx"}]
    filed = client.post("/discovery/browser-scan/results", json={
        "source_id": source["id"], "jobs": [_ms_job(1), _ms_job(1), _ms_job("../x"), {"id": 3}]})
    assert filed.status_code == 200, filed.text
    assert (filed.json()["result"]["fetched"], filed.json()["result"]["created"]) == (1, 1)
    assert client.get("/discovery/browser-scan/plan").json()["known_ids"] == ["20001"]
    assert client.post("/discovery/browser-scan/results", json={"source_id": nvidia["id"]}).status_code == 404


def test_a_microsoft_referral_scan_goes_through_the_browser(client):
    source = _add(client, "https://apply.careers.microsoft.com/careers")
    company = client.get("/company-roles/companies").json()[0]
    assert company["sources"][0]["browser"] is True
    scan = client.post("/company-roles/scan", json={"company": "Microsoft"}).json()
    assert scan == {"results": [], "browser_source_ids": [source["id"]]}
    plan = client.get("/company-roles/browser-plan", params={"company": "Microsoft"}).json()
    assert plan["sources"][0]["kind"] == "eightfold"
    listed = [{k: v for k, v in _ms_job(n).items() if k != "description"} for n in (1, 2)]
    done = client.post("/company-roles/browser-results", json={"source_id": source["id"], "jobs": [_ms_job(1)], "listed": listed, "labels": []})
    assert done.status_code == 200 and done.json()["result"]["described"] == 1
    assert len(client.get("/company-roles", params={"company": "Microsoft"}).json()) == 2
