"""A company's referral shortlist (``app.company_roles``, ``/company-roles``).

No board is ever read over the network: each test swaps in a fake fetcher.
The model call is the fit tests' fake, guarded as there.
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone

import pytest

from tests.test_job_fit import (  # noqa: F401 - fixtures used by name
    candidate_root,
    fit_payload,
    install,
    real_call_guard,
)


@pytest.fixture()
def roles_client(request, candidate_root, monkeypatch):
    """A client whose discovery, fit and shortlist modules use this test's database."""
    for name in ("app.discovery", "app.routers.discovery", "app.discovery_settings", "app.job_fit"):
        sys.modules.pop(name, None)
    client = request.getfixturevalue("client")
    monkeypatch.setenv("JOBAPPLY_MASTER_RESUMES_ROOT", str(candidate_root / "master_resumes"))
    return client


def _m(name: str):
    return sys.modules[name]


def _session():
    return _m("app.db").SessionLocal()


def _source(provider="eightfold", token="jobs.example.com/example.com", company="Example Co") -> str:
    db = _session()
    try:
        row = _m("app.models").DiscoverySource(provider=provider, board_token=token, company_name=company)
        db.add(row)
        db.commit()
        return row.id
    finally:
        db.close()


def _posting(n: int, title: str, *, location="Israel, Haifa", description="", provider="eightfold"):
    jb = _m("app.job_boards")
    url = f"https://jobs.example.com/careers?pid={n}"
    return jb.NormalizedPosting(
        provider=provider,
        external_job_id=f"JR{n}",
        title=title,
        company_name=None,
        location=location,
        remote=None,
        url=url,
        canonical_url=url,
        description_text=description,
        posted_at=None,
    )


def _fake_board(monkeypatch, postings, *, describe=None):
    jb = _m("app.job_boards")
    calls = []

    def fetch(provider, board_token, **kwargs):
        calls.append({"provider": provider, "token": board_token, **kwargs})
        result = jb.BoardFetchResult(ok=True, postings=list(postings))
        result.describe = describe
        return result

    monkeypatch.setattr(jb, "fetch_postings", fetch)
    return calls


# ---- The title screen -------------------------------------------------------


@pytest.mark.parametrize(
    "title, reason",
    [
        ("Physical Design Backend Engineer", "chip design"),
        ("Senior IC System Level Test Engineer", "hardware"),
        ("Infrastructure ME Procurement Team Manager", "not engineering"),
        ("Senior Recruiting Business Partner", "not engineering"),
        ("Engineering Manager, Network System Validation", "people manager"),
        ("Senior Software Technical Program Manager", "program management"),
        ("Senior SRE Engineer", None),
        ("Senior AI Engineer, Auto- Ontology", None),
        ("SW Automation Student, Annapurna Labs", None),
        ("Iconic Platform Engineer", None),
    ],
)
def test_title_screen(roles_client, title, reason):
    assert _m("app.company_roles").screen_title(title) == reason


@pytest.mark.parametrize(
    "name, key",
    [
        ("NVIDIA (careers site)", "nvidia"),
        ("Nvidia", "nvidia"),
        ("  Example   Co ", "example co"),
        ("Acme (Israel) Ltd", "acme (israel) ltd"),
        ("(stealth)", "(stealth)"),
    ],
)
def test_company_key_ignores_a_note_in_brackets_at_the_end(roles_client, name, key):
    assert _m("app.company_roles").company_key(name) == key


def test_a_company_s_boards_group_across_their_names(roles_client, monkeypatch):
    workday = _source(provider="workday", token="example.wd5.myworkdayjobs.com/External", company="Example")
    _source(company="EXAMPLE (careers site)")
    _fake_board(monkeypatch, [_posting(1, "Backend Engineer", description="x")])
    body = roles_client.post("/company-roles/scan", json={"company": "Example"}).json()
    assert len(body["results"]) == 1 and body["browser_source_ids"] == [workday]
    (company,) = roles_client.get("/company-roles/companies").json()
    assert company["key"] == "example" and len(company["sources"]) == 2
    assert company["company"] == "EXAMPLE"


# ---- Scanning a board the backend reads ------------------------------------


def test_scan_lists_every_role_in_your_places_without_the_keyword_filter(roles_client, monkeypatch):
    roles_client.put("/discovery/filters", json={"include_keywords": ["python"], "exclude_keywords": [], "locations": ["israel"], "remote_ok": False, "max_new_per_run": 50})
    _source()
    calls = _fake_board(
        monkeypatch,
        [
            _posting(1, "Senior SRE Engineer"),
            _posting(2, "Physical Design Engineer"),
            _posting(3, "Senior SRE Engineer", location="USA, Santa Clara"),
        ],
        describe=lambda p: f"About {p.external_job_id}",
    )

    body = roles_client.post("/company-roles/scan", json={"company": "Example Co"}).json()

    assert calls[0]["keywords"] == [] and calls[0]["locations"] == ["israel"]
    (result,) = body["results"]
    assert result["error"] is None
    assert (result["listed"], result["new"], result["set_aside"], result["described"]) == (2, 2, 1, 1)
    roles = {r["external_job_id"]: r for r in roles_client.get("/company-roles?company=example co").json()}
    assert set(roles) == {"JR1", "JR2"}
    assert roles["JR1"]["has_description"] is True and roles["JR1"]["screen_reason"] is None
    # A role the screen set aside is not read in full.
    assert roles["JR2"]["has_description"] is False and roles["JR2"]["screen_reason"] == "chip design"


def test_a_role_missing_from_a_later_full_scan_is_marked_gone_and_comes_back(roles_client, monkeypatch):
    _source()
    _fake_board(monkeypatch, [_posting(1, "Backend Engineer", description="x"), _posting(2, "Data Engineer", description="y")])
    roles_client.post("/company-roles/scan", json={"company": "example co"})
    _fake_board(monkeypatch, [_posting(1, "Backend Engineer")])
    gone = roles_client.post("/company-roles/scan", json={"company": "example co"}).json()["results"][0]
    assert gone["gone"] == 1
    roles = {r["external_job_id"]: r for r in roles_client.get("/company-roles?company=example co").json()}
    assert roles["JR2"]["gone_at"] is not None
    # A list without descriptions keeps the stored one.
    assert roles["JR1"]["has_description"] is True

    _fake_board(monkeypatch, [_posting(1, "Backend Engineer"), _posting(2, "Data Engineer")])
    roles_client.post("/company-roles/scan", json={"company": "example co"})
    roles = {r["external_job_id"]: r for r in roles_client.get("/company-roles?company=example co").json()}
    assert roles["JR2"]["gone_at"] is None


def test_a_board_that_fails_is_reported_not_raised(roles_client, monkeypatch):
    _source()
    jb = _m("app.job_boards")
    monkeypatch.setattr(
        jb, "fetch_postings", lambda *a, **k: jb.BoardFetchResult(ok=False, error="HTTP 503", error_kind="unavailable")
    )
    body = roles_client.post("/company-roles/scan", json={"company": "example co"}).json()
    assert body["results"][0]["error"] == "HTTP 503"


def test_a_company_with_no_board_is_404(roles_client):
    assert roles_client.post("/company-roles/scan", json={"company": "Nobody"}).status_code == 404


def test_workday_boards_are_named_for_the_extension_not_read(roles_client, monkeypatch):
    workday = _source(provider="workday", token="example.wd5.myworkdayjobs.com/External")
    calls = _fake_board(monkeypatch, [])
    body = roles_client.post("/company-roles/scan", json={"company": "Example Co"}).json()
    assert body == {"results": [], "browser_source_ids": [workday]}
    assert calls == []


# ---- Workday through the extension -----------------------------------------


def test_browser_plan_and_results(roles_client):
    workday = _source(provider="workday", token="example.wd5.myworkdayjobs.com/External")
    plan = roles_client.get("/company-roles/browser-plan?company=Example Co").json()
    assert plan["keywords"] == [] and plan["report_all"] is True
    assert "physical design" in plan["title_exclude"]
    assert [s["id"] for s in plan["sources"]] == [workday]

    item = lambda n, title: {  # noqa: E731
        "title": title,
        "externalPath": f"/job/Israel-Haifa/X_JR{n}",
        "locationsText": "Israel, Haifa",
        "postedOn": "Posted Today",
        "bulletFields": [f"JR{n}"],
    }
    listed = [item(1, "Senior SRE Engineer"), item(2, "Physical Design Engineer")]
    jobs = [{**item(1, "Senior SRE Engineer"), "description": "<p>Run the clusters.</p>"}]
    r = roles_client.post(
        "/company-roles/browser-results",
        json={"source_id": workday, "jobs": jobs, "listed": listed, "labels": ["Israel, Haifa"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["result"]["listed"] == 2
    roles = {x["external_job_id"]: x for x in roles_client.get("/company-roles?company=example co").json()}
    assert roles["JR1"]["has_description"] is True
    assert roles["JR2"]["screen_reason"] == "chip design"
    # Now held in full, JR1 is not read again.
    assert roles_client.get("/company-roles/browser-plan?company=example co").json()["known_ids"] == ["JR1"]


def test_browser_results_for_an_unknown_source_is_404(roles_client):
    r = roles_client.post("/company-roles/browser-results", json={"source_id": "nope", "jobs": [], "listed": []})
    assert r.status_code == 404


# ---- Scoring and the list --------------------------------------------------


def test_score_queues_kept_roles_with_a_description_and_stores_each_fit(roles_client, monkeypatch):
    _source()
    _fake_board(
        monkeypatch,
        [
            _posting(1, "Senior SRE Engineer", description="Run Kubernetes."),
            _posting(2, "Physical Design Engineer", description="Chips."),
            _posting(3, "Backend Engineer"),
        ],
    )
    roles_client.post("/company-roles/scan", json={"company": "example co"})
    fake = install(monkeypatch, fit_payload(score=77))

    body = roles_client.post("/company-roles/score", json={"company": "example co"}).json()
    assert body["total"] == 1
    _m("app.fit_batch").get_scorer().wait(10)

    assert len(fake.calls) == 1
    assert "Run Kubernetes." in fake.calls[0]["prompt"]
    roles = {r["external_job_id"]: r for r in roles_client.get("/company-roles?company=example co").json()}
    assert roles["JR1"]["fit"]["score"] == 77
    assert roles["JR2"]["fit"] is None and roles["JR3"]["fit"] is None
    summary = roles_client.get("/company-roles/companies").json()
    assert summary[0]["key"] == "example co" and summary[0]["roles"] == 3 and summary[0]["scored"] == 1


def test_a_role_put_back_on_the_shortlist_is_scored(roles_client, monkeypatch):
    _source()
    _fake_board(monkeypatch, [_posting(2, "Physical Design Engineer", description="Chips.")])
    roles_client.post("/company-roles/scan", json={"company": "example co"})
    (role,) = roles_client.get("/company-roles?company=example co").json()

    updated = roles_client.patch(f"/company-roles/{role['id']}", json={"included": True}).json()
    assert updated["included"] is True and updated["screen_reason"] == "chip design"
    install(monkeypatch, fit_payload(score=30))
    assert roles_client.post("/company-roles/score", json={"company": "example co"}).json()["total"] == 1
    _m("app.fit_batch").get_scorer().wait(10)
    # A later scan keeps the choice.
    roles_client.post("/company-roles/scan", json={"company": "example co"})
    (again,) = roles_client.get("/company-roles?company=example co").json()
    assert again["included"] is True and again["fit"]["score"] == 30


def test_your_history_with_a_role_is_shown(roles_client, monkeypatch):
    _source(company="NVIDIA")
    _fake_board(monkeypatch, [_posting(7, "Software Validation Engineer"), _posting(8, "System Software Engineer")])
    roles_client.post("/company-roles/scan", json={"company": "NVIDIA"})
    db = _session()
    try:
        models = _m("app.models")
        by_id = models.Job(source_platform="workday", external_url="https://x/1", company="NVIDIA", title="Other title", external_job_id="JR7", description_text="x")
        by_title = models.Job(source_platform="manual", external_url="https://x/2", company="NVIDIA", title="System Software Engineer", description_text="x")
        db.add_all([by_id, by_title])
        db.flush()
        db.add(models.Application(job_id=by_id.id, status="rejected", submitted_at=datetime(2026, 11, 29, tzinfo=timezone.utc)))
        db.commit()
    finally:
        db.close()

    roles = {r["external_job_id"]: r for r in roles_client.get("/company-roles?company=nvidia").json()}
    assert roles["JR7"]["history"]["application_status"] == "rejected"
    assert roles["JR7"]["history"]["applied_at"].startswith("2026-11-29")
    assert roles["JR8"]["history"]["application_status"] is None


def test_patch_an_unknown_role_is_404(roles_client):
    assert roles_client.patch("/company-roles/nope", json={"included": True}).status_code == 404


def test_a_picked_role_tracks_its_referral_across_scans_and_companies(roles_client, monkeypatch):
    _source(company="NVIDIA")
    _fake_board(monkeypatch, [_posting(7, "Senior SRE Engineer"), _posting(8, "System Software Engineer")])
    roles_client.post("/company-roles/scan", json={"company": "NVIDIA"})
    roles = {r["external_job_id"]: r for r in roles_client.get("/company-roles?company=nvidia").json()}
    assert roles["JR7"]["referral_stage"] is None and roles["JR7"]["referral_note"] is None
    assert roles_client.get("/company-roles/picks").json() == []

    picked = roles_client.patch(f"/company-roles/{roles['JR7']['id']}", json={"referral_stage": "picked"}).json()
    assert picked["referral_stage"] == "picked" and picked["referral_stage_at"]
    # A note alone leaves the stage and its date as they were.
    noted = roles_client.patch(
        f"/company-roles/{roles['JR7']['id']}", json={"referral_note": "  Asked Dana on Slack  "}
    ).json()
    assert noted["referral_note"] == "Asked Dana on Slack"
    assert noted["referral_stage"] == "picked" and noted["referral_stage_at"] == picked["referral_stage_at"]
    assert noted["included"] is False

    asked = roles_client.patch(f"/company-roles/{roles['JR7']['id']}", json={"referral_stage": "asked"}).json()
    assert asked["referral_stage"] == "asked"

    # A later scan that no longer lists it keeps the pick.
    _fake_board(monkeypatch, [_posting(8, "System Software Engineer")])
    roles_client.post("/company-roles/scan", json={"company": "NVIDIA"})
    (pick,) = roles_client.get("/company-roles/picks").json()
    assert pick["external_job_id"] == "JR7" and pick["referral_stage"] == "asked" and pick["gone_at"]
    assert pick["referral_note"] == "Asked Dana on Slack"

    unpicked = roles_client.patch(f"/company-roles/{roles['JR7']['id']}", json={"referral_stage": None}).json()
    assert unpicked["referral_stage"] is None and unpicked["referral_stage_at"] is None
    assert roles_client.get("/company-roles/picks").json() == []


def test_an_unknown_referral_stage_is_refused(roles_client, monkeypatch):
    _source()
    _fake_board(monkeypatch, [_posting(1, "Software Engineer")])
    roles_client.post("/company-roles/scan", json={"company": "example co"})
    (role,) = roles_client.get("/company-roles?company=example co").json()
    assert roles_client.patch(f"/company-roles/{role['id']}", json={"referral_stage": "hired"}).status_code == 422


def test_a_role_becomes_a_job_with_its_fit_and_only_once(roles_client, monkeypatch):
    _source(company="NVIDIA (careers site)")
    _fake_board(monkeypatch, [_posting(7, "Senior SRE Engineer", description="Run Slurm clusters.")])
    roles_client.post("/company-roles/scan", json={"company": "NVIDIA"})
    (role,) = roles_client.get("/company-roles?company=nvidia").json()
    install(monkeypatch, fit_payload(score=77))
    roles_client.post("/company-roles/score", json={"company": "nvidia"})
    _m("app.fit_batch").get_scorer().wait(10)

    made = roles_client.post(f"/company-roles/{role['id']}/job").json()
    assert made["made"] is True
    job = roles_client.get(f"/jobs/{made['job_id']}").json()
    assert (job["company"], job["title"], job["external_job_id"]) == ("NVIDIA", "Senior SRE Engineer", "JR7")
    assert "Slurm" in job["description_text"]
    assert job["fit"]["score"] == 77

    # The role now shows the job as yours, and a second press opens the same one.
    (again,) = roles_client.get("/company-roles?company=nvidia").json()
    assert again["history"]["job_id"] == made["job_id"]
    assert roles_client.post(f"/company-roles/{role['id']}/job").json() == {"job_id": made["job_id"], "made": False}


def test_a_role_without_a_description_cannot_become_a_job(roles_client, monkeypatch):
    _source()
    _fake_board(monkeypatch, [_posting(1, "Software Engineer")])
    roles_client.post("/company-roles/scan", json={"company": "example co"})
    (role,) = roles_client.get("/company-roles?company=example co").json()
    r = roles_client.post(f"/company-roles/{role['id']}/job")
    assert r.status_code == 409 and "description" in r.text
    assert roles_client.post("/company-roles/nope/job").status_code == 404
