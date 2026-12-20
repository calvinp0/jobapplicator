"""Finding applications the user made but never recorded, from hiring mail.

Matching is tested on plain dicts; the endpoints run with a patched
``app.gmail_client``, so nothing reaches Google.
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone

import pytest

from tests.test_gmail_sync_applications import (  # noqa: F401  (fixtures)
    _connect,
    _make_job,
    gmail_env,
    sync_app,
)

UTC = timezone.utc


def _pa():
    from app import past_applications

    return past_applications


def _jobs():
    pa = _pa()
    return [
        pa.OpenJob(id="j-hpc", company="NVIDIA", title="Senior HPC AI Engineer"),
        pa.OpenJob(id="j-qa", company="NVIDIA", title="QA Automation Engineer"),
        pa.OpenJob(id="j-sw", company="Similarweb", title="AI Engineer"),
    ]


def _mail(mid, subject, snippet, sender, date):
    return {"id": mid, "thread_id": f"t-{mid}", "subject": subject, "snippet": snippet, "from": sender, "date": date}


CONFIRM_HPC = _mail(
    "m1",
    "Thank you for applying to NVIDIA",
    "Thank you for applying for the Senior HPC AI Engineer position. We have received your application.",
    "NVIDIA <nvidia@myworkday.com>",
    "Mon, 3 Nov 2026 09:00:00 +0000",
)
REJECT_HPC = _mail(
    "m2",
    "Your application to NVIDIA",
    "Thank you for your interest in the Senior HPC AI Engineer role. Unfortunately, we have decided to move forward with other candidates.",
    "NVIDIA <nvidia@myworkday.com>",
    "Thu, 20 Nov 2026 09:00:00 +0000",
)
UNNAMED = _mail(
    "m3",
    "Thank you for applying to NVIDIA",
    "We have received your application and will review it.",
    "NVIDIA <nvidia@myworkday.com>",
    "Fri, 5 Dec 2026 09:00:00 +0000",
)
NEWSLETTER = _mail(
    "m4",
    "This week in AI: NVIDIA and more",
    "Unsubscribe from this newsletter at any time.",
    "News <news@example.com>",
    "Fri, 5 Dec 2026 10:00:00 +0000",
)


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------


def test_one_query_names_the_companies_and_hiring_senders():
    (query,) = _pa().build_queries(_jobs(), 365)
    assert '"NVIDIA"' in query and '"Similarweb"' in query
    assert "newer_than:365d" in query
    assert "from:myworkday.com" in query
    assert "from:nvidia" in query and "from:similarweb" in query


def test_many_companies_are_split_across_queries():
    pa = _pa()
    jobs = [pa.OpenJob(id=f"j{i}", company=f"Company{i:03d}", title="Engineer") for i in range(60)]
    assert len(pa.build_queries(jobs, 30)) == 3


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


def test_mail_naming_a_job_becomes_one_proposal_dated_by_its_confirmation():
    (proposal, *_rest) = _pa().match_messages([REJECT_HPC, CONFIRM_HPC], _jobs())
    assert proposal.job_id == "j-hpc"
    assert [e.message_id for e in proposal.emails] == ["m1", "m2"]
    assert [e.classification for e in proposal.emails] == ["submission_confirmation", "rejection"]
    assert proposal.applied_on == datetime(2026, 11, 3, 9, 0, tzinfo=UTC)


def test_mail_that_does_not_name_the_job_asks_which_one():
    (proposal,) = _pa().match_messages([UNNAMED], _jobs())
    assert proposal.job_id is None
    assert proposal.company == "NVIDIA"
    assert [j.id for j in proposal.candidate_jobs] == ["j-qa", "j-hpc"]


def test_a_company_with_one_open_job_takes_the_mail():
    mail = _mail("m5", "We got your application!", "Thank you for applying to Similarweb!",
                 "no-reply <no-reply@us.greenhouse-mail.io>", "Tue, 15 Dec 2026 04:00:00 +0000")
    (proposal,) = _pa().match_messages([mail], _jobs())
    assert proposal.job_id == "j-sw"


def test_the_longest_title_wins():
    pa = _pa()
    jobs = [pa.OpenJob(id="short", company="NVIDIA", title="AI Engineer"),
            pa.OpenJob(id="long", company="NVIDIA", title="Senior HPC AI Engineer")]
    (proposal,) = pa.match_messages([CONFIRM_HPC], jobs)
    assert proposal.job_id == "long"


def test_unrelated_and_already_linked_mail_is_left_out():
    proposals = _pa().match_messages([NEWSLETTER, CONFIRM_HPC], _jobs(), already_linked=["m1"])
    assert proposals == []


def test_company_mail_that_names_no_job_is_left_out():
    """A reward or a course reply from the company's own address is not a job reply."""
    reward = _mail("m6", "Congrats! Confirmation of your redemption code",
                   "NVIDIA Congratulations! You have successfully claimed a reward.",
                   "NVIDIA <no-reply@dmomail.nvidia.com>", "Sat, 24 Jan 2026 09:00:00 +0000")
    course = _mail("m7", "RL course", "Thank you for applying to the course. We cannot offer you a seat.",
                   "Someone <someone@nvidia.com>", "Wed, 19 Aug 2026 09:00:00 +0000")
    assert _pa().match_messages([reward, course], _jobs()) == []


def test_company_mail_that_names_a_job_counts():
    mail = _mail("m8", "Interview", "We would like to schedule an interview for the QA Automation Engineer role.",
                 "Recruiter <recruiter@nvidia.com>", "Wed, 2 Dec 2026 09:00:00 +0000")
    (proposal,) = _pa().match_messages([mail], _jobs())
    assert proposal.job_id == "j-qa"


def test_named_jobs_come_before_unclear_ones():
    proposals = _pa().match_messages([UNNAMED, CONFIRM_HPC], _jobs())
    assert [p.job_id for p in proposals] == ["j-hpc", None]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@pytest.fixture()
def app_client(request):
    sys.modules.pop("app.past_applications", None)
    return request.getfixturevalue("sync_app")


def test_finding_reads_gmail_but_records_nothing(app_client, monkeypatch):
    client, gmail_client = app_client
    _connect(gmail_client)
    job = _make_job(client, company="NVIDIA", title="Senior HPC AI Engineer")
    queries = []

    def fake_search(query, n):
        queries.append(query)
        return [CONFIRM_HPC, REJECT_HPC]

    monkeypatch.setattr(gmail_client, "search_message_metadata", fake_search)

    r = client.post("/gmail/past-applications", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["gmail_connected"] is True
    assert len(queries) == 1
    (proposal,) = body["proposals"]
    assert proposal["job_id"] == job["id"]
    assert proposal["applied_on"].startswith("2026-11-03")
    assert client.get("/applications").json() == []


def test_finding_without_gmail_says_so(app_client):
    client, _ = app_client
    r = client.post("/gmail/past-applications", json={})
    assert r.json()["gmail_connected"] is False


def test_an_expired_login_is_reported(app_client, monkeypatch):
    client, gmail_client = app_client
    _connect(gmail_client)
    _make_job(client, company="NVIDIA", title="Senior HPC AI Engineer")

    def refused(query, n):
        raise gmail_client.GmailLoginExpiredError(gmail_client.LOGIN_EXPIRED_MESSAGE)

    monkeypatch.setattr(gmail_client, "search_message_metadata", refused)
    body = client.post("/gmail/past-applications", json={}).json()
    assert body["gmail_connected"] is False
    assert "expired" in body["message"]


def _email(mail, classification):
    return {
        "message_id": mail["id"],
        "thread_id": mail["thread_id"],
        "subject": mail["subject"],
        "sender": mail["from"],
        "snippet": mail["snippet"],
        "received_at": {
            "m1": "2026-11-03T09:00:00Z",
            "m2": "2026-11-20T09:00:00Z",
        }[mail["id"]],
        "classification": classification,
    }


def test_recording_applies_on_the_date_and_ends_rejected(app_client):
    client, _ = app_client
    job = _make_job(client, company="NVIDIA", title="Senior HPC AI Engineer")

    # Sent newest first: the order they arrived in decides the status.
    r = client.post(
        f"/jobs/{job['id']}/record-past-application",
        json={
            "applied_at": "2026-11-03T09:00:00Z",
            "emails": [_email(REJECT_HPC, "rejection"), _email(CONFIRM_HPC, "submission_confirmation")],
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["applied_at"].startswith("2026-11-03")

    (application,) = client.get("/applications").json()
    assert application["status"] == "rejected"
    events = client.get(f"/applications/{application['id']}/events").json()
    by_type = {e["event_type"]: e["event_time"] for e in events}
    assert by_type["submitted"].startswith("2026-11-03")
    assert by_type["email_confirmation_received"].startswith("2026-11-03")
    assert by_type["email_rejection_received"].startswith("2026-11-20")
    links = client.get(f"/applications/{application['id']}/email-links").json()
    assert sorted(link["gmail_message_id"] for link in links) == ["m1", "m2"]


def test_recording_twice_is_refused(app_client):
    client, _ = app_client
    job = _make_job(client, company="NVIDIA", title="Senior HPC AI Engineer")
    body = {"applied_at": "2026-11-03T09:00:00Z", "emails": []}
    assert client.post(f"/jobs/{job['id']}/record-past-application", json=body).status_code == 200
    assert client.post(f"/jobs/{job['id']}/record-past-application", json=body).status_code == 409


@pytest.mark.parametrize(
    "body",
    [
        {"applied_at": "2999-01-01T00:00:00Z", "emails": []},
        {"applied_at": "2026-11-03T09:00:00Z", "emails": [{"message_id": "x", "classification": "made_up"}]},
    ],
)
def test_a_future_date_or_unknown_label_is_refused(app_client, body):
    client, _ = app_client
    job = _make_job(client, company="NVIDIA", title="Senior HPC AI Engineer")
    r = client.post(f"/jobs/{job['id']}/record-past-application", json=body)
    assert r.status_code == 422
    assert client.get("/applications").json() == []
