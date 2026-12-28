"""Whether a posting is still open, and marking a job as applied to."""

from __future__ import annotations

import io
import json
import urllib.error

import pytest

from app import posting_check

WORKDAY = "https://acme.wd5.myworkdayjobs.com/en-US/Site/job/City/Engineer_JR7001"


class _Opener:
    """Answers one request the way a site would."""

    def __init__(self, answer):
        self.answer = answer
        self.asked: list[str] = []

    def open(self, request, timeout=None):
        self.asked.append(request.full_url)
        if isinstance(self.answer, int):
            raise urllib.error.HTTPError(request.full_url, self.answer, "x", {}, io.BytesIO(b""))
        if isinstance(self.answer, Exception):
            raise self.answer
        body = self.answer if isinstance(self.answer, bytes) else json.dumps(self.answer).encode()
        return _Response(body)


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_each_site_is_asked_for_the_one_posting():
    assert posting_check.api_url(WORKDAY, "JR7001", "workday") == (
        "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Site/job/City/Engineer_JR7001"
    )
    assert posting_check.api_url(WORKDAY + "/apply/useMyLastApplication", None, "workday").endswith(
        "/job/City/Engineer_JR7001"
    )
    assert posting_check.api_url("https://example.com/careers/1?gh_jid=1", "acme:8945798002", "greenhouse") == (
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs/8945798002"
    )
    assert posting_check.api_url(None, "acme:6ed76ce8-4156-4b60-b120-403538bd66cd", "lever") == (
        "https://api.lever.co/v0/postings/acme/6ed76ce8-4156-4b60-b120-403538bd66cd"
    )
    assert posting_check.api_url("https://www.linkedin.com/jobs/view/1", "1", "linkedin") is None
    assert posting_check.api_url("https://acme.wd5.myworkdayjobs.com/Site", None, "workday") is None


GREENHOUSE = ("https://example.com/careers/1?gh_jid=1", "acme:8945798002", "greenhouse")


@pytest.mark.parametrize(
    "answer, state",
    [
        ({"id": 8945798002, "title": "Engineer"}, "open"),
        (404, "closed"),
        (410, "closed"),
        # Only the site saying "gone" closes a job. Trouble reaching it does not.
        (500, "unknown"),
        (429, "unknown"),
        (302, "unknown"),
        (TimeoutError("slow"), "unknown"),
        (b"<html>maintenance</html>", "unknown"),
    ],
)
def test_only_the_site_saying_gone_closes_a_posting(answer, state):
    opener = _Opener(answer)
    assert posting_check.check(*GREENHOUSE, opener=opener)[0] == state
    assert len(opener.asked) == 1


def test_a_site_that_cannot_be_checked_is_unknown_and_not_asked():
    opener = _Opener(404)
    state, note = posting_check.check("https://www.linkedin.com/jobs/view/1", "1", "linkedin", opener=opener)
    assert state == "unknown" and "cannot be checked" in note
    assert opener.asked == []


def test_workday_is_never_asked_from_here():
    """It answers a program with a security check; the browser asks instead."""
    opener = _Opener({"jobPostingInfo": {"title": "Engineer"}})
    state, note = posting_check.check(WORKDAY, "JR7001", "workday", opener=opener)
    assert state == "unknown" and "from your browser" in note
    assert opener.asked == []


@pytest.mark.parametrize(
    "status, has_posting, can_apply, state",
    [
        (200, True, True, "open"),
        (200, True, None, "open"),
        (200, True, False, "closed"),
        (404, False, None, "closed"),
        (410, False, None, "closed"),
        (429, False, None, "unknown"),
        (200, False, None, "unknown"),
        (500, False, None, "unknown"),
    ],
)
def test_what_the_browser_was_answered(status, has_posting, can_apply, state):
    assert posting_check.from_browser(status, has_posting, can_apply)[0] == state


def _make_job(client, **fields):
    payload = {
        "company": "Acme",
        "title": "Engineer",
        "description_text": "Build things.",
        "source_platform": "workday",
        "external_url": WORKDAY,
        "external_job_id": "JR7001",
        **fields,
    }
    response = client.post("/jobs", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


BOARD = {
    "source_platform": "greenhouse",
    "external_url": "https://job-boards.greenhouse.io/acme/jobs/8945798002",
    "external_job_id": "acme:8945798002",
}


def test_checking_stores_the_answer_and_a_closed_job_cannot_be_launched(client, monkeypatch):
    job = _make_job(client, **BOARD)
    assert job["posting_state"] is None and job["applied_at"] is None

    monkeypatch.setattr(posting_check, "check", lambda *a, **k: ("open", ""))
    checked = client.post(f"/jobs/{job['id']}/check-posting").json()
    assert checked["posting_state"] == "open" and checked["posting_checked_at"]
    assert client.post("/application-form/launch", json={"job_id": job["id"]}).status_code == 200

    monkeypatch.setattr(posting_check, "check", lambda *a, **k: ("closed", "The site no longer has this posting."))
    closed = client.post(f"/jobs/{job['id']}/check-posting").json()
    assert (closed["posting_state"], closed["posting_note"]) == ("closed", "The site no longer has this posting.")
    refused = client.post("/application-form/launch", json={"job_id": job["id"]})
    assert refused.status_code == 409 and "gone" in refused.json()["detail"]
    assert client.post("/jobs/missing/check-posting").status_code == 404


def test_a_workday_posting_is_checked_by_the_browser(client, monkeypatch):
    job = _make_job(client)
    board = _make_job(client, **BOARD)
    applied = _make_job(client, external_job_id="JR7003", external_url=WORKDAY.replace("7001", "7003"))
    client.post(f"/jobs/{applied['id']}/mark-applied")

    # The browser is given the Workday postings not applied to, and where to ask.
    listed = client.get("/jobs/browser-check/postings").json()
    assert [(row["job_id"], row["url"]) for row in listed] == [
        (job["id"], "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Site/job/City/Engineer_JR7001")
    ]

    gone = client.post(f"/jobs/{job['id']}/posting-answer", json={"status": 404}).json()
    assert gone["posting_state"] == "closed" and gone["posting_checked_at"]

    # Checks made from here leave what the browser found alone.
    asked = []
    monkeypatch.setattr(posting_check, "check", lambda url, *a, **k: asked.append(url) or ("open", ""))
    assert client.post(f"/jobs/{job['id']}/check-posting").json()["posting_state"] == "closed"
    rows = {row["id"]: row for row in client.post("/jobs/check-postings").json()}
    assert asked == [board["external_url"]]
    assert rows[job["id"]]["posting_state"] == "closed"

    back = client.post(
        f"/jobs/{job['id']}/posting-answer", json={"status": 200, "has_posting": True, "can_apply": True}
    ).json()
    assert back["posting_state"] == "open"
    assert client.post("/jobs/missing/posting-answer", json={"status": 404}).status_code == 404


def test_the_browser_is_only_asked_when_the_answer_is_needed(client):
    from datetime import datetime, timedelta, timezone
    import sys

    job = _make_job(client)
    asked = lambda: len(client.get("/jobs/browser-check/postings").json())
    answer = lambda **body: client.post(f"/jobs/{job['id']}/posting-answer", json=body)
    assert asked() == 1
    answer(status=200, has_posting=True, can_apply=True)
    assert asked() == 0  # a recent answer
    answer(status=500)
    assert asked() == 1  # no real answer
    models = sys.modules["app.models"]
    now = datetime.now(timezone.utc)
    with sys.modules["app.db"].SessionLocal() as db:
        db.get(models.Job, job["id"]).posting_checked_at = now - timedelta(days=5)
        for company, number in (("Other Co", 1), (job["company"], 2)):
            db.add(
                models.CompanyRole(
                    company=company, company_key=company.lower(), external_job_id=job["external_job_id"],
                    provider="eightfold", title="Engineer", url="https://jobs.example.com",
                    first_seen_at=now, last_seen_at=now - timedelta(days=number),
                )
            )
            db.commit()
    row = client.post("/jobs/check-postings").json()[0]
    # Seen on the company's own list two days ago, so there is no need to ask.
    assert row["posting_state"] == "open" and asked() == 0
    assert abs(datetime.fromisoformat(row["posting_checked_at"]).replace(tzinfo=timezone.utc) - (now - timedelta(days=2))) < timedelta(minutes=1)
    answer(status=404)
    assert asked() == 0  # gone stays gone


def test_marking_applied_makes_a_submitted_application_and_can_be_undone(client, monkeypatch):
    job = _make_job(client, **BOARD)
    other = _make_job(
        client, **{**BOARD, "external_job_id": "acme:2", "external_url": BOARD["external_url"][:-1] + "3"}
    )

    applied = client.post(f"/jobs/{job['id']}/mark-applied").json()
    assert applied["applied_at"]
    # Twice is once.
    assert client.post(f"/jobs/{job['id']}/mark-applied").json()["applied_at"] == applied["applied_at"]
    applications = client.get("/applications").json()
    assert [(a["job_id"], a["status"]) for a in applications] == [(job["id"], "submitted")]

    refused = client.post("/application-form/launch", json={"job_id": job["id"]})
    assert refused.status_code == 409 and "applied" in refused.json()["detail"]

    # A check of every job leaves the one applied to alone.
    asked = []
    monkeypatch.setattr(posting_check, "check", lambda url, *a, **k: asked.append(url) or ("closed", "gone"))
    rows = {row["id"]: row for row in client.post("/jobs/check-postings").json()}
    assert asked == [other["external_url"]]
    assert rows[other["id"]]["posting_state"] == "closed"
    assert rows[job["id"]]["posting_state"] is None

    undone = client.post(f"/jobs/{job['id']}/unmark-applied").json()
    assert undone["applied_at"] is None
    assert client.get("/applications").json()[0]["status"] == "draft"


def test_an_application_that_moved_on_is_not_unmarked(client):
    job = _make_job(client)
    client.post(f"/jobs/{job['id']}/mark-applied")
    application = client.get("/applications").json()[0]
    assert client.post(f"/applications/{application['id']}/mark-interview").status_code == 200
    assert client.post(f"/jobs/{job['id']}/unmark-applied").status_code == 409
    assert client.get(f"/jobs/{job['id']}").json()["applied_at"]


def test_a_posting_marked_gone_stays_gone_when_its_site_gives_no_answer(client, monkeypatch):
    linkedin = _make_job(
        client, external_url="https://www.linkedin.com/jobs/view/engineer-1", external_job_id="1", source_platform="linkedin"
    )
    board = _make_job(client, **BOARD)
    for job in (linkedin, board):
        client.post(f"/jobs/{job['id']}/posting-answer", json={"status": 404})
    real = posting_check.check
    answers = {board["external_url"]: ("unknown", "down")}
    monkeypatch.setattr(posting_check, "check", lambda url, *a, **k: answers.get(url) or real(url, *a, **k))

    rows = {row["id"]: row for row in client.post("/jobs/check-postings").json()}
    assert [rows[j["id"]]["posting_state"] for j in (linkedin, board)] == ["closed", "closed"]
    assert client.post(f"/jobs/{linkedin['id']}/check-posting").json()["posting_state"] == "closed"

    # The site itself saying it is open, or the applicant, does reopen it.
    answers[board["external_url"]] = ("open", "")
    assert client.post(f"/jobs/{board['id']}/check-posting").json()["posting_state"] == "open"
    reopened = client.post(f"/jobs/{linkedin['id']}/posting-answer", json={"status": 200, "has_posting": True})
    assert reopened.json()["posting_state"] == "open"
