"""Structured resume suggestions (task 113).

The tailoring run now produces ``output/resume_suggestions.json`` alongside
``output/tailored_resume.json``. Where the tailored JSON is the *finalized*
structured resume (source of truth for the deterministic DOCX renderer),
the suggestions file is a list of section-level, reviewable edits that the
user can accept / reject / revise before the resume state is rebuilt.

This module owns three concerns:

* validation of the suggestions document shape (mirrors the permissive-on-
  optionals / strict-on-structure style of ``resume_docx_renderer``),
* the per-suggestion review status vocabulary,
* building the "working resume" from a draft's tailored-resume JSON, which
  already holds every suggestion: :func:`apply_review` undoes the rejected
  ones and leaves out the entries you removed. Its output is the schema the
  renderer consumes, so an applied state stays renderable.

Schema (see ``docs/contracts/claude_run_directory.md`` for the full spec):

```json
{
  "target_company": "Amazon",
  "target_job_title": "Software Development Engineer",
  "suggestions": [
    {
      "id": "sug_001",
      "section_id": "sec_summary",
      "entry_id": null,
      "bullet_index": null,
      "section_heading": "PROFESSIONAL SUMMARY",
      "operation": "replace_section_text",
      "current_text": "...",
      "suggested_text": "...",
      "reason": "Why this improves the resume.",
      "evidence_refs": [{"source": "input/evidence_sources/003.md", "quote": "..."}],
      "ats_keywords": ["agentic AI", "distributed systems"],
      "confidence": "high",
      "risk": "low",
      "status": "pending"
    }
  ]
}
```

``section_id`` references a section ``id`` in ``tailored_resume.json``;
``validate_section_references`` cross-checks it (and ``entry_id``) against
the resume's declared ids. ``confidence`` is one of ``high``/``medium``/
``low`` (a legacy numeric value in ``[0, 1]`` is still accepted).

Only ``id``, ``section_id``, ``operation`` and ``reason`` are strictly
required per suggestion; every other field is optional and defaults to a
sensible empty value so a sparse-but-honest suggestion still validates.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Iterable, Optional


RESUME_SUGGESTIONS_FILENAME = "resume_suggestions.json"

# Operations the tailoring prompt may emit. The first four are the ones the
# apply step rebuilds the working resume from; the rest are accepted and
# round-tripped through review but are not yet wired into apply (kept in the
# vocabulary so the prompt + UI can use them and a later task fills in apply).
SUPPORTED_OPERATIONS = (
    "replace_section_text",
    "rewrite_bullet",
    "insert_bullet",
    "delete_bullet",
    "reorder_bullets",
    "add_skill",
    "remove_skill",
    "rewrite_entry",
)
# Operations :func:`apply_review` can undo when you reject them. The draft's
# ``tailored_resume.json`` already holds every suggestion; rejecting one of
# these restores its ``current_text``. ``rewrite_entry`` and
# ``reorder_bullets`` cannot be undone from their text and stay applied.
APPLIED_OPERATIONS = (
    "replace_section_text",
    "rewrite_bullet",
    "insert_bullet",
    "delete_bullet",
    "add_skill",
    "remove_skill",
)

# Per-suggestion review lifecycle. ``pending`` is the import-time default;
# the accept/reject/revise endpoints move a suggestion to a terminal-ish
# state. ``revised`` means the user asked for a revision instruction to be
# applied on a future revision run — it is not auto-applied here.
SUGGESTION_STATUSES = ("pending", "accepted", "rejected", "revised")

RISK_LEVELS = ("low", "medium", "high")

# Confidence levels in the v2 prompt contract. The validator also accepts a
# legacy numeric confidence in [0, 1] (older drafts / stored ResumeVersion
# documents used a float) so both forms round-trip without a migration.
CONFIDENCE_LEVELS = ("high", "medium", "low")


class SuggestionError(ValueError):
    """Raised when the suggestions JSON is missing or structurally invalid."""


def _require_dict(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SuggestionError(
            f"{where} must be an object, got {type(value).__name__}"
        )
    return value


def _require_list(value: Any, where: str) -> list[Any]:
    if not isinstance(value, list):
        raise SuggestionError(
            f"{where} must be an array, got {type(value).__name__}"
        )
    return value


def _require_nonempty_str(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SuggestionError(f"{where} must be a non-empty string")
    return value


def _optional_str(value: Any, where: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise SuggestionError(f"{where} must be a string, got {type(value).__name__}")
    return value


def _string_list(value: Any, where: str) -> list[str]:
    if value is None:
        return []
    items = _require_list(value, where)
    result: list[str] = []
    for idx, item in enumerate(items):
        if not isinstance(item, str):
            raise SuggestionError(
                f"{where}[{idx}] must be a string, got {type(item).__name__}"
            )
        result.append(item)
    return result


def _evidence_refs(value: Any, where: str) -> list[dict[str, str]]:
    if value is None:
        return []
    items = _require_list(value, where)
    result: list[dict[str, str]] = []
    for idx, ref in enumerate(items):
        rwhere = f"{where}[{idx}]"
        rdict = _require_dict(ref, rwhere)
        result.append(
            {
                "source": _optional_str(rdict.get("source"), f"{rwhere}.source"),
                "quote": _optional_str(rdict.get("quote"), f"{rwhere}.quote"),
            }
        )
    return result


def _confidence(value: Any, where: str):
    """Validate ``confidence`` as a v2 level (high/medium/low) or legacy float.

    Returns the normalized lowercase level string, a float in ``[0, 1]`` for
    legacy numeric input, or ``None`` when omitted.
    """
    if value is None:
        return None
    if isinstance(value, str):
        level = value.strip().lower()
        if level not in CONFIDENCE_LEVELS:
            raise SuggestionError(
                f"{where} {value!r} is not one of {list(CONFIDENCE_LEVELS)} "
                "(or a number between 0 and 1)"
            )
        return level
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SuggestionError(
            f"{where} must be one of {list(CONFIDENCE_LEVELS)} "
            "or a number between 0 and 1"
        )
    num = float(value)
    if not 0.0 <= num <= 1.0:
        raise SuggestionError(f"{where} must be between 0 and 1, got {num}")
    return num


def _bullet_index(value: Any, where: str) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise SuggestionError(f"{where} must be a non-negative integer or null")
    if value < 0:
        raise SuggestionError(f"{where} must be >= 0, got {value}")
    return value


def _risk(value: Any, where: str) -> str:
    if value is None:
        return "medium"
    risk = _require_nonempty_str(value, where).strip().lower()
    if risk not in RISK_LEVELS:
        raise SuggestionError(
            f"{where} {risk!r} is not one of {list(RISK_LEVELS)}"
        )
    return risk


def _status(value: Any, where: str) -> str:
    if value is None:
        return "pending"
    status = _require_nonempty_str(value, where).strip().lower()
    if status not in SUGGESTION_STATUSES:
        raise SuggestionError(
            f"{where} {status!r} is not one of {list(SUGGESTION_STATUSES)}"
        )
    return status


def validate_suggestion(raw: Any, where: str) -> dict[str, Any]:
    """Validate one suggestion and return it normalized to canonical keys."""
    sug = _require_dict(raw, where)
    operation = _require_nonempty_str(sug.get("operation"), f"{where}.operation")
    if operation not in SUPPORTED_OPERATIONS:
        raise SuggestionError(
            f"{where}.operation {operation!r} is not one of {list(SUPPORTED_OPERATIONS)}"
        )
    return {
        "id": _require_nonempty_str(sug.get("id"), f"{where}.id"),
        "section_id": _require_nonempty_str(
            sug.get("section_id"), f"{where}.section_id"
        ),
        # Bullet- and entry-level operations target a specific entry / bullet
        # in the tailored JSON. Optional so section-level suggestions stay
        # sparse; cross-validated against the resume ids by
        # :func:`validate_section_references`.
        "entry_id": _optional_str(sug.get("entry_id"), f"{where}.entry_id"),
        "bullet_index": _bullet_index(
            sug.get("bullet_index"), f"{where}.bullet_index"
        ),
        "section_heading": _optional_str(
            sug.get("section_heading"), f"{where}.section_heading"
        ),
        "operation": operation,
        "current_text": _optional_str(sug.get("current_text"), f"{where}.current_text"),
        "suggested_text": _optional_str(
            sug.get("suggested_text"), f"{where}.suggested_text"
        ),
        "reason": _require_nonempty_str(sug.get("reason"), f"{where}.reason"),
        "evidence_refs": _evidence_refs(
            sug.get("evidence_refs"), f"{where}.evidence_refs"
        ),
        "ats_keywords": _string_list(sug.get("ats_keywords"), f"{where}.ats_keywords"),
        "confidence": _confidence(sug.get("confidence"), f"{where}.confidence"),
        "risk": _risk(sug.get("risk"), f"{where}.risk"),
        "status": _status(sug.get("status"), f"{where}.status"),
        # Free-text instruction captured by the "Ask to revise" action. Not
        # produced by the prompt; populated by the revise endpoint.
        "revision_instruction": _optional_str(
            sug.get("revision_instruction"), f"{where}.revision_instruction"
        ),
    }


def validate_suggestions_payload(data: Any) -> dict[str, Any]:
    """Validate the whole suggestions document and return it normalized.

    Raises :class:`SuggestionError` with a clear, location-tagged message
    when a required field is missing or a field has the wrong type, so the
    worker can fail the run and the operator can see which suggestion was
    malformed.
    """
    obj = _require_dict(data, f"{RESUME_SUGGESTIONS_FILENAME} root")
    raw_suggestions = _require_list(obj.get("suggestions"), "suggestions")
    suggestions = [
        validate_suggestion(item, f"suggestions[{idx}]")
        for idx, item in enumerate(raw_suggestions)
    ]
    seen: set[str] = set()
    for sug in suggestions:
        if sug["id"] in seen:
            raise SuggestionError(f"duplicate suggestion id: {sug['id']!r}")
        seen.add(sug["id"])
    return {
        "target_company": _optional_str(
            obj.get("target_company"), "target_company"
        ),
        "target_job_title": _optional_str(
            obj.get("target_job_title"), "target_job_title"
        ),
        "suggestions": suggestions,
    }


def index_resume_section_ids(resume_payload: Any) -> dict[str, set[str]]:
    """Map each declared section ``id`` to the set of its entry ``id``s.

    Sections / entries that do not declare an ``id`` are skipped, so the
    result is empty for legacy resume JSON that predates the v2 id contract.
    """
    index: dict[str, set[str]] = {}
    if not isinstance(resume_payload, dict):
        return index
    for section in resume_payload.get("sections") or []:
        if not isinstance(section, dict):
            continue
        sid = section.get("id")
        if not isinstance(sid, str) or not sid.strip():
            continue
        entry_ids: set[str] = set()
        for entry in section.get("entries") or []:
            if isinstance(entry, dict):
                eid = entry.get("id")
                if isinstance(eid, str) and eid.strip():
                    entry_ids.add(eid)
        index[sid] = entry_ids
    return index


def validate_section_references(
    suggestions_doc: dict[str, Any], resume_payload: Any
) -> None:
    """Ensure each suggestion's ``section_id`` (and ``entry_id``) is real.

    Each suggestion must point at a section ``id`` that exists in
    ``tailored_resume.json``; entry-targeted operations must also point at an
    entry ``id`` within that section. Enforced only when the resume JSON
    declares section ids (the v2 contract). When no ids are declared (legacy
    JSON), this is a no-op so the fuzzy apply path keeps working.

    Raises :class:`SuggestionError` so the worker can fail the run with a
    clear, location-tagged message.
    """
    index = index_resume_section_ids(resume_payload)
    if not index:
        return
    valid_sections = sorted(index)
    for sug in suggestions_doc.get("suggestions") or []:
        if not isinstance(sug, dict):
            continue
        sid = sug.get("section_id")
        if sid not in index:
            raise SuggestionError(
                f"suggestion {sug.get('id')!r} references unknown section_id "
                f"{sid!r}; known section ids: {valid_sections}"
            )
        eid = sug.get("entry_id")
        if eid:
            if eid not in index[sid]:
                raise SuggestionError(
                    f"suggestion {sug.get('id')!r} references unknown entry_id "
                    f"{eid!r} in section {sid!r}"
                )


def find_suggestion(
    doc: dict[str, Any], suggestion_id: str
) -> Optional[dict[str, Any]]:
    """Return the suggestion with ``id == suggestion_id`` from ``doc``, or None."""
    for sug in doc.get("suggestions") or []:
        if isinstance(sug, dict) and sug.get("id") == suggestion_id:
            return sug
    return None


def load_suggestions_json(path: Path) -> dict[str, Any]:
    """Read and JSON-parse ``path``; raise :class:`SuggestionError` on failure."""
    if not path.is_file():
        raise SuggestionError(
            f"expected output file missing: output/{path.name}"
        )
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:  # pragma: no cover - filesystem failure
        raise SuggestionError(f"failed to read {path.name}: {exc}") from exc
    if not text.strip():
        raise SuggestionError(f"resume suggestions JSON is empty: output/{path.name}")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise SuggestionError(
            f"invalid resume suggestions JSON: {exc.msg} (line {exc.lineno})"
        ) from exc


# ---------------------------------------------------------------------------
# Applying accepted suggestions onto a base resume
# ---------------------------------------------------------------------------


def _slug(text: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in text.strip().lower())


def _section_matches(section: dict[str, Any], section_id: str) -> bool:
    """Decide whether ``section`` is the target of a suggestion's ``section_id``.

    Under the v2 contract sections carry a stable ``id`` (e.g. ``sec_summary``)
    and suggestions reference it exactly. For backward compatibility with
    legacy JSON that keyed sections only by ``type`` (``summary``) and
    ``heading`` (``PROFESSIONAL SUMMARY``), we also accept a match on the type,
    the slugified heading, or either being a substring of the other so the
    prompt and the renderer schema do not have to agree on an exact id
    vocabulary.
    """
    target = _slug(section_id)
    candidates = {
        _slug(str(section.get("id") or "")),
        _slug(str(section.get("type") or "")),
        _slug(str(section.get("heading") or "")),
    }
    candidates.discard("")
    if target in candidates:
        return True
    return any(target in cand or cand in target for cand in candidates)


def _find_section(
    sections: list[dict[str, Any]], section_id: str
) -> Optional[dict[str, Any]]:
    for section in sections:
        if isinstance(section, dict) and _section_matches(section, section_id):
            return section
    return None


def _norm(text: Any) -> str:
    return " ".join(str(text or "").split())


def _target_entries(section: dict[str, Any], entry_id: Any) -> list[dict[str, Any]]:
    """The suggestion's entry when it names one that exists, else every entry."""
    entries = [e for e in section.get("entries") or [] if isinstance(e, dict)]
    named = [e for e in entries if entry_id and e.get("id") == entry_id]
    return named or entries


def _undo_bullet(section: dict[str, Any], entry_id: Any, find: str, replace: Optional[str]) -> bool:
    """Replace (or, with ``replace`` None, remove) the bullet reading ``find``."""
    wanted = _norm(find)
    if not wanted:
        return False
    for entry in _target_entries(section, entry_id):
        bullets = entry.get("bullets")
        if not isinstance(bullets, list):
            continue
        for idx, bullet in enumerate(bullets):
            if _norm(bullet) == wanted:
                if replace is None:
                    del bullets[idx]
                else:
                    bullets[idx] = replace
                return True
    return False


def _restore_bullet(section: dict[str, Any], entry_id: Any, index: Any, text: str) -> bool:
    if not _norm(text):
        return False
    entries = _target_entries(section, entry_id)
    if not entries:
        return False
    bullets = entries[0].setdefault("bullets", [])
    if not isinstance(bullets, list) or any(_norm(b) == _norm(text) for b in bullets):
        return False
    at = index if isinstance(index, int) and not isinstance(index, bool) and 0 <= index <= len(bullets) else len(bullets)
    bullets.insert(at, text)
    return True


def _undo_section_text(section: dict[str, Any], suggested: str, current: str) -> bool:
    for key in ("paragraphs", "items"):
        values = section.get(key)
        if isinstance(values, list):
            for idx, value in enumerate(values):
                if _norm(value) == _norm(suggested) and _norm(suggested):
                    values[idx] = current
                    return True
    return False


def _undo_add_skill(section: dict[str, Any], skill: str) -> bool:
    for group in section.get("groups") or []:
        items = group.get("items") if isinstance(group, dict) else None
        if isinstance(items, list):
            for idx, item in enumerate(items):
                if _norm(item) == _norm(skill) and _norm(skill):
                    del items[idx]
                    return True
    return False


def _undo_remove_skill(section: dict[str, Any], skill: str) -> bool:
    if not _norm(skill):
        return False
    groups = section.get("groups")
    if not isinstance(groups, list):
        groups = section["groups"] = []
    if groups and isinstance(groups[0], dict) and isinstance(groups[0].setdefault("items", []), list):
        if skill not in groups[0]["items"]:
            groups[0]["items"].append(skill)
        return True
    groups.append({"label": "Additional", "items": [skill]})
    return True


def apply_review(
    base_resume: dict[str, Any],
    suggestions: list[dict[str, Any]],
    removed_entries: Iterable[dict[str, Any]] = (),
) -> dict[str, Any]:
    """The resume you would send after your review: a copy of ``base_resume``.

    ``base_resume`` is the draft's ``tailored_resume.json``, which already
    holds every suggestion (the tailoring contract). So accepted and pending
    suggestions stay as they are, and each ``rejected`` one is undone at its
    entry: its ``current_text`` comes back. Entries you removed
    (``{"section_id", "entry_id"}``) are left out. A suggestion whose text
    cannot be found is skipped; the result keeps the renderer schema.
    """
    working = copy.deepcopy(base_resume) if isinstance(base_resume, dict) else {}
    sections = working.get("sections")
    if not isinstance(sections, list):
        return working

    for sug in suggestions:
        if sug.get("status") != "rejected" or sug.get("operation") not in APPLIED_OPERATIONS:
            continue
        section = _find_section(sections, sug.get("section_id", ""))
        if section is None:
            continue
        operation = sug["operation"]
        suggested = sug.get("suggested_text", "") or ""
        current = sug.get("current_text", "") or ""
        entry_id = sug.get("entry_id")
        if operation == "rewrite_bullet":
            _undo_bullet(section, entry_id, suggested, current)
        elif operation == "insert_bullet":
            _undo_bullet(section, entry_id, suggested, None)
        elif operation == "delete_bullet":
            _restore_bullet(section, entry_id, sug.get("bullet_index"), current)
        elif operation == "replace_section_text":
            _undo_section_text(section, suggested, current)
        elif operation == "add_skill":
            _undo_add_skill(section, suggested)
        elif operation == "remove_skill":
            _undo_remove_skill(section, current)

    for removed in removed_entries:
        section = _find_section(sections, (removed or {}).get("section_id", ""))
        entries = section.get("entries") if section is not None else None
        if isinstance(entries, list):
            section["entries"] = [
                e for e in entries if not (isinstance(e, dict) and e.get("id") == removed.get("entry_id"))
            ]
    return working