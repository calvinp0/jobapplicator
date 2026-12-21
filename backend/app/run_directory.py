from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union

from .length_budget import LENGTH_BUDGET_FILENAME, budget_for, render_budget_file
from .resume_facts import FIXED_FACTS_FILENAME, load_resume_facts
from .llm_providers import (
    DEFAULT_PROVIDER_ID,
    WORD_HANDOFF_PROVIDER_ID,
    is_known_provider,
)
from .models import EvidenceBank, Job, JobCapture, MasterResume
from .prompt_harness import (
    PROMPT_ID_RESUME_REVISION,
    PROMPT_ID_RESUME_TAILORING,
    PromptHarnessError,
    get_prompt_definition,
    read_effective,
)

CANDIDATE_CONTEXT_FILES = (
    "candidate_profile.md",
    "project_notes.md",
    "skills_inventory.md",
    "tailoring_preferences.md",
    "resume_dos_and_donts.md",
)

EVIDENCE_SOURCES_DIRNAME = "evidence_sources"
EVIDENCE_SOURCES_INDEX_FILENAME = "evidence_sources_index.md"

EXPECTED_OUTPUTS = (
    "tailored_resume.docx",
    "tailored_resume.md",
    "tailored_resume.json",
    # Task 113: section-level reviewable suggestions are a required output of
    # the tailoring run so the interactive review surface always has material.
    "resume_suggestions.json",
    "change_log.md",
    "claim_audit.md",
    "ats_audit.md",
    # The recruiter/hiring-manager review is a required output of the v2
    # tailoring contract; a missing review fails the run.
    "recruiter_review.md",
)

RUNTIME_PROMPT_FILENAME = "resume_tailoring.md"
REVISION_RUNTIME_PROMPT_FILENAME = "resume_revision.md"
#: On a revision run, the first-draft prompt, which defines the output files'
#: structure (the suggestions schema among them). The revision prompt points
#: here; the model cannot read ``runtime_prompts/`` from inside the run.
FIRST_DRAFT_CONTRACT_FILENAME = "first_draft_contract.md"
PROMPT_SNAPSHOT_FILENAME = "prompt_snapshot.md"
REVISION_FEEDBACK_FILENAME = "revision_feedback.md"
WRITING_BRIEF_FILENAME = "writing_brief.md"

# Tones the "before writing" step offers, and what each asks of the model.
WRITING_TONES = {
    "plain": "Plain and direct: short sentences, concrete verbs, no flourish.",
    "warm": "Warm and personable, still factual: first-person energy where the format allows.",
    "formal": "Formal and measured: complete sentences, conservative word choice.",
}
CURRENT_TAILORED_RESUME_MD_FILENAME = "current_tailored_resume.md"
CURRENT_TAILORED_RESUME_JSON_FILENAME = "current_tailored_resume.json"
CURRENT_TAILORED_RESUME_DOCX_FILENAME = "current_tailored_resume.docx"

METADATA_FILENAME = "metadata.json"

# Tailoring methods describe how a run will produce its tailored draft.
# ``auto`` is the existing Claude Code subprocess path. ``word_handoff``
# packages inputs for a manual/semi-automated Claude for Word edit and is
# implemented by a follow-up task — this module only persists the choice.
TAILORING_METHOD_AUTO = "auto"
TAILORING_METHOD_WORD_HANDOFF = "word_handoff"
ALLOWED_TAILORING_METHODS = (
    TAILORING_METHOD_AUTO,
    TAILORING_METHOD_WORD_HANDOFF,
)
DEFAULT_TAILORING_METHOD = TAILORING_METHOD_AUTO

# Run-level workflow statuses tracked in metadata.json. This is distinct
# from the DB-level ``ClaudeRun.status`` column, which tracks just the
# subprocess lifecycle. The metadata status spans both the auto path and
# the upcoming word_handoff path.
# Default LLM provider for the ``auto`` tailoring path. The router accepts an
# explicit override per run; this constant is the fallback when none is given
# (task 066 will replace it with a user-configurable setting).
DEFAULT_LLM_PROVIDER = DEFAULT_PROVIDER_ID

# Sentinel stamped into ``llm_provider`` when ``tailoring_method == word_handoff``.
# That flow never invokes a backend CLI, but the contract requires the field
# to be present so the metadata file stays self-describing.
WORD_HANDOFF_LLM_PROVIDER = WORD_HANDOFF_PROVIDER_ID

ALLOWED_RUN_STATUSES = (
    "created",
    "input_ready",
    "auto_tailoring_running",
    "auto_tailoring_failed",
    "auto_tailoring_complete",
    "word_handoff_ready",
    "waiting_for_word_result",
    "word_result_imported",
    "validation_failed",
    "completed",
    "failed",
)
DEFAULT_RUN_STATUS = "created"


@dataclass(frozen=True)
class RunDirectoryInfo:
    run_id: str
    run_dir: Path
    prompt_hash: str
    input_hash: str


@dataclass(frozen=True)
class EvidenceSourceInput:
    """An evidence source the caller wants staged into ``input/evidence_sources/``.

    The caller (router or seed script) resolves an id to one of these
    records — either by loading an ``EvidenceBank`` row (``content`` is
    the row's markdown, ``docx_path`` is None) or by resolving a
    filesystem id (``content`` is the markdown projection; if the source
    is a DOCX, ``docx_path`` points at the original file so it can be
    copied verbatim alongside the markdown sibling).

    ``id`` is whatever the caller supplied — DB primary key or
    ``fs:<hash>`` — and is recorded in ``metadata.json`` and the staged
    index so the run is fully reproducible.
    """

    id: str
    name: str
    source_type: str
    source_format: str
    source: str  # "database" or "filesystem"
    source_path: Optional[str]
    content: str
    docx_path: Optional[Path] = None


@dataclass(frozen=True)
class RevisionFeedbackInput:
    """Inputs needed to stage ``input/revision_feedback.md`` on a follow-up run.

    Per ADR-008 the file carries the user's free-text feedback body plus an
    identifier for the source ``ResumeVersion`` and optional structured flags.
    """

    source_resume_version_id: str
    feedback_markdown: str
    structured_flags: Optional[dict[str, Any]] = field(default=None)
    additional_evidence_source_ids: Optional[list[str]] = field(default=None)


@dataclass(frozen=True)
class WritingBriefInput:
    """What the user asked for before a first draft: tone, language, notes.

    Staged as ``input/writing_brief.md``. It steers wording and emphasis
    only; it is never a source of facts (ADR-004).
    """

    tone: Optional[str] = None
    language: Optional[str] = None
    notes: Optional[str] = None

    def is_empty(self) -> bool:
        return not (self.tone or (self.language or "").strip() or (self.notes or "").strip())


def render_writing_brief(brief: WritingBriefInput) -> str:
    lines = [
        "# Writing brief",
        "",
        "The candidate set these before this draft. They steer wording,",
        "emphasis and language only. Nothing here is evidence: a claim still",
        "needs support in the candidate inputs.",
        "",
    ]
    if brief.tone:
        lines += [f"- **Tone:** {brief.tone}. {WRITING_TONES.get(brief.tone, '')}".rstrip()]
    if brief.language and brief.language.strip():
        lines += [f"- **Language:** write the resume in {brief.language.strip()}."]
    if brief.notes and brief.notes.strip():
        lines += ["", "## Notes from the candidate", "", brief.notes.strip()]
    return "\n".join(lines) + "\n"


class RunDirectoryError(ValueError):
    """Raised when a run directory cannot be created from the provided inputs."""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _read_candidate_file(candidate_root: Path, filename: str) -> str:
    src = candidate_root / filename
    if filename == "project_notes.md" and not src.exists():
        # Allow notes to be split across files under candidate_context/project_notes/
        notes_dir = candidate_root / "project_notes"
        if notes_dir.is_dir():
            parts: list[str] = []
            for note in sorted(notes_dir.iterdir()):
                if note.is_file() and note.suffix == ".md":
                    parts.append(note.read_text(encoding="utf-8"))
            return "\n\n".join(parts)
    if not src.exists():
        raise RunDirectoryError(
            f"required candidate context file not found: {src}"
        )
    return src.read_text(encoding="utf-8")


def _validate_tailoring_method(method: str) -> str:
    if method not in ALLOWED_TAILORING_METHODS:
        raise RunDirectoryError(
            "invalid tailoring_method: "
            f"{method!r}; allowed: {list(ALLOWED_TAILORING_METHODS)}"
        )
    return method


def _resolve_llm_provider(
    tailoring_method: str, llm_provider: Optional[str]
) -> str:
    """Decide which value to stamp into ``metadata.json``.

    Word-handoff runs always carry the ``claude_for_word`` sentinel
    because no backend CLI runs in that flow; any caller-supplied
    provider id is ignored. Auto runs default to ``claude_code`` and
    accept any id registered with the provider registry.
    """
    if tailoring_method == TAILORING_METHOD_WORD_HANDOFF:
        return WORD_HANDOFF_LLM_PROVIDER
    if llm_provider is None:
        return DEFAULT_LLM_PROVIDER
    if not is_known_provider(llm_provider):
        raise RunDirectoryError(
            f"invalid llm_provider: {llm_provider!r}"
        )
    return llm_provider


def _validate_run_status(status: str) -> str:
    if status not in ALLOWED_RUN_STATUSES:
        raise RunDirectoryError(
            "invalid run status: "
            f"{status!r}; allowed: {list(ALLOWED_RUN_STATUSES)}"
        )
    return status


def create_run_directory(
    job: Job,
    master_resume: MasterResume,
    evidence_bank: Optional[EvidenceBank],
    candidate_context_root: Path,
    runs_root: Path,
    runtime_prompts_root: Path,
    job_capture: Optional[JobCapture] = None,
    run_id: Optional[str] = None,
    now: Optional[datetime] = None,
    revision_feedback: Optional[RevisionFeedbackInput] = None,
    tailoring_method: str = DEFAULT_TAILORING_METHOD,
    llm_provider: Optional[str] = None,
    master_resume_docx_path: Optional[Path] = None,
    evidence_sources: Optional[list[EvidenceSourceInput]] = None,
    current_tailored_resume_markdown: Optional[str] = None,
    current_tailored_resume_json: Optional[str] = None,
    current_tailored_resume_docx_path: Optional[Path] = None,
    writing_brief: Optional[Union[WritingBriefInput, str]] = None,
    page_target: Optional[int] = None,
) -> RunDirectoryInfo:
    """Create a Claude Code run directory for the given inputs.

    Layout matches docs/contracts/claude_run_directory.md. Returns the new
    run_id, the absolute run directory, and the prompt/input hashes.
    ``page_target`` (1 or 2) sets ``input/length_budget.json``; without one
    the run gets the two-page budget.
    """
    if job is None:
        raise RunDirectoryError("job is required")
    if master_resume is None:
        raise RunDirectoryError("master_resume is required")
    _validate_tailoring_method(tailoring_method)
    resolved_llm_provider = _resolve_llm_provider(tailoring_method, llm_provider)

    candidate_root = Path(candidate_context_root)
    if not candidate_root.is_dir():
        raise RunDirectoryError(
            f"candidate_context_root does not exist: {candidate_root}"
        )

    prompts_root = Path(runtime_prompts_root)
    # Choose between the first-draft and revision prompts based on
    # whether the caller supplied revision feedback. Both prompts can
    # be overridden locally via the prompt_harness module; the worker
    # uses the override when present, otherwise the shipped default.
    if revision_feedback is not None:
        prompt_id = PROMPT_ID_RESUME_REVISION
    else:
        prompt_id = PROMPT_ID_RESUME_TAILORING
    try:
        prompt_definition = get_prompt_definition(prompt_id)
        prompt_body, prompt_source = read_effective(
            prompt_definition,
            runtime_prompts_root=prompts_root,
        )
    except PromptHarnessError as exc:
        raise RunDirectoryError(str(exc)) from exc
    first_draft_contract: Optional[str] = None
    if revision_feedback is not None:
        try:
            first_draft_contract = read_effective(
                get_prompt_definition(PROMPT_ID_RESUME_TAILORING), runtime_prompts_root=prompts_root
            )[0]
        except PromptHarnessError:
            first_draft_contract = None  # the revision prompt still names the file

    runs_root = Path(runs_root)
    runs_root.mkdir(parents=True, exist_ok=True)

    rid = run_id or str(uuid.uuid4())
    run_dir = runs_root / rid
    input_dir = run_dir / "input"
    output_dir = run_dir / "output"
    input_dir.mkdir(parents=True, exist_ok=False)
    output_dir.mkdir(parents=True, exist_ok=False)

    # --- write input files ---
    _write_text(input_dir / "job_description.md", _format_job_description(job))
    _write_text(input_dir / "master_resume.md", master_resume.content_markdown)

    if master_resume_docx_path is not None:
        docx_src = Path(master_resume_docx_path)
        if not docx_src.is_file():
            raise RunDirectoryError(
                f"master_resume_docx_path does not exist: {docx_src}"
            )
        shutil.copyfile(docx_src, input_dir / "master_resume.docx")

    if evidence_bank is not None:
        _write_text(input_dir / "evidence_bank.md", evidence_bank.content_markdown)
    else:
        # No bank was named: the candidate's own ``evidence_bank.md`` is
        # staged when it has content. Without one, an empty stub keeps the
        # input set uniform and the prompt's read list from 404ing.
        own_bank = Path(candidate_root) / "evidence_bank.md"
        try:
            own_text = own_bank.read_text(encoding="utf-8") if own_bank.is_file() else ""
        except (OSError, UnicodeDecodeError):
            own_text = ""
        _write_text(
            input_dir / "evidence_bank.md",
            own_text if own_text.strip() else "# Evidence Bank\n\n(none provided)\n",
        )

    for filename in CANDIDATE_CONTEXT_FILES:
        content = _read_candidate_file(candidate_root, filename)
        _write_text(input_dir / filename, content)

    # The header and education every resume carries (``app.resume_facts``).
    # Staged so the model can copy them; the worker writes them over the
    # output either way.
    fixed_facts = load_resume_facts()
    if fixed_facts:
        _write_text(
            input_dir / FIXED_FACTS_FILENAME,
            json.dumps(fixed_facts, indent=2, ensure_ascii=False) + "\n",
        )

    # How long the resume may be. The prompt reads its numbers from here and
    # the quality gate checks the draft against the same file.
    _write_text(
        input_dir / LENGTH_BUDGET_FILENAME,
        render_budget_file(budget_for(page_target).max_pages),
    )

    staged_evidence = _stage_evidence_sources(
        input_dir=input_dir,
        evidence_sources=evidence_sources or [],
    )

    # Verbatim snapshot of the effective runtime prompt. The snapshot
    # lives at ``input/prompt_snapshot.md`` per the run-directory
    # contract; ``input/tailoring_prompt.md`` carries the same body and
    # is what the worker hands to Claude — keeping both keeps existing
    # worker code and prompt-provenance audits working in parallel.
    _write_text(input_dir / PROMPT_SNAPSHOT_FILENAME, prompt_body)
    _write_text(input_dir / "tailoring_prompt.md", prompt_body)
    if first_draft_contract is not None:
        _write_text(input_dir / FIRST_DRAFT_CONTRACT_FILENAME, first_draft_contract)

    if revision_feedback is not None:
        _write_text(
            input_dir / REVISION_FEEDBACK_FILENAME,
            _render_revision_feedback(revision_feedback),
        )

    # A brief is either chosen now (first draft) or carried over verbatim
    # from the run a revision starts from.
    if isinstance(writing_brief, str):
        if writing_brief.strip():
            _write_text(input_dir / WRITING_BRIEF_FILENAME, writing_brief)
    elif writing_brief is not None and not writing_brief.is_empty():
        _write_text(input_dir / WRITING_BRIEF_FILENAME, render_writing_brief(writing_brief))

    if current_tailored_resume_markdown is not None:
        _write_text(
            input_dir / CURRENT_TAILORED_RESUME_MD_FILENAME,
            current_tailored_resume_markdown,
        )

    # Optional structured projection of the prior draft. When present the
    # prompt reuses its section/entry ids so suggestions stay stable across
    # revisions.
    if current_tailored_resume_json is not None:
        _write_text(
            input_dir / CURRENT_TAILORED_RESUME_JSON_FILENAME,
            current_tailored_resume_json,
        )

    if current_tailored_resume_docx_path is not None:
        docx_src = Path(current_tailored_resume_docx_path)
        if not docx_src.is_file():
            raise RunDirectoryError(
                f"current_tailored_resume_docx_path does not exist: {docx_src}"
            )
        shutil.copyfile(
            docx_src, input_dir / CURRENT_TAILORED_RESUME_DOCX_FILENAME
        )

    # --- hashes ---
    prompt_hash = _sha256_bytes(
        (input_dir / PROMPT_SNAPSHOT_FILENAME).read_bytes()
    )

    input_files = sorted(
        p for p in input_dir.rglob("*") if p.is_file()
    )
    hasher = hashlib.sha256()
    file_hashes: dict[str, str] = {}
    for path in input_files:
        rel = path.relative_to(input_dir).as_posix()
        data = path.read_bytes()
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(data)
        hasher.update(b"\0")
        file_hashes[rel] = _sha256_bytes(data)
    input_hash = hasher.hexdigest()

    # --- metadata ---
    created_at = (now or datetime.now(timezone.utc)).isoformat()
    capture_method = _resolve_capture_method(job, job_capture)

    metadata = {
        "run_id": rid,
        "job_id": job.id,
        "master_resume_id": master_resume.id,
        "evidence_bank_id": evidence_bank.id if evidence_bank is not None else None,
        "evidence_source_ids": [s.id for s in staged_evidence],
        "evidence_sources": [
            {
                "id": s.id,
                "name": s.name,
                "source_type": s.source_type,
                "source_format": s.source_format,
                "source": s.source,
                "source_path": s.source_path,
                "staged_path": s.staged_relpath,
                "staged_docx_path": s.staged_docx_relpath,
            }
            for s in staged_evidence
        ],
        "capture_method": capture_method,
        "created_at": created_at,
        "updated_at": created_at,
        "input_files": file_hashes,
        "expected_outputs": list(EXPECTED_OUTPUTS),
        "prompt_hash": prompt_hash,
        "input_hash": input_hash,
        "tailoring_method": tailoring_method,
        "llm_provider": resolved_llm_provider,
        "status": DEFAULT_RUN_STATUS,
        "prompt_id": prompt_id,
        "prompt_source": prompt_source,
        "prompt_snapshot_path": f"input/{PROMPT_SNAPSHOT_FILENAME}",
    }
    _write_metadata(run_dir, metadata)

    return RunDirectoryInfo(
        run_id=rid,
        run_dir=run_dir,
        prompt_hash=prompt_hash,
        input_hash=input_hash,
    )


@dataclass(frozen=True)
class _StagedEvidenceSource:
    """One staged evidence source — the on-disk result of an input record.

    ``staged_relpath`` is the markdown file's path relative to the run
    directory (always present). ``staged_docx_relpath`` is the optional
    DOCX sibling staged for evidence sources that started life as
    ``.docx`` files; it is ``None`` for ``.md``/``.txt`` sources.
    """

    id: str
    name: str
    source_type: str
    source_format: str
    source: str
    source_path: Optional[str]
    staged_relpath: str
    staged_docx_relpath: Optional[str]


# Characters we strip out of an evidence source's display name when
# building a deterministic on-disk filename. Anything outside this set
# becomes ``_`` so the result is portable across filesystems.
def _sanitize_basename(name: str) -> str:
    cleaned: list[str] = []
    for ch in name:
        if ch.isalnum() or ch in ("-", "_"):
            cleaned.append(ch.lower())
        elif ch in (" ", ".", "/"):
            cleaned.append("_")
        # silently drop other punctuation
    out = "".join(cleaned).strip("_") or "evidence_source"
    # Collapse repeated underscores so we don't end up with "ml___resume".
    while "__" in out:
        out = out.replace("__", "_")
    return out


def _stage_evidence_sources(
    input_dir: Path,
    evidence_sources: list[EvidenceSourceInput],
) -> list[_StagedEvidenceSource]:
    """Stage evidence sources into ``input/evidence_sources/`` and write the index.

    Each source gets a deterministically-named markdown file
    (``NNN_<slug>.md``). ``.docx`` sources are copied verbatim alongside
    the markdown projection so Claude can choose to read either via the
    Word MCP or the extracted text. An ``input/evidence_sources_index.md``
    summary is written even when ``evidence_sources`` is empty — its
    body lists "(none)" — so the worker prompt always has a stable file
    to reference rather than 404'ing on an absent path.
    """
    index_path = input_dir / EVIDENCE_SOURCES_INDEX_FILENAME
    if not evidence_sources:
        _write_text(index_path, _render_evidence_sources_index([]))
        return []

    sources_dir = input_dir / EVIDENCE_SOURCES_DIRNAME
    sources_dir.mkdir(parents=True, exist_ok=True)
    staged: list[_StagedEvidenceSource] = []
    used_basenames: set[str] = set()
    for idx, src in enumerate(evidence_sources, start=1):
        slug = _sanitize_basename(Path(src.name).stem or src.id)
        basename = f"{idx:03d}_{slug}"
        # Defensive: if two sources share a slug after sanitization,
        # append the id digest to keep filenames unique.
        if basename in used_basenames:
            basename = f"{basename}_{src.id.replace(':', '_')}"
        used_basenames.add(basename)

        md_filename = f"{basename}.md"
        md_path = sources_dir / md_filename
        _write_text(md_path, src.content)
        staged_relpath = f"input/{EVIDENCE_SOURCES_DIRNAME}/{md_filename}"
        staged_docx_relpath: Optional[str] = None

        if src.docx_path is not None:
            docx_src = Path(src.docx_path)
            if not docx_src.is_file():
                raise RunDirectoryError(
                    f"evidence source docx not found: {docx_src}"
                )
            docx_filename = f"{basename}.docx"
            shutil.copyfile(docx_src, sources_dir / docx_filename)
            staged_docx_relpath = (
                f"input/{EVIDENCE_SOURCES_DIRNAME}/{docx_filename}"
            )

        staged.append(
            _StagedEvidenceSource(
                id=src.id,
                name=src.name,
                source_type=src.source_type,
                source_format=src.source_format,
                source=src.source,
                source_path=src.source_path,
                staged_relpath=staged_relpath,
                staged_docx_relpath=staged_docx_relpath,
            )
        )

    _write_text(index_path, _render_evidence_sources_index(staged))
    return staged


def _render_evidence_sources_index(
    staged: list[_StagedEvidenceSource],
) -> str:
    lines = ["# Evidence Sources", ""]
    if not staged:
        lines.append("(none provided)")
        lines.append("")
        return "\n".join(lines)
    for idx, s in enumerate(staged, start=1):
        lines.append(f"## {idx}. {s.name}")
        lines.append(f"- Type: {s.source_type}")
        lines.append(f"- Format: {s.source_format}")
        lines.append(f"- Source: {s.source}")
        if s.source_path:
            lines.append(f"- Origin: {s.source_path}")
        lines.append(f"- Staged path: {s.staged_relpath}")
        if s.staged_docx_relpath:
            lines.append(f"- Staged DOCX: {s.staged_docx_relpath}")
        lines.append("")
    return "\n".join(lines)


def _metadata_path(run_dir: Path) -> Path:
    return Path(run_dir) / METADATA_FILENAME


def _read_metadata(run_dir: Path) -> dict[str, Any]:
    path = _metadata_path(run_dir)
    if not path.is_file():
        raise RunDirectoryError(f"metadata.json not found in run directory: {run_dir}")
    return json.loads(path.read_text(encoding="utf-8"))


def _write_metadata(run_dir: Path, metadata: dict[str, Any]) -> None:
    _metadata_path(run_dir).write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _stamp_updated_at(metadata: dict[str, Any], now: Optional[datetime]) -> None:
    metadata["updated_at"] = (now or datetime.now(timezone.utc)).isoformat()


def get_tailoring_method(run_dir: Path) -> str:
    """Return the tailoring method recorded in metadata.json.

    Backwards compatibility: older runs created before this field existed
    are treated as ``auto`` (the only behavior the system ever had).
    """
    metadata = _read_metadata(run_dir)
    method = metadata.get("tailoring_method", DEFAULT_TAILORING_METHOD)
    # Don't silently coerce an unexpected value to the default — surface it
    # so the caller can decide. ``None`` (an explicit null) also falls back.
    if method is None:
        return DEFAULT_TAILORING_METHOD
    return method


def set_tailoring_method(
    run_dir: Path,
    method: str,
    *,
    now: Optional[datetime] = None,
) -> None:
    """Persist ``method`` as the run's tailoring method in metadata.json."""
    _validate_tailoring_method(method)
    metadata = _read_metadata(run_dir)
    metadata["tailoring_method"] = method
    _stamp_updated_at(metadata, now)
    _write_metadata(run_dir, metadata)


def get_llm_provider(run_dir: Path) -> str:
    """Return the llm provider recorded in metadata.json.

    Backwards compatibility: pre-registry runs have no ``llm_provider``
    key; readers must treat that as ``claude_code`` since that was the
    only worker the system supported.
    """
    metadata = _read_metadata(run_dir)
    value = metadata.get("llm_provider", DEFAULT_LLM_PROVIDER)
    if value is None:
        return DEFAULT_LLM_PROVIDER
    return value


def get_run_status(run_dir: Path) -> str:
    """Return the workflow status recorded in metadata.json.

    Older metadata that predates the status field is reported as
    ``created`` to keep callers from having to special-case missing keys.
    """
    metadata = _read_metadata(run_dir)
    return metadata.get("status", DEFAULT_RUN_STATUS) or DEFAULT_RUN_STATUS


def set_run_status(
    run_dir: Path,
    status: str,
    *,
    now: Optional[datetime] = None,
) -> None:
    """Persist ``status`` as the run's workflow status in metadata.json."""
    _validate_run_status(status)
    metadata = _read_metadata(run_dir)
    metadata["status"] = status
    _stamp_updated_at(metadata, now)
    _write_metadata(run_dir, metadata)


# Key under which the compact provider summary is mirrored into metadata.json
# (task 129). The full per-step trace lives in ``provider_trace.json``; this
# is the small one-line summary the run list/detail API echoes.
PROVIDER_SUMMARY_KEY = "provider_summary"


def set_provider_summary(
    run_dir: Path,
    summary: dict[str, Any],
    *,
    now: Optional[datetime] = None,
) -> None:
    """Mirror the compact provider summary into metadata.json (task 129)."""
    metadata = _read_metadata(run_dir)
    metadata[PROVIDER_SUMMARY_KEY] = summary
    _stamp_updated_at(metadata, now)
    _write_metadata(run_dir, metadata)


def get_provider_summary(run_dir: Path) -> Optional[dict[str, Any]]:
    """Return the compact provider summary from metadata.json, if present.

    Best-effort: a run that predates the trace (or whose metadata is
    missing/unreadable) reports ``None`` so the API can omit the field
    rather than error.
    """
    try:
        metadata = _read_metadata(run_dir)
    except (RunDirectoryError, OSError, json.JSONDecodeError):
        return None
    summary = metadata.get(PROVIDER_SUMMARY_KEY)
    return summary if isinstance(summary, dict) else None


def _render_revision_feedback(feedback: RevisionFeedbackInput) -> str:
    """Render the contents of ``input/revision_feedback.md`` per ADR-008.

    The rendered file uses a small frontmatter block to surface the source
    ResumeVersion id (and structured flags, when provided) so the worker
    prompt can reference them distinctly from the free-text feedback body.
    """
    lines = ["---", f"source_resume_version_id: {feedback.source_resume_version_id}"]
    if feedback.structured_flags is not None:
        lines.append(
            "structured_flags: "
            + json.dumps(feedback.structured_flags, sort_keys=True)
        )
    if feedback.additional_evidence_source_ids:
        lines.append(
            "additional_evidence_source_ids: "
            + json.dumps(list(feedback.additional_evidence_source_ids))
        )
    lines.append("---")
    lines.append("")
    body = feedback.feedback_markdown.rstrip()
    if body:
        lines.append(body)
        lines.append("")
    return "\n".join(lines)


def _format_job_description(job: Job) -> str:
    header_lines = [
        f"# {job.title} — {job.company}",
        "",
    ]
    meta = [
        ("Source platform", job.source_platform),
        ("External URL", job.external_url),
        ("External job ID", job.external_job_id),
        ("Location", job.location),
        ("Application method", job.application_method),
    ]
    for label, value in meta:
        if value:
            header_lines.append(f"- **{label}:** {value}")
    header_lines.extend(["", "## Description", "", job.description_text.rstrip(), ""])
    return "\n".join(header_lines)


def _resolve_capture_method(job: Job, job_capture: Optional[JobCapture]) -> str:
    if job_capture is not None and job_capture.capture_method:
        return job_capture.capture_method
    if job.application_method:
        return job.application_method
    return job.source_platform or "unknown"


# --- runtime path resolution (used by the router) ---

def _project_root() -> Path:
    # backend/app/run_directory.py -> backend/app -> backend -> project root
    return Path(__file__).resolve().parents[2]


def default_candidate_context_root() -> Path:
    return Path(
        os.environ.get(
            "JOBAPPLY_CANDIDATE_CONTEXT_ROOT",
            str(_project_root() / "candidate_context"),
        )
    )


def default_runs_root() -> Path:
    return Path(
        os.environ.get(
            "JOBAPPLY_RUNS_ROOT",
            str(_project_root() / "runs"),
        )
    )


def default_runtime_prompts_root() -> Path:
    return Path(
        os.environ.get(
            "JOBAPPLY_RUNTIME_PROMPTS_ROOT",
            str(_project_root() / "runtime_prompts"),
        )
    )


def default_resume_versions_root() -> Path:
    return Path(
        os.environ.get(
            "JOBAPPLY_RESUME_VERSIONS_ROOT",
            str(_project_root() / "resume_versions"),
        )
    )
