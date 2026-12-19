"""Fixed resume facts: the header and the education section.

A tailored resume's experience and skills are written for the job. Its
header (name, contact line, the line under it) and its education section are
not: they are the same on every resume, and a model that rewrites them can
only get them wrong. They are kept in ``resume`` in the application profile
file and written over whatever the model produced, before the DOCX is
rendered::

    "resume": {
      "header": {"name": "...", "contact_items": ["..."], "subtitle": "..."},
      "education": [
        {"institution": "...", "degree": "...", "dates": "...", "location": "..."}
      ]
    }

Either key may be left out; what is absent is left as the model wrote it.
``JOBAPPLY_RESUME_FACTS=off`` turns the step off (the test suite sets it, so
no test reads the real profile).
"""

from __future__ import annotations

import copy
import os
from typing import Any, Optional


_HEADER_KEYS = ("name", "contact_items", "subtitle")
_EDUCATION_KEYS = ("institution", "degree", "dates", "location")
# Where a missing education section goes: after the last of these.
_BEFORE_EDUCATION = ("summary", "skills", "experience", "projects")


def _header(raw: Any) -> Optional[dict[str, Any]]:
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"].strip():
        return None
    header: dict[str, Any] = {"name": raw["name"].strip()}
    items = raw.get("contact_items")
    if isinstance(items, list):
        header["contact_items"] = [i.strip() for i in items if isinstance(i, str) and i.strip()]
    if isinstance(raw.get("subtitle"), str) and raw["subtitle"].strip():
        header["subtitle"] = raw["subtitle"].strip()
    return header


def _education(raw: Any) -> Optional[list[dict[str, str]]]:
    if not isinstance(raw, list):
        return None
    entries = []
    for number, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            continue
        entry = {k: item[k].strip() for k in _EDUCATION_KEYS if isinstance(item.get(k), str) and item[k].strip()}
        if entry.get("institution") and entry.get("degree"):
            entries.append({"id": f"edu_{number:03d}", **entry})
    return entries or None


def load_resume_facts(profile: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """``{"header"?: ..., "education"?: ...}`` from the profile; ``{}`` if none."""
    if profile is None:
        if os.environ.get("JOBAPPLY_RESUME_FACTS", "").strip().lower() in ("0", "off", "false"):
            return {}
        # Imported here: that module imports the run directory, which
        # imports this one.
        from . import application_form as forms

        try:
            profile = forms.load_profile()
        except forms.ApplicationFormError:
            return {}
    raw = profile.get("resume") if isinstance(profile, dict) else None
    if not isinstance(raw, dict):
        return {}
    facts: dict[str, Any] = {}
    header = _header(raw.get("header"))
    if header:
        facts["header"] = header
    education = _education(raw.get("education"))
    if education:
        facts["education"] = education
    return facts


def apply_resume_facts(payload: dict[str, Any], facts: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Write the fixed facts over ``payload``; returns it and what changed.

    ``payload`` is a structured resume (see ``resume_docx_renderer``). It is
    not modified; a changed copy is returned.
    """
    if not facts or not isinstance(payload, dict):
        return payload, []
    result = copy.deepcopy(payload)
    changes: list[str] = []

    header = facts.get("header")
    if header:
        current = result.get("header") if isinstance(result.get("header"), dict) else {}
        fixed = {k: v for k, v in current.items() if k not in _HEADER_KEYS}
        fixed.update(header)
        if fixed != current:
            changes.append("header")
        result["header"] = fixed

    education = facts.get("education")
    sections = result.get("sections")
    if education and isinstance(sections, list):
        found = [s for s in sections if isinstance(s, dict) and s.get("type") == "education"]
        if found:
            section = found[0]
            if section.get("entries") != education:
                changes.append("education")
            section["entries"] = copy.deepcopy(education)
            # One education section: a second would repeat the same entries.
            for extra in found[1:]:
                sections.remove(extra)
                changes.append("education (duplicate section removed)")
        else:
            last = max(
                (i for i, s in enumerate(sections) if isinstance(s, dict) and s.get("type") in _BEFORE_EDUCATION),
                default=len(sections) - 1,
            )
            sections.insert(
                last + 1,
                {
                    "id": "sec_education",
                    "type": "education",
                    "heading": "EDUCATION",
                    "entries": copy.deepcopy(education),
                },
            )
            changes.append("education (section added)")
    return result, changes


FIXED_FACTS_FILENAME = "resume_fixed_facts.json"


def facts_as_text(facts: dict[str, Any]) -> str:
    """The fixed facts as a few plain lines, for a reader that gets no JSON.

    The resume content file leaves the header and education out, so a reader
    of that file alone (fit scoring) would not know the candidate's degrees.
    """
    lines: list[str] = []
    header = facts.get("header") or {}
    if header.get("subtitle"):
        lines.append(header["subtitle"])
    education = facts.get("education") or []
    if education:
        lines.append("EDUCATION")
        for entry in education:
            detail = "  |  ".join(v for v in (entry.get("dates"), entry.get("location")) if v)
            lines.append(f"- {entry['institution']} – {entry['degree']}" + (f" ({detail})" if detail else ""))
    return "\n".join(lines)
