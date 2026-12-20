from datetime import datetime, timedelta, timezone

from app.application_insights import build_insights
from app.models import Application, ApplicationEvent, EmailLink

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)  # a Sunday


def _app(status, sent_days_ago=None, events=(), emails=()):
    app = Application(job_id="job", status=status)
    app.submitted_at = NOW - timedelta(days=sent_days_ago) if sent_days_ago is not None else None
    app.events = [
        ApplicationEvent(event_type=kind, event_time=NOW - timedelta(days=ago)) for kind, ago in events
    ]
    app.email_links = [
        EmailLink(gmail_message_id=f"m{i}", classified_status=cls, received_at=NOW - timedelta(days=ago))
        for i, (cls, ago) in enumerate(emails)
    ]
    return app


def test_funnel_counts_the_furthest_stage_reached_not_the_current_one():
    apps = [
        _app("draft"),  # never sent: left out
        _app("submitted", 3),  # no reply
        _app("submitted", 5, emails=[("confirmation", 4)]),  # confirmation is not a reply
        _app("rejected", 10, events=[("marked_interview", 6), ("marked_rejected", 2)]),
        _app("offer", 20),
        _app("response_received", 8),
    ]
    funnel = build_insights(apps, days=None, now=NOW)["funnel"]
    assert funnel == {
        "sent": 5,
        "heard": 3,
        "interview": 2,
        "offer": 1,
        "no_reply": 2,
        "rejected": 1,
        "withdrawn": 0,
    }


def test_range_limits_the_funnel_to_recently_sent_applications():
    apps = [_app("submitted", 3), _app("submitted", 40), _app("offer", 200)]
    assert build_insights(apps, days=30, now=NOW)["funnel"]["sent"] == 1
    assert build_insights(apps, days=90, now=NOW)["funnel"]["sent"] == 2
    assert build_insights(apps, days=None, now=NOW)["funnel"]["sent"] == 3


def test_a_classified_email_counts_as_a_reply_in_its_week():
    apps = [_app("submitted", 9, emails=[("next_step", 1)])]
    result = build_insights(apps, days=None, now=NOW, weeks=3)
    assert result["funnel"]["interview"] == 1
    assert [w["sent"] for w in result["weeks"]] == [0, 1, 0]
    assert [w["heard"] for w in result["weeks"]] == [0, 0, 1]
    # Weeks start on Monday.
    assert result["weeks"][-1]["week_start"] == "2026-12-14"


def test_an_unmarked_application_drops_out_even_with_its_old_submitted_event():
    unmarked = _app("draft", events=[("submitted", 3)])
    assert build_insights([unmarked], days=None, now=NOW)["funnel"]["sent"] == 0


def test_an_other_email_is_not_a_reply():
    app = _app("submitted", 5, events=[("email_other_received", 2)], emails=[("other", 2)])
    result = build_insights([app], days=None, now=NOW)
    assert result["funnel"]["heard"] == 0
    assert sum(w["heard"] for w in result["weeks"]) == 0


def test_week_bars_use_the_same_cut_as_the_funnel():
    # Sent 32 days ago: outside a 30-day funnel, but inside the first week shown.
    apps = [_app("submitted", 32)]
    result = build_insights(apps, days=30, now=NOW)
    assert result["funnel"]["sent"] == 0
    assert sum(w["sent"] for w in result["weeks"]) == 0


def test_week_count_follows_the_range():
    apps = [_app("submitted", 3), _app("submitted", 60)]
    # 90 days back from Sun 20 Dec is Mon 21 Sep: 13 week starts.
    assert len(build_insights(apps, days=90, now=NOW)["weeks"]) == 13
    # All time starts at the first sent application's week (19 Oct): 9 weeks.
    assert len(build_insights(apps, days=None, now=NOW)["weeks"]) == 9
    assert len(build_insights([], days=None, now=NOW)["weeks"]) == 4


def test_naive_timestamps_from_sqlite_are_read_as_utc():
    app = _app("submitted")
    app.submitted_at = (NOW - timedelta(days=1)).replace(tzinfo=None)
    assert build_insights([app], days=7, now=NOW)["funnel"]["sent"] == 1


def _job(client):
    return client.post(
        "/jobs",
        json={"source_platform": "linkedin", "company": "Acme", "title": "Engineer", "description_text": "x"},
    ).json()


def test_insights_endpoint_and_new_status_moves(client):
    job = _job(client)
    app_id = client.post("/applications", json={"job_id": job["id"]}).json()["id"]
    assert client.post(f"/applications/{app_id}/submit").status_code == 200

    moved = client.post(f"/applications/{app_id}/mark-response").json()
    assert moved["status"] == "response_received"
    assert moved["timeline_stage"] == "response_received"

    moved = client.post(f"/applications/{app_id}/mark-offer").json()
    assert moved["timeline_stage"] == "offer"

    body = client.get("/applications/insights", params={"days": 30}).json()
    assert body["days"] == 30
    assert body["funnel"]["sent"] == 1
    assert body["funnel"]["offer"] == 1
    # 30 days touch 5 or 6 week starts, depending on today's weekday.
    assert len(body["weeks"]) in (5, 6)

    moved = client.post(f"/applications/{app_id}/mark-withdrawn").json()
    assert moved["timeline_stage"] == "withdrawn"
    assert client.get("/applications/insights").json()["funnel"]["withdrawn"] == 1


def test_insights_rejects_a_bad_range(client):
    assert client.get("/applications/insights", params={"days": 0}).status_code == 422


def test_undo_move_puts_back_the_status_and_drops_the_event(client):
    job_id = _job(client)["id"]
    app_id = client.post("/applications", json={"job_id": job_id}).json()["id"]
    client.post(f"/applications/{app_id}/submit")

    client.post(f"/applications/{app_id}/mark-rejected")
    undone = client.post(f"/applications/{app_id}/undo-move")
    assert undone.status_code == 200
    assert undone.json()["status"] == "submitted"
    assert undone.json()["timeline_stage"] == "sent"
    types = [e["event_type"] for e in client.get(f"/applications/{app_id}/events").json()]
    assert "marked_rejected" not in types
    assert client.get("/applications/insights").json()["funnel"]["rejected"] == 0

    # Nothing left to undo: the last event is the submission itself.
    assert client.post(f"/applications/{app_id}/undo-move").status_code == 409


def test_undo_move_refuses_once_something_happened_since(client):
    job_id = _job(client)["id"]
    app_id = client.post("/applications", json={"job_id": job_id}).json()["id"]
    client.post(f"/applications/{app_id}/submit")
    client.post(f"/applications/{app_id}/mark-interview")
    client.post(f"/applications/{app_id}/mark-offer")
    assert client.post(f"/applications/{app_id}/undo-move").json()["status"] == "interview"
    assert client.post(f"/applications/{app_id}/undo-move").json()["status"] == "submitted"
    client.post(f"/applications/{app_id}/mark-response")
    client.post(
        f"/applications/{app_id}/events",
        json={"event_type": "note", "notes": "Called the recruiter"},
    )
    assert client.post(f"/applications/{app_id}/undo-move").status_code == 409
