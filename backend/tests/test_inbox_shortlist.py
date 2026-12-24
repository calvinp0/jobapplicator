"""The shortlist of postings waiting for review (``app.inbox_shortlist``).

The model call is always the fit tests' fake, as in ``test_fit_batch``.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from tests.test_job_fit import (  # noqa: F401 - fixtures used by name
    candidate_root,
    failed_result,
    fit_client,
    fit_payload,
    install,
    real_call_guard,
)


def _shortlist():
    return sys.modules["app.inbox_shortlist"]


def _capture(title: str, *, text: str = "Python services.", **fields) -> str:
    db = sys.modules["app.db"].SessionLocal()
    try:
        slug = title.replace(" ", "-")
        row = sys.modules["app.models"].JobCapture(
            **{
                "source_platform": "greenhouse",
                "capture_method": "ats_board_poll",
                "external_url": f"https://example.com/{slug}",
                "external_job_id": slug,
                "company": "Example Corp",
                "title": title,
                "description_text": text,
                **fields,
            }
        )
        db.add(row)
        db.commit()
        return row.id
    finally:
        db.close()


def _score(client) -> None:
    assert client.post("/inbox-shortlist/score").status_code == 202
    sys.modules["app.fit_batch"].get_scorer().wait(10)


@pytest.mark.parametrize(
    "title, kept",
    [
        ("Software Engineer", True),
        ("DevOps Engineer", True),
        ("AI Researcher", True),
        ("Student Developer", True),
        ("Data Engineer - Threat Research", True),
        ("Chrome Engineer", True),
        ("Commercial Account Executive - Israel", False),
        ("Recruiter, Sales (APJ)", False),
        ("Platform Team Lead", False),
        ("Senior FP&A Analyst", False),
        ("HR Operations", False),
        ("Brand Designer Lead", False),
        ("Head of Pricing- Maternity Cover", False),
        ("Senior AI Product Manager", False),
    ],
)
def test_title_screen(client, title, kept):
    assert (_shortlist().screen(SimpleNamespace(title=title)) is None) is kept


def test_relevance_prefers_your_keywords_and_reachable_seniority(client):
    keywords = ["python", "hpc"]

    def points(title, text="Python."):
        return _shortlist().relevance(SimpleNamespace(title=title, description_text=text), keywords)

    assert points("HPC Engineer") > points("Software Engineer") > points("Principal Engineer")
    assert points("Software Engineer") > points("Software Engineer", "Python. 8+ years of experience.")


def test_scores_kept_postings_and_lists_the_best_first(fit_client, monkeypatch):
    _capture("Account Executive")
    _capture("Principal Engineer")
    _capture("Python Engineer")
    _capture("Data Engineer", text="Excel.")
    monkeypatch.setattr(
        _shortlist(), "get_discovery_filters", lambda: SimpleNamespace(include_keywords=["Python"])
    )
    before = fit_client.get("/inbox-shortlist").json()
    assert (before["waiting"], before["to_score"], before["scored"]) == (4, 3, 0)
    assert [a["reason"] for a in before["set_aside"]] == ["sales"]

    # Scored in relevance order: Python Engineer, Data Engineer, Principal.
    fake = install(
        monkeypatch,
        fit_payload(score=40, verdict="stretch"),
        fit_payload(score=81, verdict="strong"),
        fit_payload(score=5, verdict="skip"),
    )
    _score(fit_client)
    assert len(fake.calls) == 3

    after = fit_client.get("/inbox-shortlist").json()
    assert [(b["title"], b["fit"]["score"]) for b in after["best"]] == [
        ("Data Engineer", 81),
        ("Python Engineer", 40),
    ]
    assert (after["to_score"], after["scored"], after["skipped"]) == (0, 3, 1)


def test_one_press_scores_one_batch(fit_client, monkeypatch):
    monkeypatch.setattr(_shortlist(), "BATCH_SIZE", 2)
    for n in range(3):
        _capture(f"Engineer {n}")
    install(monkeypatch, fit_payload(), fit_payload())
    _score(fit_client)
    view = fit_client.get("/inbox-shortlist").json()
    assert (view["scored"], view["to_score"]) == (2, 1)


def test_a_failure_is_kept_and_goes_to_the_back(fit_client, monkeypatch):
    monkeypatch.setattr(_shortlist(), "BATCH_SIZE", 1)
    monkeypatch.setattr(
        _shortlist(), "get_discovery_filters", lambda: SimpleNamespace(include_keywords=["Python"])
    )
    failed = _capture("Python Engineer")
    _capture("Engineer")
    install(monkeypatch, failed_result("timeout"))
    _score(fit_client)
    db = sys.modules["app.db"].SessionLocal()
    try:
        assert db.get(sys.modules["app.models"].JobCapture, failed).fit_scoring_error
        order = _shortlist().to_score(db, _shortlist().waiting(db))
        assert [c.title for c in order] == ["Engineer", "Python Engineer"]
    finally:
        db.close()


def test_the_score_moves_to_the_job_on_confirm(fit_client, monkeypatch):
    capture = _capture("Python Engineer")
    install(monkeypatch, fit_payload(score=72))
    _score(fit_client)
    job = fit_client.post(f"/captures/{capture}/confirm").json()
    assert job["fit_score"] == 72 and job["fit"]["verdict"] == "possible"
    assert fit_client.get("/inbox-shortlist").json()["waiting"] == 0


def test_a_replaced_description_drops_the_old_score(fit_client, monkeypatch):
    capture = _capture("Python Engineer")
    install(monkeypatch, fit_payload())
    _score(fit_client)
    job = fit_client.post(
        f"/captures/{capture}/confirm", json={"description_text": "A different job."}
    ).json()
    assert job["fit_score"] is None


def test_dismissed_and_hand_captures_are_left_out(fit_client):
    dismissed = _capture("Engineer")
    fit_client.post(f"/captures/{dismissed}/dismiss")
    _capture("Developer", capture_method="chrome_extension")
    assert fit_client.get("/inbox-shortlist").json()["waiting"] == 0


def test_everything_left_can_be_scored_and_kept_to_some(fit_client, monkeypatch):
    monkeypatch.setattr(_shortlist(), "BATCH_SIZE", 1)
    ids = [_capture(f"Engineer {n}") for n in range(4)]
    pending = fit_client.get("/inbox-shortlist").json()["pending"]
    assert len(pending) == 4
    install(monkeypatch, *[fit_payload() for _ in range(4)])
    assert fit_client.post("/inbox-shortlist/score", json={"only": pending[:2], "everything": True}).status_code == 202
    sys.modules["app.fit_batch"].get_scorer().wait()
    view = fit_client.get("/inbox-shortlist").json()
    assert set(view["scores"]) == set(pending[:2]) and view["to_score"] == 2
    fit_client.post("/inbox-shortlist/score", json={"everything": True})
    sys.modules["app.fit_batch"].get_scorer().wait()
    assert fit_client.get("/inbox-shortlist").json()["to_score"] == 0
    assert ids


def test_a_batch_stops_after_three_failures_in_a_row():
    from app.fit_batch import BatchScorer

    def score(_db, item):
        if item != "ok":
            raise RuntimeError("limit reached")

    class Session:
        def close(self):
            pass

    batch = BatchScorer({"x": score}, Session)
    batch.enqueue(("x", item, item) for item in ["a", "b", "ok", "c", "d", "e", "f", "g"])
    batch.wait()
    status = batch.status()
    assert (status["halted"], status["done"], len(status["failed"]), status["total"]) == (True, 1, 5, 6)
    batch.enqueue([("x", "ok", "ok")])
    batch.wait()
    assert batch.status()["halted"] is False
