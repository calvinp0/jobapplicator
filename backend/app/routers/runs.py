from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..claude_worker import (
    OUTPUT_DIRNAME,
    PROGRESS_RELPATH,
    RECRUITER_REVIEW_FILENAME,
    RUN_LOG_FILENAME,
    ClaudeWorkerError,
    invoke_claude_run,
    read_progress_lines,
    read_recent_log_lines,
)
from .. import run_background
from ..db import get_db
from ..evidence_source_discovery import (
    EvidenceSourceDiscoveryError,
    is_filesystem_id as is_filesystem_evidence_id,
    load_filesystem_evidence_text,
    resolve_filesystem_evidence_source,
)
from ..llm_providers import is_known_provider, list_providers
from ..master_resume_discovery import (
    MasterResumeDiscoveryError,
    is_filesystem_id,
    load_filesystem_master_resume_text,
    resolve_filesystem_master_resume,
)
from ..models import (
    ClaudeRun,
    EvidenceBank,
    Job,
    JobCapture,
    MasterResume,
    ResumeVersion,
)
from ..run_directory import (
    EvidenceSourceInput,
    RunDirectoryError,
    WritingBriefInput,
    create_run_directory,
    default_candidate_context_root,
    default_runs_root,
    default_runtime_prompts_root,
    get_provider_summary,
    get_tailoring_method,
)
from ..provider_trace import read_provider_trace
from ..run_import import RunImportError, import_run_outputs
from ..resume_export import (
    ResumeExportError,
    default_exports_root,
    discover_candidate_name,
    download_filename_for,
    export_run,
    media_type_for,
    project_relative_path,
    RESUME_ARTIFACTS,
    RESUME_MARKDOWN_ARTIFACT,
    resolve_final_artifact,
)
from ..settings import get_default_llm_provider
from ..schemas import (
    ClaudeRunCreate,
    ClaudeRunLogRead,
    ClaudeRunProgressRead,
    ClaudeRunRead,
    ClaudeRunRecruiterReviewRead,
    RunArtifactExportFileRead,
    RunExportRead,
    ResumeVersionRead,
)

from .. import tailoring_defaults
from ..resume_facts import load_resume_facts
from ..resume_pdf import (
    APPLIED_DOCX_NAME,
    RESUME_PDF_NAME,
    ensure_resume_pdf,
    final_resume_docx,
)
from ..length_budget import get_default_page_target
from ..quality_gate import is_placeholder_text

router = APIRouter(prefix="/runs", tags=["runs"])


@router.post("", response_model=ClaudeRunRead, status_code=status.HTTP_201_CREATED)
def create_run(payload: ClaudeRunCreate, db: Session = Depends(get_db)) -> ClaudeRun:
    job = db.get(Job, payload.job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")

    master_resume_docx_path = None
    if payload.master_resume_id is None:
        default = tailoring_defaults.default_master_resume()
        if default is None:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "no_resume_content",
                    "message": (
                        "There is no resume content file to tailor from. Put "
                        f"{tailoring_defaults.CONTENT_FILE_STEM}.md in the master "
                        "resumes folder."
                    ),
                },
            )
        payload = payload.model_copy(
            update={
                "master_resume_id": default.id,
                "evidence_source_ids": (
                    payload.evidence_source_ids
                    if payload.evidence_source_ids is not None
                    or payload.evidence_bank_id is not None
                    else tailoring_defaults.default_evidence_source_ids()
                ),
            }
        )
    if is_filesystem_id(payload.master_resume_id):
        fs_record = resolve_filesystem_master_resume(payload.master_resume_id)
        if fs_record is None:
            raise HTTPException(
                status_code=404, detail="master resume not found"
            )
        try:
            content = load_filesystem_master_resume_text(fs_record)
        except MasterResumeDiscoveryError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"failed to load master resume: {exc}",
            ) from exc
        # Build an unattached MasterResume so create_run_directory can read
        # ``id`` and ``content_markdown`` without us having to widen the
        # function's contract. The row is never added to the session — the
        # filesystem is the source of truth for these resumes.
        master_resume = MasterResume(
            id=fs_record.id,
            name=fs_record.name,
            source_path=fs_record.source_path,
            content_markdown=content,
        )
        if fs_record.source_format == "docx":
            master_resume_docx_path = fs_record.absolute_path
    else:
        master_resume = db.get(MasterResume, payload.master_resume_id)
        if master_resume is None:
            raise HTTPException(status_code=404, detail="master resume not found")

    evidence_bank: EvidenceBank | None = None
    if payload.evidence_bank_id is not None:
        evidence_bank = db.get(EvidenceBank, payload.evidence_bank_id)
        if evidence_bank is None:
            raise HTTPException(status_code=404, detail="evidence bank not found")

    # Resolve every id in ``evidence_source_ids`` to a stageable record.
    # The legacy ``evidence_bank_id`` is folded in as the leading entry
    # when present so both fields can coexist without surprising the
    # caller — see ``ClaudeRunCreate`` for the contract.
    resolved_evidence_sources: list[EvidenceSourceInput] = []
    requested_ids: list[str] = []
    if evidence_bank is not None:
        requested_ids.append(evidence_bank.id)
    for sid in payload.evidence_source_ids or []:
        if sid not in requested_ids:
            requested_ids.append(sid)

    seen_ids: set[str] = set()
    for sid in requested_ids:
        if sid in seen_ids:
            continue
        seen_ids.add(sid)
        if is_filesystem_evidence_id(sid):
            fs_record = resolve_filesystem_evidence_source(sid)
            if fs_record is None:
                raise HTTPException(
                    status_code=404, detail=f"evidence source not found: {sid}"
                )
            try:
                content = load_filesystem_evidence_text(fs_record)
            except EvidenceSourceDiscoveryError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except Exception as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"failed to load evidence source {sid}: {exc}",
                ) from exc
            resolved_evidence_sources.append(
                EvidenceSourceInput(
                    id=fs_record.id,
                    name=fs_record.name,
                    source_type=fs_record.source_type,
                    source_format=fs_record.source_format,
                    source="filesystem",
                    source_path=fs_record.source_path,
                    content=content,
                    docx_path=(
                        fs_record.absolute_path
                        if fs_record.source_format == "docx"
                        else None
                    ),
                )
            )
        else:
            db_bank = (
                evidence_bank
                if evidence_bank is not None and evidence_bank.id == sid
                else db.get(EvidenceBank, sid)
            )
            if db_bank is None:
                raise HTTPException(
                    status_code=404, detail=f"evidence source not found: {sid}"
                )
            resolved_evidence_sources.append(
                EvidenceSourceInput(
                    id=db_bank.id,
                    name=db_bank.name,
                    source_type="evidence_bank",
                    source_format="md",
                    source="database",
                    source_path=db_bank.source_path,
                    content=db_bank.content_markdown,
                    docx_path=None,
                )
            )

    # An evidence source the user picked that holds nothing would be staged
    # as an empty file, and the draft would silently go without it. Refuse
    # before anything is written so the user can fill it or unselect it.
    empty_sources = [
        s.name
        for s in resolved_evidence_sources
        if s.docx_path is None and is_placeholder_text(s.content)
    ]
    if empty_sources:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "empty_evidence_source",
                "message": (
                    "These evidence sources are empty or hold only a TODO: "
                    + ", ".join(empty_sources)
                    + ". Fill them in or unselect them, then try again."
                ),
                "sources": empty_sources,
            },
        )

    job_capture: JobCapture | None = None
    if job.created_from_capture_id:
        job_capture = db.get(JobCapture, job.created_from_capture_id)

    # Validate the provider against the registry before touching the
    # filesystem so an unknown id never leaves a half-created run on disk.
    # Omitting the field falls back to the persisted app-wide default
    # (``app_settings.default_llm_provider``); on a fresh DB that is
    # ``claude_code`` per ADR-009.
    provider_id = payload.llm_provider or get_default_llm_provider()
    if not is_known_provider(provider_id):
        known = ", ".join(p.id for p in list_providers())
        raise HTTPException(
            status_code=400,
            detail=f"unknown llm_provider: {provider_id!r}; known: {known}",
        )

    try:
        info = create_run_directory(
            job=job,
            master_resume=master_resume,
            evidence_bank=evidence_bank,
            candidate_context_root=default_candidate_context_root(),
            runs_root=default_runs_root(),
            runtime_prompts_root=default_runtime_prompts_root(),
            job_capture=job_capture,
            llm_provider=provider_id,
            master_resume_docx_path=master_resume_docx_path,
            evidence_sources=resolved_evidence_sources,
            writing_brief=(
                WritingBriefInput(**payload.writing_brief.model_dump(exclude={"pages"}))
                if payload.writing_brief is not None
                else None
            ),
            page_target=(
                (payload.writing_brief.pages if payload.writing_brief is not None else None)
                or get_default_page_target(db)
            ),
        )
    except RunDirectoryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    run = ClaudeRun(
        id=info.run_id,
        job_id=job.id,
        master_resume_id=master_resume.id,
        evidence_bank_id=evidence_bank.id if evidence_bank is not None else None,
        run_dir=str(info.run_dir),
        status="created",
        llm_provider=provider_id,
        prompt_hash=info.prompt_hash,
        input_hash=info.input_hash,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    # Attach the resolved evidence source ids as a transient attribute
    # so the response schema can echo what was staged. The list lives in
    # the run's ``metadata.json`` (the source of truth); the DB row keeps
    # only the legacy single ``evidence_bank_id`` to avoid a migration.
    run.evidence_source_ids = [s.id for s in resolved_evidence_sources]
    return run


def _attach_provider_trace(run: ClaudeRun) -> ClaudeRun:
    """Attach the run's provider summary + trace from disk (task 129).

    Both are read from the run directory (``metadata.json`` summary and
    ``provider_trace.json``), not the DB row, mirroring how
    ``evidence_source_ids`` is populated. Best-effort: a run that predates
    the trace (or whose write was interrupted) simply reports ``None`` / an
    empty list. Credentials never enter these files, so nothing is redacted
    here — the trace writer only emits whitelisted fields.
    """
    run_dir = Path(run.run_dir)
    run.provider_summary = get_provider_summary(run_dir)
    run.provider_trace = read_provider_trace(run_dir)
    try:
        run.tailoring_method = get_tailoring_method(run_dir)
    except Exception:  # noqa: BLE001 - best effort, like the trace above
        run.tailoring_method = "auto"
    return run


@router.get("", response_model=list[ClaudeRunRead])
def list_runs(db: Session = Depends(get_db)) -> list[ClaudeRun]:
    runs = list(db.query(ClaudeRun).order_by(ClaudeRun.created_at.desc()).all())
    for run in runs:
        _attach_provider_trace(run)
    return runs


@router.get("/{run_id}", response_model=ClaudeRunRead)
def get_run(run_id: str, db: Session = Depends(get_db)) -> ClaudeRun:
    run = db.get(ClaudeRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="claude run not found")
    return _attach_provider_trace(run)


@router.get("/{run_id}/log", response_model=ClaudeRunLogRead)
def get_run_log(run_id: str, db: Session = Depends(get_db)) -> ClaudeRunLogRead:
    """Return recent ``run.log`` lines for live progress polling.

    The log file is read directly from the run directory recorded on the
    ``ClaudeRun`` row, so this never escapes a run's own directory. An
    absent log file (run hasn't written anything yet) returns an empty list
    rather than a 404 so the polling UI can stay quiet.
    """
    run = db.get(ClaudeRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="claude run not found")
    log_path = Path(run.run_dir) / RUN_LOG_FILENAME
    lines, truncated = read_recent_log_lines(log_path)
    return ClaudeRunLogRead(run_id=run.id, lines=lines, truncated=truncated)


@router.get("/{run_id}/progress", response_model=ClaudeRunProgressRead)
def get_run_progress(
    run_id: str, db: Session = Depends(get_db)
) -> ClaudeRunProgressRead:
    """Return recent user-facing progress lines for the live progress panel.

    Reads ``progress/progress.log`` inside the run directory. The file
    contains plain-language phase events written by Claude during the run
    and worker heartbeats (when Claude is silent). Returns an empty list
    when the file is absent so the UI can fall back to the technical log
    or its waiting state.
    """
    run = db.get(ClaudeRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="claude run not found")
    progress_path = Path(run.run_dir) / PROGRESS_RELPATH
    lines, truncated = read_progress_lines(progress_path)
    return ClaudeRunProgressRead(
        run_id=run.id, lines=lines, truncated=truncated
    )


@router.get(
    "/{run_id}/recruiter-review",
    response_model=ClaudeRunRecruiterReviewRead,
)
def get_run_recruiter_review(
    run_id: str, db: Session = Depends(get_db)
) -> ClaudeRunRecruiterReviewRead:
    """Return the recruiter review markdown for a run, when present.

    The recruiter review is produced as ``output/recruiter_review.md``
    inside the run directory. The file is requested but not strictly
    required by the worker today (task 108), so callers must handle the
    "not yet written" case — the endpoint reports ``available=False``
    rather than returning 404, which lets the UI render a hint instead
    of an error.
    """
    run = db.get(ClaudeRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="claude run not found")
    review_relpath = f"{OUTPUT_DIRNAME}/{RECRUITER_REVIEW_FILENAME}"
    review_path = Path(run.run_dir) / OUTPUT_DIRNAME / RECRUITER_REVIEW_FILENAME
    if not review_path.is_file():
        return ClaudeRunRecruiterReviewRead(
            run_id=run.id, available=False, content=None, path=None
        )
    try:
        content = review_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"failed to read recruiter review: {exc}",
        ) from exc
    return ClaudeRunRecruiterReviewRead(
        run_id=run.id,
        available=True,
        content=content,
        path=review_relpath,
    )


def _run_naming(
    run: ClaudeRun, db: Session
) -> tuple[Optional[str], str, str, Optional[datetime], Optional[str]]:
    """Resolve the (candidate, company, job_title, created_at, job_ref) used for names.

    ``job_ref`` is the posting's own id (``Job.external_job_id``), when the
    capture recorded one.

    Company/title come from the run's job; the candidate name is a
    best-effort read of ``candidate_context/candidate_profile.md`` (None when
    no real name is present, which the filename builder handles by falling
    back to ``Resume``).
    """
    job = db.get(Job, run.job_id)
    company = job.company if job is not None else ""
    job_title = job.title if job is not None else ""
    job_ref = job.external_job_id if job is not None else None
    candidate = discover_candidate_name(default_candidate_context_root())
    if not candidate:
        # The profile file names no one: the name every resume's header
        # carries (``app.resume_facts``) is the same person.
        candidate = (load_resume_facts().get("header") or {}).get("name") or None
    return candidate, company, job_title, run.created_at, job_ref


def _require_reviewed_resume(run: ClaudeRun, db: Session) -> None:
    """409 when a review was applied but its document could not be built:
    never hand out the draft from before the review in its place."""
    if final_resume_docx(Path(run.run_dir) / "output").name == APPLIED_DOCX_NAME:
        return
    for version in db.query(ResumeVersion).filter(ResumeVersion.claude_run_id == run.id):
        if (version.review_state or {}).get("working_resume_json"):
            raise HTTPException(
                status_code=409,
                detail=(
                    "The reviewed resume could not be built. Open the review and "
                    "click Apply my review again."
                ),
            )


def _download_artifact(run_id: str, artifact_name: str, db: Session) -> FileResponse:
    run = db.get(ClaudeRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="claude run not found")
    try:
        path = resolve_final_artifact(Path(run.run_dir), artifact_name)
    except ResumeExportError as exc:
        # Unknown artifact name or a traversal attempt — never a 404, so a
        # probing client cannot distinguish "missing" from "not allowed".
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if artifact_name in RESUME_ARTIFACTS:
        _require_reviewed_resume(run, db)
    elif artifact_name == RESUME_MARKDOWN_ARTIFACT and (
        final_resume_docx(Path(run.run_dir) / "output").name == APPLIED_DOCX_NAME
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                "The Markdown is the draft from before your review. "
                "Download the PDF or DOCX for the reviewed resume."
            ),
        )
    if artifact_name == RESUME_PDF_NAME:
        # A draft made before PDFs were kept, or one whose DOCX changed since.
        ensure_resume_pdf(path.parent)
    if not path.is_file():
        raise HTTPException(
            status_code=404,
            detail=(
                "The PDF could not be made (LibreOffice is needed). Download the DOCX."
                if artifact_name == RESUME_PDF_NAME
                else f"artifact not found: {artifact_name}"
            ),
        )
    candidate, company, job_title, created_at, job_ref = _run_naming(run, db)
    download_name = download_filename_for(
        artifact_name, candidate, company, job_title, created_at, run.id,
        job_ref=job_ref,
    )
    return FileResponse(
        path,
        media_type=media_type_for(artifact_name),
        filename=download_name,
    )


@router.get("/{run_id}/artifacts/{artifact_name}/download")
def download_run_artifact(
    run_id: str, artifact_name: str, db: Session = Depends(get_db)
) -> FileResponse:
    """Stream a known run artifact as an attachment with a readable filename.

    Only names in ``DOWNLOADABLE_ARTIFACTS`` are served; anything else (or a
    path-traversal attempt) is a 400, a missing-but-allowed artifact is a
    404. The ``Content-Disposition`` carries the human-readable export name.
    """
    return _download_artifact(run_id, artifact_name, db)


@router.get("/{run_id}/download-resume")
def download_run_resume(
    run_id: str, db: Session = Depends(get_db)
) -> FileResponse:
    """Convenience download for the tailored resume DOCX (the headline output)."""
    return _download_artifact(run_id, "tailored_resume.docx", db)


@router.post("/{run_id}/export", response_model=RunExportRead)
def export_run_artifacts(
    run_id: str, db: Session = Depends(get_db)
) -> RunExportRead:
    """Copy a run's final artifacts into the managed exports folder.

    Creates a per-run subfolder under ``candidate_context/exports/``,
    renames the DOCX to the human-readable name, copies available
    markdown/audit artifacts, and returns the export path plus copied files.
    Never overwrites an existing export folder.
    """
    run = db.get(ClaudeRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="claude run not found")
    _require_reviewed_resume(run, db)
    candidate, company, job_title, created_at, job_ref = _run_naming(run, db)
    ensure_resume_pdf(Path(run.run_dir) / "output")
    try:
        result = export_run(
            Path(run.run_dir),
            default_exports_root(),
            candidate_name=candidate,
            company=company,
            job_title=job_title,
            created_at=created_at,
            run_id=run.id,
            job_ref=job_ref,
        )
    except ResumeExportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RunExportRead(
        ok=True,
        export_dir=project_relative_path(result.export_dir),
        files=[
            RunArtifactExportFileRead(name=f.name, source=f.source)
            for f in result.files
        ],
    )


@router.post("/{run_id}/start", response_model=ClaudeRunRead)
def start_run(run_id: str, db: Session = Depends(get_db)) -> ClaudeRun:
    """Start a run in the background and return it at once.

    The server invokes Claude and imports the outputs without any further
    call, so the caller may leave the page. A run that is already running,
    completed or imported comes back unchanged, and when another run of the
    same job is running that run is returned instead (see
    :mod:`app.run_background`). A Word handoff run is refused with 409.
    """
    try:
        run = run_background.start_run(run_id, db)
    except run_background.RunNotFound:
        raise HTTPException(status_code=404, detail="claude run not found") from None
    except run_background.RunNotStartable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return _attach_provider_trace(run)


@router.post("/{run_id}/invoke", response_model=ClaudeRunRead)
def invoke_run(run_id: str, db: Session = Depends(get_db)) -> ClaudeRun:
    """Invoke Claude synchronously (kept for existing callers; prefer ``/start``).

    A run the background runner is already working on is returned unchanged
    instead of being run a second time.
    """
    with run_background.claim(run_id) as owned:
        if not owned:
            run = db.get(ClaudeRun, run_id, populate_existing=True)
            if run is None:
                raise HTTPException(status_code=404, detail="claude run not found")
            return run
        try:
            return invoke_claude_run(run_id, db)
        except ClaudeWorkerError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{run_id}/import", response_model=ResumeVersionRead, status_code=status.HTTP_201_CREATED)
def import_run(run_id: str, response: Response, db: Session = Depends(get_db)):
    """Import a completed run's outputs as a draft.

    Safe to repeat: a run that is already imported answers 200 with its
    existing version, and only a new import answers 201.
    """
    try:
        result = import_run_outputs(run_id, db)
    except RunImportError as exc:
        message = str(exc)
        if "not found" in message:
            raise HTTPException(status_code=404, detail=message) from exc
        raise HTTPException(status_code=400, detail=message) from exc
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return result.resume_version
