"""Unit tests for the resume suggestions module + prompt contract (task 113).

Covers schema validation (accept valid / reject missing-required), the
accepted-suggestion apply logic that rebuilds a renderable working resume,
evidence + ATS-keyword preservation, and the tailoring/revision prompt
requirements for ``output/resume_suggestions.json``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.resume_suggestions import (
    SuggestionError,
    apply_review,
    find_suggestion,
    index_resume_section_ids,
    validate_section_references,
    validate_suggestions_payload,
)


REPO_ROOT = Path(__file__).resolve().parents[2]


def _valid_suggestion(**overrides):
    base = {
        "id": "sug_001",
        "section_id": "professional_summary",
        "section_heading": "PROFESSIONAL SUMMARY",
        "operation": "replace_section_text",
        "current_text": "Old summary.",
        "suggested_text": "New summary emphasizing distributed systems.",
        "reason": "Aligns the summary with the target role.",
        "evidence_refs": [
            {"source": "vtrace evidence", "quote": "Built a code intelligence engine."}
        ],
        "ats_keywords": ["distributed systems", "developer tooling"],
        "confidence": 0.86,
        "risk": "low",
        "status": "pending",
    }
    base.update(overrides)
    return base


def _doc(*suggestions):
    return {
        "target_company": "Amazon",
        "target_job_title": "SDE",
        "suggestions": list(suggestions),
    }


# ---- Schema validation -----------------------------------------------------


def test_validate_accepts_valid_suggestions():
    doc = validate_suggestions_payload(_doc(_valid_suggestion()))
    assert doc["target_company"] == "Amazon"
    assert len(doc["suggestions"]) == 1
    sug = doc["suggestions"][0]
    assert sug["operation"] == "replace_section_text"
    assert sug["status"] == "pending"
    assert sug["confidence"] == 0.86
    assert sug["risk"] == "low"


def test_validate_defaults_status_and_risk_when_omitted():
    sug = _valid_suggestion()
    sug.pop("status")
    sug.pop("risk")
    sug.pop("confidence")
    doc = validate_suggestions_payload(_doc(sug))
    assert doc["suggestions"][0]["status"] == "pending"
    assert doc["suggestions"][0]["risk"] == "medium"
    assert doc["suggestions"][0]["confidence"] is None


@pytest.mark.parametrize("missing", ["id", "section_id", "operation", "reason"])
def test_validate_rejects_missing_required_field(missing):
    sug = _valid_suggestion()
    sug.pop(missing)
    with pytest.raises(SuggestionError) as exc:
        validate_suggestions_payload(_doc(sug))
    assert missing in str(exc.value)


def test_validate_rejects_unknown_operation():
    with pytest.raises(SuggestionError, match="operation"):
        validate_suggestions_payload(_doc(_valid_suggestion(operation="nuke_resume")))


def test_validate_rejects_out_of_range_confidence():
    with pytest.raises(SuggestionError, match="between 0 and 1"):
        validate_suggestions_payload(_doc(_valid_suggestion(confidence=1.5)))


def test_validate_accepts_categorical_confidence():
    doc = validate_suggestions_payload(
        _doc(_valid_suggestion(confidence="High"))
    )
    # Normalized to lowercase level.
    assert doc["suggestions"][0]["confidence"] == "high"


def test_validate_rejects_unknown_confidence_level():
    with pytest.raises(SuggestionError, match="high"):
        validate_suggestions_payload(
            _doc(_valid_suggestion(confidence="very-sure"))
        )


def test_validate_captures_entry_id_and_bullet_index():
    sug = _valid_suggestion(
        section_id="sec_experience",
        entry_id="exp_001",
        bullet_index=2,
        operation="rewrite_bullet",
    )
    doc = validate_suggestions_payload(_doc(sug))
    out = doc["suggestions"][0]
    assert out["entry_id"] == "exp_001"
    assert out["bullet_index"] == 2


def test_validate_rejects_negative_bullet_index():
    with pytest.raises(SuggestionError, match="bullet_index"):
        validate_suggestions_payload(
            _doc(_valid_suggestion(bullet_index=-1))
        )


def test_validate_rejects_duplicate_ids():
    with pytest.raises(SuggestionError, match="duplicate"):
        validate_suggestions_payload(
            _doc(_valid_suggestion(), _valid_suggestion())
        )


def test_validate_rejects_non_object_root():
    with pytest.raises(SuggestionError):
        validate_suggestions_payload([])


def test_evidence_refs_and_ats_keywords_preserved():
    doc = validate_suggestions_payload(_doc(_valid_suggestion()))
    sug = doc["suggestions"][0]
    assert sug["evidence_refs"] == [
        {"source": "vtrace evidence", "quote": "Built a code intelligence engine."}
    ]
    assert sug["ats_keywords"] == ["distributed systems", "developer tooling"]


# ---- find_suggestion -------------------------------------------------------


def test_find_suggestion_by_id():
    doc = _doc(_valid_suggestion(id="a"), _valid_suggestion(id="b"))
    assert find_suggestion(doc, "b")["id"] == "b"
    assert find_suggestion(doc, "missing") is None


# ---- section_id cross-validation -------------------------------------------


def _resume_with_ids():
    return {
        "header": {"name": "Test Candidate"},
        "sections": [
            {"id": "sec_summary", "type": "summary", "paragraphs": ["..."]},
            {
                "id": "sec_experience",
                "type": "experience",
                "entries": [
                    {"id": "exp_001", "title": "Engineer", "bullets": ["..."]}
                ],
            },
        ],
    }


def test_index_resume_section_ids():
    index = index_resume_section_ids(_resume_with_ids())
    assert index == {"sec_summary": set(), "sec_experience": {"exp_001"}}


def test_validate_section_references_accepts_known_ids():
    doc = _doc(
        _valid_suggestion(id="s1", section_id="sec_summary"),
        _valid_suggestion(
            id="s2",
            section_id="sec_experience",
            entry_id="exp_001",
            operation="rewrite_bullet",
            bullet_index=0,
        ),
    )
    # Does not raise.
    validate_section_references(
        validate_suggestions_payload(doc), _resume_with_ids()
    )


def test_validate_section_references_rejects_unknown_section_id():
    doc = validate_suggestions_payload(
        _doc(_valid_suggestion(section_id="sec_nope"))
    )
    with pytest.raises(SuggestionError, match="unknown section_id"):
        validate_section_references(doc, _resume_with_ids())


def test_validate_section_references_rejects_unknown_entry_id():
    doc = validate_suggestions_payload(
        _doc(
            _valid_suggestion(
                section_id="sec_experience",
                entry_id="exp_999",
                operation="rewrite_bullet",
            )
        )
    )
    with pytest.raises(SuggestionError, match="unknown entry_id"):
        validate_section_references(doc, _resume_with_ids())


def test_validate_section_references_noop_without_declared_ids():
    # Legacy resume JSON has no ids -> strict check is skipped.
    legacy = {
        "header": {"name": "X"},
        "sections": [{"type": "summary", "paragraphs": ["..."]}],
    }
    doc = validate_suggestions_payload(
        _doc(_valid_suggestion(section_id="professional_summary"))
    )
    validate_section_references(doc, legacy)  # does not raise


# ---- apply_review ----------------------------------------------------------
# The draft's tailored_resume.json already holds every suggestion, so the
# review undoes what you reject and leaves the rest.


def _draft():
    """A draft with every suggestion below already in it."""
    return {
        "header": {"name": "Test Candidate", "contact_items": []},
        "sections": [
            {"id": "sec_summary", "type": "summary", "heading": "PROFESSIONAL SUMMARY",
             "paragraphs": ["New summary emphasizing distributed systems."]},
            {"id": "sec_skills", "type": "skills", "heading": "SKILLS",
             "groups": [{"label": "Languages", "items": ["Python", "Rust"]}]},
            {"id": "sec_experience", "type": "experience", "heading": "EXPERIENCE", "entries": [
                {"id": "exp_acme", "title": "Engineer", "organization": "Acme",
                 "bullets": ["Shipped a measurable thing.", "Added a brand new bullet."]},
                {"id": "exp_beta", "title": "Analyst", "organization": "Beta",
                 "bullets": ["Wrote reports."]},
            ]},
            {"id": "sec_projects", "type": "experience", "heading": "PROJECTS", "entries": [
                {"id": "proj_vtrace", "title": "VTrace", "bullets": ["Built a code index."]},
                {"id": "proj_tckdb", "title": "TCKDB", "bullets": ["Built a database."]},
            ]},
        ],
        "metadata": {},
    }


def _sugs(status):
    return [
        _valid_suggestion(id="s1", section_id="sec_summary", status=status),
        _valid_suggestion(id="s2", section_id="sec_experience", entry_id="exp_acme",
                          operation="rewrite_bullet", current_text="Did a thing.",
                          suggested_text="Shipped a measurable thing.", status=status),
        _valid_suggestion(id="s3", section_id="sec_experience", entry_id="exp_acme",
                          operation="insert_bullet", current_text="",
                          suggested_text="Added a brand new bullet.", status=status),
        _valid_suggestion(id="s4", section_id="sec_skills", operation="add_skill",
                          current_text="", suggested_text="Rust", status=status),
        _valid_suggestion(id="s5", section_id="sec_experience", entry_id="exp_beta",
                          operation="delete_bullet", current_text="Ran meetings.",
                          suggested_text="", bullet_index=0, status=status),
    ]


@pytest.mark.parametrize("status", ["accepted", "pending"])
def test_accepted_and_pending_suggestions_stay_as_drafted(status):
    draft = _draft()
    assert apply_review(draft, _sugs(status)) == draft


def test_rejected_suggestions_are_undone_in_their_own_entry():
    draft = _draft()
    working = apply_review(draft, _sugs("rejected"))
    summary, skills, experience, _ = working["sections"]
    assert summary["paragraphs"] == ["Old summary."]
    assert skills["groups"][0]["items"] == ["Python"]
    acme, beta = experience["entries"]
    assert acme["bullets"] == ["Did a thing."]
    assert beta["bullets"] == ["Ran meetings.", "Wrote reports."]
    # The draft itself is not changed.
    assert draft["sections"][0]["paragraphs"] == ["New summary emphasizing distributed systems."]


def test_applying_twice_gives_the_same_resume():
    once = apply_review(_draft(), _sugs("rejected"))
    assert apply_review(_draft(), _sugs("rejected")) == once
    # Accepting never adds a second copy of a bullet.
    acme = apply_review(_draft(), _sugs("accepted"))["sections"][2]["entries"][0]
    assert acme["bullets"].count("Added a brand new bullet.") == 1


def test_a_removed_entry_is_left_out():
    working = apply_review(_draft(), [], [{"section_id": "sec_projects", "entry_id": "proj_vtrace"}])
    assert [e["id"] for e in working["sections"][3]["entries"]] == ["proj_tckdb"]


def test_a_suggestion_that_cannot_be_found_is_skipped():
    draft = _draft()
    lost = [_valid_suggestion(id="x", section_id="nonexistent_section", status="rejected"),
            _valid_suggestion(id="y", section_id="sec_experience", operation="rewrite_bullet",
                              current_text="a", suggested_text="not in the draft", status="rejected")]
    assert apply_review(draft, lost) == draft


# ---- Prompt contract -------------------------------------------------------


def test_tailoring_prompt_requests_resume_suggestions():
    body = (REPO_ROOT / "runtime_prompts" / "resume_tailoring.md").read_text(
        encoding="utf-8"
    )
    assert "output/resume_suggestions.json" in body
    assert "Structured Resume Suggestions" in body
    # The reviewable-suggestion fields are spelled out.
    for token in ("operation", "evidence_refs", "confidence", "risk"):
        assert token in body


def test_tailoring_prompt_discourages_unsupported_claims():
    body = (REPO_ROOT / "runtime_prompts" / "resume_tailoring.md").read_text(
        encoding="utf-8"
    )
    assert "Do not suggest unsupported claims." in body
    assert "user-provided evidence" in body
    # No single suggestion should rewrite the entire resume.
    assert "rewrites the whole resume" in body


def test_revision_prompt_requests_resume_suggestions():
    body = (REPO_ROOT / "runtime_prompts" / "resume_revision.md").read_text(
        encoding="utf-8"
    )
    assert "output/resume_suggestions.json" in body
