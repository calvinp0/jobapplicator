"""The page target: one page or two, shared by the prompt and the quality gate."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.length_budget import (
    LENGTH_BUDGET_FILENAME,
    budget_for,
    read_run_page_target,
    render_budget_file,
)
from app.quality_gate import check_length, evaluate, evaluate_run


def _resume(entries: int, bullets: int, words: int = 18) -> dict:
    bullet = " ".join(["delivered"] * words)
    return {
        "header": {"name": "Test Candidate", "contact_items": ["a@b.c"]},
        "sections": [
            {"type": "summary", "heading": "SUMMARY", "paragraphs": ["Builds software."]},
            {
                "type": "experience",
                "heading": "EXPERIENCE",
                "entries": [
                    {"title": f"Role {i}", "organization": "Org", "bullets": [bullet] * bullets}
                    for i in range(entries)
                ],
            },
        ],
    }


def test_the_settings_default_is_one_page_and_can_be_changed(client):
    assert client.get("/settings/resume-length").json() == {"default_pages": 1}
    resp = client.put("/settings/resume-length", json={"default_pages": 2})
    assert resp.status_code == 200
    assert client.get("/settings/resume-length").json() == {"default_pages": 2}
    assert client.put("/settings/resume-length", json={"default_pages": 3}).status_code == 422


def test_a_run_without_the_budget_file_was_written_for_two_pages(tmp_path: Path):
    assert read_run_page_target(tmp_path) == 2
    (tmp_path / "input").mkdir()
    (tmp_path / "input" / LENGTH_BUDGET_FILENAME).write_text(render_budget_file(1))
    assert read_run_page_target(tmp_path) == 1


def test_a_page_and_a_half_passes_two_pages_and_blocks_one():
    resume = _resume(entries=6, bullets=5)
    pages, two = check_length(resume, budget_for(2))
    assert 1.1 < pages < 2.0
    assert not [f for f in two if f.code in ("over_page_limit", "near_page_limit")]
    _, one = check_length(resume, budget_for(1))
    blocking = [f for f in one if f.code == "over_page_limit"]
    assert [f.severity for f in blocking] == ["block"]
    assert "one page" in blocking[0].message
    # The one-page budget is also tighter on entries and bullets.
    codes = {f.code for f in one}
    assert {"too_many_entries", "too_many_bullets"} <= codes


def test_a_measured_two_page_file_blocks_only_under_a_one_page_budget():
    assert not evaluate(_resume(1, 2), measured_pages=2, budget=budget_for(2)).blocking
    report = evaluate(_resume(1, 2), measured_pages=2, budget=budget_for(1))
    assert [f.code for f in report.findings] == ["over_page_limit"]
    assert "the limit is one page" in report.findings[0].message


def test_evaluate_run_reads_the_runs_own_budget(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("JOBAPPLY_MEASURE_PAGES", "off")
    (tmp_path / "input").mkdir()
    (tmp_path / "output").mkdir()
    (tmp_path / "output" / "tailored_resume.json").write_text(json.dumps(_resume(6, 5)))
    assert not any(f.code == "over_page_limit" for f in evaluate_run(tmp_path).findings)
    (tmp_path / "input" / LENGTH_BUDGET_FILENAME).write_text(render_budget_file(1))
    assert any(f.code == "over_page_limit" for f in evaluate_run(tmp_path).findings)


@pytest.mark.parametrize("pages", [1, 2])
def test_the_budget_file_holds_the_numbers_the_prompt_names(pages: int):
    data = json.loads(render_budget_file(pages))
    prompt = (Path(__file__).resolve().parents[2] / "runtime_prompts" / "resume_tailoring.md").read_text()
    assert data["max_pages"] == pages
    for key in (
        "max_pages",
        "summary_max_lines",
        "summary_max_words",
        "top_role_bullets",
        "other_role_bullets",
        "bullet_max_words",
        "skill_groups_max",
        "entries_max",
    ):
        assert f"`{key}`" in prompt, key
