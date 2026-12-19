"""The header and education of a resume come from the profile, not the model."""

from __future__ import annotations

import json
from pathlib import Path

from app import claude_worker
from app.resume_facts import apply_resume_facts, load_resume_facts

PROFILE = {
    "resume": {
        "header": {
            "name": " Sam Example ",
            "contact_items": ["sam@example.com", "", "City, Country"],
            "subtitle": "Eligible to work in Country",
        },
        "education": [
            {"institution": "First University", "degree": "PhD, Physics, GPA 92/100", "dates": "2023 – Present", "location": "Country"},
            {"institution": "Second University", "degree": "BSc, Physics", "dates": "2012 – 2016"},
            {"institution": "No degree given"},
            "nonsense",
        ],
    }
}


def resume(**over) -> dict:
    base = {
        "header": {"name": "S. Example", "contact_items": ["old@example.com"], "subtitle": "Invented line", "extra": 1},
        "sections": [
            {"id": "sec_summary", "type": "summary", "heading": "SUMMARY", "paragraphs": ["x"]},
            {"id": "sec_experience", "type": "experience", "heading": "EXPERIENCE", "entries": []},
            {
                "id": "sec_edu",
                "type": "education",
                "heading": "EDUCATION & TRAINING",
                "entries": [{"id": "e1", "institution": "First University", "degree": "PhD"}],
            },
            {"id": "sec_pubs", "type": "publications", "heading": "PUBLICATIONS", "items": ["y"]},
        ],
    }
    base.update(over)
    return base


def test_facts_are_read_and_cleaned():
    facts = load_resume_facts(PROFILE)
    assert facts["header"] == {
        "name": "Sam Example",
        "contact_items": ["sam@example.com", "City, Country"],
        "subtitle": "Eligible to work in Country",
    }
    assert [e["id"] for e in facts["education"]] == ["edu_001", "edu_002"]
    assert "location" not in facts["education"][1]
    assert load_resume_facts({}) == {} and load_resume_facts({"resume": "x"}) == {}
    assert load_resume_facts({"resume": {"header": {"name": " "}, "education": []}}) == {}


def test_header_and_education_are_written_over_the_models():
    facts = load_resume_facts(PROFILE)
    original = resume()
    fixed, changes = apply_resume_facts(original, facts)
    assert changes == ["header", "education"]
    assert fixed["header"]["name"] == "Sam Example" and fixed["header"]["extra"] == 1
    assert fixed["header"]["subtitle"] == "Eligible to work in Country"
    education = fixed["sections"][2]
    # The section keeps its place, id and heading; its entries are the profile's.
    assert (education["id"], education["heading"]) == ("sec_edu", "EDUCATION & TRAINING")
    assert [e["degree"] for e in education["entries"]] == ["PhD, Physics, GPA 92/100", "BSc, Physics"]
    assert original["header"]["name"] == "S. Example"  # the input is not modified
    assert apply_resume_facts(fixed, facts) == (fixed, [])
    assert apply_resume_facts(original, {}) == (original, [])


def test_a_dropped_education_section_is_put_back_and_a_second_one_removed():
    facts = load_resume_facts(PROFILE)
    without = resume()
    del without["sections"][2]
    fixed, changes = apply_resume_facts(without, facts)
    assert changes == ["header", "education (section added)"]
    assert [s["type"] for s in fixed["sections"]] == ["summary", "experience", "education", "publications"]

    twice = resume()
    twice["sections"].append({"id": "sec_edu2", "type": "education", "heading": "MORE", "entries": []})
    fixed, changes = apply_resume_facts(twice, facts)
    assert [s["type"] for s in fixed["sections"]].count("education") == 1
    assert "education (duplicate section removed)" in changes


def test_only_the_parts_the_profile_gives_are_fixed():
    facts = load_resume_facts({"resume": {"education": PROFILE["resume"]["education"]}})
    fixed, changes = apply_resume_facts(resume(), facts)
    assert changes == ["education"] and fixed["header"]["name"] == "S. Example"


def test_the_worker_rewrites_the_json_before_rendering(tmp_path: Path, monkeypatch):
    context = tmp_path / "context"
    context.mkdir()
    (context / "application_profile.json").write_text(json.dumps(PROFILE), encoding="utf-8")
    monkeypatch.setenv("JOBAPPLY_CANDIDATE_CONTEXT_ROOT", str(context))
    monkeypatch.setenv("JOBAPPLY_RESUME_FACTS", "on")
    json_path = tmp_path / "tailored_resume.json"
    json_path.write_text(json.dumps(resume()), encoding="utf-8")
    log = tmp_path / "run.log"

    claude_worker._apply_fixed_facts(json_path, log)
    written = json.loads(json_path.read_text(encoding="utf-8"))
    assert written["header"]["name"] == "Sam Example"
    assert written["sections"][2]["entries"][0]["degree"] == "PhD, Physics, GPA 92/100"
    assert "fixed facts written from the profile: header, education" in log.read_text(encoding="utf-8")

    # Off (as in the rest of the suite), or with a file that is not JSON: untouched.
    monkeypatch.setenv("JOBAPPLY_RESUME_FACTS", "off")
    json_path.write_text(json.dumps(resume()), encoding="utf-8")
    claude_worker._apply_fixed_facts(json_path, log)
    assert json.loads(json_path.read_text(encoding="utf-8"))["header"]["name"] == "S. Example"
    monkeypatch.setenv("JOBAPPLY_RESUME_FACTS", "on")
    json_path.write_text("not json", encoding="utf-8")
    claude_worker._apply_fixed_facts(json_path, log)
    assert json_path.read_text(encoding="utf-8") == "not json"


def test_facts_as_text_gives_the_degrees_to_a_reader_of_the_content_file():
    from app.resume_facts import facts_as_text

    text = facts_as_text(load_resume_facts(PROFILE))
    assert text.splitlines()[0] == "Eligible to work in Country"
    assert "- First University – PhD, Physics, GPA 92/100 (2023 – Present  |  Country)" in text
    assert "- Second University – BSc, Physics (2012 – 2016)" in text
    assert facts_as_text({}) == ""
