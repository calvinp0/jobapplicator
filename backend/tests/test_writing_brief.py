"""The "before writing" step: tone, language and notes staged for a first draft."""

from __future__ import annotations

from app.run_directory import WritingBriefInput, create_run_directory, render_writing_brief
from tests.test_run_directory import _make_objects, fixture_layout  # noqa: F401


def _create(fixture_layout, brief):  # noqa: F811
    job, resume, evidence = _make_objects()
    return create_run_directory(
        job=job,
        master_resume=resume,
        evidence_bank=evidence,
        candidate_context_root=fixture_layout["candidate_root"],
        runs_root=fixture_layout["runs_root"],
        runtime_prompts_root=fixture_layout["prompts_root"],
        writing_brief=brief,
    )


def test_a_brief_is_staged_and_counted_in_the_input_hash(fixture_layout):  # noqa: F811
    with_brief = _create(
        fixture_layout,
        WritingBriefInput(tone="warm", language="Hebrew", notes="Lead with the ML platform work."),
    )
    text = (with_brief.run_dir / "input" / "writing_brief.md").read_text()
    assert "**Tone:** warm." in text
    assert "write the resume in Hebrew" in text
    assert "Lead with the ML platform work." in text
    assert "Nothing here is evidence" in text

    without = _create(fixture_layout, None)
    assert not (without.run_dir / "input" / "writing_brief.md").exists()
    assert with_brief.input_hash != without.input_hash


def test_an_empty_brief_stages_nothing(fixture_layout):  # noqa: F811
    info = _create(fixture_layout, WritingBriefInput(language="  ", notes=""))
    assert not (info.run_dir / "input" / "writing_brief.md").exists()


def test_render_skips_what_was_not_chosen():
    text = render_writing_brief(WritingBriefInput(notes="Keep it to one page."))
    assert "Tone" not in text and "Language" not in text
    assert text.rstrip().endswith("Keep it to one page.")


def test_the_route_rejects_an_unknown_tone(client):
    job = client.post(
        "/jobs",
        json={"source_platform": "linkedin", "company": "Acme", "title": "Engineer", "description_text": "x"},
    ).json()
    response = client.post(
        "/runs", json={"job_id": job["id"], "writing_brief": {"tone": "sarcastic"}}
    )
    assert response.status_code == 422
