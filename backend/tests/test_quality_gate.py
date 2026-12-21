"""Tests for the quality gate: length and echo checks, the review verdict,
the approval refusal, the one automatic revision, and empty evidence sources.

Workers run in dry-run mode and ``subprocess.Popen`` raises, as in
``test_run_background``, so no real model call can happen.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from .test_run_background import (
    EXPECTED_OUTPUTS,
    SUGGESTIONS_JSON,
    _row,
    _seed_run,
    _set_status,
    _versions_for,
)

REVIEW = "# Recruiter Review\n\n## Overall Recommendation\n{verdict}\n\n{rest}\n\n## Scorecard\n"


def _review(verdict: str, rest: str = "Reasons follow.") -> str:
    return REVIEW.format(verdict=verdict, rest=rest)


def _resume(*, summary: str = "Engineer who builds scientific software.", bullets=None, groups=1):
    return {
        "header": {"name": "Test Candidate", "contact_items": ["a@b.c"]},
        "sections": [
            {"type": "summary", "heading": "SUMMARY", "paragraphs": [summary]},
            {
                "type": "skills",
                "heading": "SKILLS",
                "groups": [{"label": f"G{i}", "items": ["Python"]} for i in range(groups)],
            },
            {
                "type": "experience",
                "heading": "EXPERIENCE",
                "entries": [
                    {
                        "title": "Research Engineer",
                        "organization": "Lab",
                        "dates": "2023 – Present",
                        "bullets": bullets or ["Built a job scheduler wrapper."],
                    }
                ],
            },
        ],
        "metadata": {"target_company": "Example Corp", "target_job_title": "ML Engineer"},
    }


@pytest.fixture(autouse=True)
def _never_call_real_claude(monkeypatch, tmp_path):
    binary = tmp_path / "never_claude.sh"
    binary.write_text("#!/bin/sh\nexit 97\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("JOBAPPLY_CLAUDE_DRY_RUN", "1")
    monkeypatch.setenv("JOBAPPLY_CLAUDE_BINARY", str(binary))
    monkeypatch.delenv("JOBAPPLY_AUTO_REVISION", raising=False)

    def _boom(*args, **kwargs):
        raise AssertionError("real Claude call attempted")

    monkeypatch.setattr(subprocess, "Popen", _boom)


@pytest.fixture(autouse=True)
def _registry_is_empty_after_test():
    from app import run_background

    run_background._LIVE.clear()
    yield
    run_background.wait_for_idle(10)
    run_background._LIVE.clear()


@pytest.fixture()
def spawned(monkeypatch):
    from app import run_background

    captured: list[str] = []
    monkeypatch.setattr(run_background, "_spawn", captured.append)
    yield captured
    for run_id in captured:
        run_background._LIVE.pop(run_id, None)


def _write_outputs(run_dir: Path, *, resume: dict, review: str) -> None:
    out = run_dir / "output"
    out.mkdir(parents=True, exist_ok=True)
    for name in EXPECTED_OUTPUTS:
        if name == "tailored_resume.json":
            (out / name).write_text(json.dumps(resume), encoding="utf-8")
        elif name == "resume_suggestions.json":
            (out / name).write_text(SUGGESTIONS_JSON, encoding="utf-8")
        elif name == "recruiter_review.md":
            (out / name).write_text(review, encoding="utf-8")
        else:
            (out / name).write_bytes(f"content for {name}\n".encode("utf-8"))


# ---- pure checks ----


@pytest.mark.parametrize(
    "text, expected",
    [
        (None, True),
        ("", True),
        ("# Evidence Bank\n\nTODO: Add factual evidence.\n", True),
        ("# Notes\n", True),
        ("# Notes\n\nBuilt the scheduler.\n", False),
        ("TODO: one line\nBuilt the scheduler.\n", False),
    ],
)
def test_is_placeholder_text(text, expected):
    from app.quality_gate import is_placeholder_text

    assert is_placeholder_text(text) is expected


def test_verdict_is_read_from_the_first_line_only():
    from app.quality_gate import parse_recruiter_verdict

    review = _review(
        "Submit after minor edits",
        'Without the referral this would be closer to "Needs revision before submit".',
    )
    assert parse_recruiter_verdict(review) == "Submit after minor edits"


def test_verdict_template_line_left_in_is_no_verdict():
    from app.quality_gate import parse_recruiter_verdict

    template = _review(
        "One of: Strong submit | Submit after minor edits | "
        "Needs revision before submit | Do not submit yet"
    )
    assert parse_recruiter_verdict(template) is None
    assert parse_recruiter_verdict("# Recruiter Review\n\n(placeholder)\n") is None
    assert parse_recruiter_verdict(None) is None


def test_length_budgets_are_reported():
    from app.quality_gate import check_length

    resume = _resume(
        summary=" ".join(["word"] * 90),
        bullets=["Did a thing."] * 7 + [" ".join(["long"] * 40)],
        groups=8,
    )
    _, findings = check_length(resume)
    codes = {f.code for f in findings}
    assert {
        "summary_too_long",
        "too_many_skill_groups",
        "too_many_bullets",
        "bullet_too_long",
    } <= codes
    assert all(f.severity == "warn" for f in findings)


def test_a_short_resume_has_no_length_findings():
    from app.quality_gate import check_length

    pages, findings = check_length(_resume())
    assert findings == []
    assert 0 < pages < 1


def test_a_very_long_resume_blocks_on_estimated_pages():
    from app.quality_gate import check_length

    bullet = " ".join(["responsibility"] * 24)
    resume = _resume()
    resume["sections"][2]["entries"] = [
        {"title": f"Role {i}", "organization": "Org", "bullets": [bullet] * 5}
        for i in range(8)
    ]
    pages, findings = check_length(resume)
    assert pages > 2.2
    assert [f.severity for f in findings if f.code == "over_page_limit"] == ["block"]


def test_posting_echo_and_em_dash_are_reported():
    from app.quality_gate import evaluate

    posting = "You build well-structured systems, not just scripts, for a real domain."
    resume = _resume(
        summary="Developer who can build well-structured systems, not just scripts.",
        bullets=["Shipped tooling — used daily."],
    )
    report = evaluate(resume, job_description=posting)
    codes = {f.code for f in report.findings}
    assert {"posting_echo", "em_dash"} <= codes
    assert not report.blocking

    clean = evaluate(_resume(), job_description=posting)
    assert clean.findings == ()


@pytest.mark.parametrize(
    "verdict, blocking, revise",
    [
        ("Strong submit", False, False),
        ("Submit after minor edits", False, True),
        ("Needs revision before submit", True, True),
        ("Do not submit yet", True, False),
    ],
)
def test_verdict_policy(verdict, blocking, revise):
    from app.quality_gate import evaluate, should_auto_revise

    report = evaluate(_resume(), review_markdown=_review(verdict))
    assert report.verdict == verdict
    assert report.blocking is blocking
    assert should_auto_revise(report) is revise


def test_length_finding_alone_asks_for_a_revision():
    from app.quality_gate import evaluate, should_auto_revise

    report = evaluate(_resume(groups=9), review_markdown=_review("Strong submit"))
    assert should_auto_revise(report) is True


# ---- approval gate ----


def _imported_version(client, tmp_path, monkeypatch, *, verdict: str, resume=None) -> dict:
    run = _seed_run(client, tmp_path, monkeypatch)
    _write_outputs(Path(run["run_dir"]), resume=resume or _resume(), review=_review(verdict))
    _set_status(run["id"], "completed")
    resp = client.post(f"/runs/{run['id']}/import")
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_approval_is_refused_when_the_review_says_needs_revision(
    client, tmp_path, monkeypatch
):
    version = _imported_version(
        client, tmp_path, monkeypatch, verdict="Needs revision before submit"
    )

    gate = client.get(f"/resume-versions/{version['id']}/quality-gate").json()
    assert gate["available"] is True
    assert gate["blocking"] is True
    assert gate["verdict"] == "Needs revision before submit"

    refused = client.post(f"/resume-versions/{version['id']}/approve")
    assert refused.status_code == 409, refused.text
    detail = refused.json()["detail"]
    assert detail["error"] == "quality_gate"
    assert "Needs revision before submit" in detail["message"]
    assert client.get(f"/resume-versions/{version['id']}").json()["approved_at"] is None

    forced = client.post(f"/resume-versions/{version['id']}/approve?override=true")
    assert forced.status_code == 200, forced.text
    assert forced.json()["approved_at"] is not None
    # Approved already: a plain approve is idempotent, not refused.
    assert client.post(f"/resume-versions/{version['id']}/approve").status_code == 200


def test_approval_goes_through_when_the_review_is_positive(client, tmp_path, monkeypatch):
    version = _imported_version(
        client, tmp_path, monkeypatch, verdict="Submit after minor edits"
    )
    resp = client.post(f"/resume-versions/{version['id']}/approve")
    assert resp.status_code == 200, resp.text
    assert resp.json()["approved_at"] is not None


# ---- automatic revision ----


def _runs_for_job(client, job_id: str) -> list[dict]:
    return [r for r in client.get("/runs").json() if r["job_id"] == job_id]


def test_first_draft_with_review_edits_gets_one_revision(
    client, tmp_path, monkeypatch, spawned
):
    from app import run_background

    run = _seed_run(client, tmp_path, monkeypatch)
    (tmp_path / "runtime_prompts" / "resume_revision.md").write_text(
        "# Revision prompt\nRevise the draft.\n", encoding="utf-8"
    )
    _write_outputs(
        Path(run["run_dir"]),
        resume=_resume(groups=8),
        review=_review("Submit after minor edits", "Remove the last summary sentence."),
    )
    _set_status(run["id"], "completed")

    run_background._import(run["id"])

    assert _row(run["id"]).status == "imported"
    runs = _runs_for_job(client, run["job_id"])
    assert len(runs) == 2
    followup = next(r for r in runs if r["id"] != run["id"])
    assert spawned == [followup["id"]]
    feedback = (Path(followup["run_dir"]) / "input" / "revision_feedback.md").read_text(
        encoding="utf-8"
    )
    assert "Remove the last summary sentence." in feedback
    assert "Skills has 8 groups" in feedback
    # The refine chat shows this request as the quality gate's, not the user's.
    origins = [
        f["origin"]
        for f in client.get("/revision-feedbacks").json()
        if f["followup_claude_run_id"] == followup["id"]
    ]
    assert origins == ["quality_gate"]

    # The revision is imported without asking for another one.
    _write_outputs(
        Path(followup["run_dir"]),
        resume=_resume(groups=8),
        review=_review("Submit after minor edits"),
    )
    _set_status(followup["id"], "completed")
    run_background._LIVE.pop(followup["id"], None)
    run_background._import(followup["id"])
    assert _row(followup["id"]).status == "imported"
    assert len(_runs_for_job(client, run["job_id"])) == 2
    assert len(_versions_for(client, followup["id"])) == 1


@pytest.mark.parametrize("verdict", ["Strong submit", "Do not submit yet"])
def test_no_revision_when_there_is_nothing_to_act_on(
    client, tmp_path, monkeypatch, spawned, verdict
):
    from app import run_background

    run = _seed_run(client, tmp_path, monkeypatch)
    _write_outputs(Path(run["run_dir"]), resume=_resume(), review=_review(verdict))
    _set_status(run["id"], "completed")

    run_background._import(run["id"])

    assert _row(run["id"]).status == "imported"
    assert len(_runs_for_job(client, run["job_id"])) == 1
    assert spawned == []


def test_automatic_revision_can_be_switched_off(client, tmp_path, monkeypatch, spawned):
    from app import run_background

    monkeypatch.setenv("JOBAPPLY_AUTO_REVISION", "off")
    run = _seed_run(client, tmp_path, monkeypatch)
    _write_outputs(
        Path(run["run_dir"]),
        resume=_resume(),
        review=_review("Needs revision before submit"),
    )
    _set_status(run["id"], "completed")

    run_background._import(run["id"])

    assert _row(run["id"]).status == "imported"
    assert len(_runs_for_job(client, run["job_id"])) == 1


# ---- empty evidence ----


def test_run_creation_refuses_an_empty_evidence_source(client, tmp_path, monkeypatch):
    run = _seed_run(client, tmp_path, monkeypatch)
    bank = client.post(
        "/evidence-banks",
        json={"name": "Stub bank", "content_markdown": "# Evidence Bank\n\nTODO: fill in\n"},
    )
    assert bank.status_code == 201, bank.text

    resp = client.post(
        "/runs",
        json={
            "job_id": run["job_id"],
            "master_resume_id": run["master_resume_id"],
            "evidence_source_ids": [bank.json()["id"]],
        },
    )
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert detail["error"] == "empty_evidence_source"
    assert detail["sources"] == ["Stub bank"]
    assert len(_runs_for_job(client, run["job_id"])) == 1


def test_long_education_entry_puts_dates_on_their_own_line(tmp_path):
    from docx import Document

    from app.resume_docx_renderer import _add_education_entry

    document = Document()
    _add_education_entry(
        document,
        {
            "institution": "Example Institute of Technology",
            "degree": "PhD Candidate, Chemical Engineering (Machine Learning & Reaction Kinetics)",
            "dates": "2023 – Present (exp. early 2027)",
            "location": "Israel",
        },
    )
    _add_education_entry(
        document,
        {
            "institution": "Example University",
            "degree": "MSc, Chemical Engineering",
            "dates": "2020 – 2022",
            "location": "Israel",
        },
    )
    long_entry, short_entry = document.paragraphs[-2:]
    # The dates move to the next line but stay right-aligned, like the rest.
    assert "\n\t" in long_entry.text
    assert long_entry.text.endswith("2023 – Present (exp. early 2027)  |  Israel")
    assert "\t" in short_entry.text and "\n" not in short_entry.text


def test_a_pull_request_count_blocks():
    from app.quality_gate import _PR_COUNT_RE, check_text_rules

    for text in (
        "reviewed more than 100 pull requests from other contributors",
        "with 100+ pull requests reviewed",
        "106 merged pull requests",
        "more than 100 reviews of others' pull requests",
        "reviewed 120 PRs",
    ):
        assert _PR_COUNT_RE.search(text), text
    for text in (
        "reviewed pull requests from other contributors",
        "since 2023, and review others' pull requests",
        "since 2023 and review others' pull requests",
        "Orchestrated 100,000+ distributed jobs and reviewed others' pull requests",
    ):
        assert not _PR_COUNT_RE.search(text), text
    resume = {"sections": [{"type": "skills", "items": ["reviewed more than 100 pull requests"]}]}
    assert [f.code for f in check_text_rules(resume)] == ["pull_request_count"]


def test_a_bare_score_in_a_bullet_blocks():
    from app.quality_gate import check_text_rules

    def codes(bullet):
        resume = {"sections": [{"type": "experience", "entries": [{"title": "T", "bullets": [bullet]}]}]}
        return [f.code for f in check_text_rules(resume)]

    assert codes("On a blind test set, accepted 52 of 77 with no DFT calculation.") == ["bare_ratio"]
    assert codes("Passed 52/77 reactions.") == ["bare_ratio"]
    assert codes("On a set of 77 reactions, accepted 52 with no confirmed failures.") == ["bare_ratio"]
    assert codes("No failures (failure rate ≤ 6.05% at 95% confidence).") == ["bare_ratio"]
    assert codes("Cut the work from a median of 16 guesses and 19 DFT jobs to one.") == ["bare_ratio"]
    assert codes("Cut the work from a typical 16 attempts and 19 expensive calculations to one of each.") == []
    assert codes("About two thirds of 77 published reactions needed no further calculation.") == []
    assert codes("Worked there from 02/2017 to 08/2020 on 24/7 systems.") == []
