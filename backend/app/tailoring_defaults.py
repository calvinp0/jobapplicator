"""What a tailoring run uses when the caller names only the job.

One resume content file and every evidence file: there is nothing to choose.

The content file is the pool of approved resume wording the tailoring picks
from. It lives with the master resumes and is found by name
(``resume_content.md`` or ``.docx``); a folder holding a single usable resume
of any name works the same way. Evidence is every file the evidence listing
finds outside that folder, less the ones that are empty or hold only a TODO.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from .evidence_source_discovery import (
    list_filesystem_evidence_sources,
    load_filesystem_evidence_text,
)
from .master_resume_discovery import (
    FilesystemMasterResume,
    default_master_resumes_root,
    list_filesystem_master_resumes,
)
from .quality_gate import is_placeholder_text

CONTENT_FILE_STEM = "resume_content"
# A master resume file shorter than this is a placeholder of a line or two.
MIN_RESUME_BYTES = 400


def has_content(path: Path) -> bool:
    """False for a missing file or a placeholder holding a line or two."""
    try:
        return path.stat().st_size > MIN_RESUME_BYTES
    except OSError:
        return False


def usable_master_resumes() -> list[FilesystemMasterResume]:
    return [m for m in list_filesystem_master_resumes() if has_content(m.absolute_path)]


def default_master_resume() -> Optional[FilesystemMasterResume]:
    """The resume content file; ``None`` when there is none or no single one."""
    usable = usable_master_resumes()
    for record in usable:
        if record.absolute_path.stem.lower() == CONTENT_FILE_STEM:
            return record
    return usable[0] if len(usable) == 1 else None


def default_evidence_source_ids() -> list[str]:
    """Every evidence file with content, outside the master resumes folder."""
    masters_root = default_master_resumes_root().resolve()
    ids: list[str] = []
    for source in list_filesystem_evidence_sources():
        if masters_root in source.absolute_path.resolve().parents:
            continue
        if source.source_format != "docx":
            try:
                if is_placeholder_text(load_filesystem_evidence_text(source)):
                    continue
            except Exception:  # unreadable: leave it out, the run still has the rest
                continue
        ids.append(source.id)
    return ids
