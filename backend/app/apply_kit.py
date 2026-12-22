"""What someone needs to fill in an application by hand, for example on a phone.

The browser extension types an application in on a computer. A phone has no
extension, so this gathers the same facts for copying: the resume file, contact
details, work history, and answers to the form's questions.

It also keeps two kinds of file, each a copy of its own in the data folder:

* ``edited``: a resume changed outside the app and uploaded again. One per job;
  a new upload takes the last one's place.
* ``sent``: the exact file the employer got. A later draft, review or upload
  never changes it.

Nothing here submits anything (ADR-003).
"""

from __future__ import annotations

import hashlib
import io
import shutil
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from . import application_form as forms
from .data_root import data_path
from .docx_pages import find_soffice
from .models import Application, ApplicationFile, ClaudeRun, Job, ResumeVersion
from .resume_export import discover_candidate_name, resume_file_name
from .resume_facts import load_resume_facts
from .resume_pdf import APPLIED_DOCX_NAME, ensure_resume_pdf, final_resume_docx, pdf_enabled, render_pdf
from .run_directory import default_candidate_context_root

FILES_ROOT_ENV = "JOBAPPLY_APPLICATION_FILES_ROOT"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_UNPACKED_BYTES = 100 * 1024 * 1024

EDITED = "edited"
SENT = "sent"
# The keys a resume file is asked for by.
RESUME_KEYS = ("pdf", "docx", "edited_pdf", "edited_docx")


class ApplyKitError(Exception):
    """A problem to show as is. ``status`` is the HTTP answer it becomes."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class ResumeSource:
    """Where the app's own resume for a job comes from."""

    docx: Optional[Path] = None
    pdf: Optional[Path] = None
    version: Optional[ResumeVersion] = None
    label: str = ""
    warning: str = ""


def files_root() -> Path:
    return data_path(FILES_ROOT_ENV, "application_files")


def candidate_name() -> Optional[str]:
    return discover_candidate_name(default_candidate_context_root()) or (
        load_resume_facts().get("header") or {}
    ).get("name")


def external_id(job: Job) -> str:
    return forms.job_id_from_url(job.external_url or "") or (job.external_job_id or "").strip()


# --------------------------------------------------------------------------
# Which resume


def resume_source(db: Session, job: Job, profile: dict[str, Any]) -> ResumeSource:
    """The newest approved draft, else the newest draft, else an exported file.

    A review that was applied but could not be built gives no file: the draft
    from before the review must not go out in its place.
    """
    versions = (
        db.query(ResumeVersion)
        .filter(ResumeVersion.job_id == job.id, ResumeVersion.claude_run_id.is_not(None))
        .order_by(ResumeVersion.version_number.desc(), ResumeVersion.created_at.desc())
        .all()
    )
    chosen = next((v for v in versions if v.approved_at is not None), versions[0] if versions else None)
    if chosen is not None:
        run = db.get(ClaudeRun, chosen.claude_run_id)
        docx = final_resume_docx(Path(run.run_dir) / "output") if run is not None else None
        label = f"Draft v{chosen.version_number}"
        label += ", approved" if chosen.approved_at is not None else ", not approved yet"
        reviewed = bool((chosen.review_state or {}).get("working_resume_json"))
        if reviewed and docx is not None and docx.name != APPLIED_DOCX_NAME:
            return ResumeSource(
                version=chosen,
                label=label,
                warning="The reviewed resume could not be built. Open the review and click Apply my review again.",
            )
        if docx is not None and docx.is_file():
            warning = ""
            if versions[0].id != chosen.id:
                warning = f"There is a newer draft, v{versions[0].version_number}, that you have not approved."
            pdf = docx.with_suffix(".pdf")
            return ResumeSource(docx, pdf if pdf.is_file() else None, chosen, label, warning)
    wanted = external_id(job)
    docx = forms.choose_resume_file(wanted, profile, suffix=".docx") if wanted else None
    pdf = forms.choose_resume_file(wanted, profile, suffix=".pdf") if wanted else None
    if docx is None and pdf is None:
        return ResumeSource()
    return ResumeSource(docx, pdf, None, "Exported file")


def _stored(db: Session, job_id: str, kind: str) -> Optional[ApplicationFile]:
    return (
        db.query(ApplicationFile)
        .filter(ApplicationFile.job_id == job_id, ApplicationFile.kind == kind)
        .order_by(ApplicationFile.created_at.desc())
        .first()
    )


def edited_file(db: Session, job_id: str) -> Optional[ApplicationFile]:
    return _stored(db, job_id, EDITED)


def sent_file(db: Session, job_id: str) -> Optional[ApplicationFile]:
    return _stored(db, job_id, SENT)


def stored_path(row: ApplicationFile) -> Path:
    """The file behind a row, which must lie inside the folder for them."""
    root = files_root().resolve()
    path = (root / row.path).resolve()
    if root not in path.parents:
        raise ApplyKitError("That file is outside the application files folder.", 404)
    return path


def _can_make_pdf() -> bool:
    return pdf_enabled() and find_soffice() is not None


def list_resume_files(source: ResumeSource, edited: Optional[ApplicationFile]) -> list[dict[str, str]]:
    """The resume files on offer, the one to send first."""
    name = candidate_name()
    found: list[dict[str, str]] = []

    def add(key: str, label: str) -> None:
        suffix = "." + key.rsplit("_", 1)[-1]
        found.append({"key": key, "name": resume_file_name(name, suffix), "label": label})

    if edited is not None and stored_path(edited).is_file():
        is_pdf = edited.path.endswith(".pdf")
        if is_pdf or _can_make_pdf():
            add("edited_pdf", "Your edited copy")
        if not is_pdf:
            add("edited_docx", "Your edited copy")
    if source.pdf is not None or (source.docx is not None and _can_make_pdf()):
        add("pdf", source.label)
    if source.docx is not None:
        add("docx", source.label)
    return found


def resume_file(db: Session, job: Job, key: str, profile: dict[str, Any]) -> tuple[Path, str]:
    """The file for one of :data:`RESUME_KEYS`, made if need be, and its name."""
    if key not in RESUME_KEYS:
        raise ApplyKitError("There is no such file.", 404)
    path: Optional[Path] = None
    if key.startswith("edited"):
        row = edited_file(db, job.id)
        stored = stored_path(row) if row is not None else None
        if stored is not None and stored.is_file():
            if stored.suffix == f".{key.rsplit('_', 1)[-1]}":
                path = stored
            elif key == "edited_pdf":
                made = stored.with_suffix(".pdf")
                path = made if made.is_file() else (render_pdf(stored) if pdf_enabled() else None)
    else:
        source = resume_source(db, job, profile)
        if key == "docx":
            path = source.docx
        elif source.version is not None and source.docx is not None:
            # Made again when the DOCX is newer; ``None`` when that fails, so
            # an out-of-date PDF is never handed out.
            path = ensure_resume_pdf(source.docx.parent)
        else:
            path = source.pdf or (
                render_pdf(source.docx) if source.docx is not None and pdf_enabled() else None
            )
    if path is None or not path.is_file():
        what = "PDF could not be made. Use the Word file." if key.endswith("pdf") else "file is not there any more."
        raise ApplyKitError(f"The {what}", 404)
    return path, resume_file_name(candidate_name(), path.suffix)


# --------------------------------------------------------------------------
# Files kept for a job


def _checked_suffix(filename: str, data: bytes) -> str:
    """``.pdf`` or ``.docx``, by what the file holds and not only by its name."""
    if not data:
        raise ApplyKitError("The file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ApplyKitError(f"The file is over {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.", 413)
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".pdf" and data[:1024].lstrip().startswith(b"%PDF-"):
        return suffix
    if suffix == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                unpacked = sum(item.file_size for item in archive.infolist())
                if "word/document.xml" in archive.namelist() and unpacked <= MAX_UNPACKED_BYTES:
                    return suffix
        except zipfile.BadZipFile:
            pass
    raise ApplyKitError("Choose a PDF or a Word (.docx) file. This one could not be read as either.")


def _write(job_id: str, kind: str, suffix: str, data: bytes) -> str:
    relative = Path(uuid.UUID(job_id).hex if _is_uuid(job_id) else hashlib.sha256(job_id.encode()).hexdigest())
    relative = relative / f"{kind}-{uuid.uuid4().hex}{suffix}"
    target = files_root() / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return relative.as_posix()


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _remove_files(row: ApplicationFile) -> None:
    path = stored_path(row)
    path.unlink(missing_ok=True)
    if row.kind == EDITED:
        # A PDF made from an uploaded Word file sits beside it.
        path.with_suffix(".pdf").unlink(missing_ok=True)


def _drop(db: Session, rows: list[ApplicationFile]) -> None:
    """Forget ``rows``, and delete their files once that is saved."""
    for row in rows:
        db.delete(row)
    db.commit()
    for row in rows:
        _remove_files(row)


def save_edited(db: Session, job: Job, filename: str, data: bytes) -> ApplicationFile:
    suffix = _checked_suffix(filename, data)
    old = db.query(ApplicationFile).filter_by(job_id=job.id, kind=EDITED).all()
    row = ApplicationFile(
        job_id=job.id,
        kind=EDITED,
        name=Path(filename.replace("\\", "/")).name[:255],
        path=_write(job.id, EDITED, suffix, data),
        sha256=hashlib.sha256(data).hexdigest(),
        size=len(data),
        source="uploaded",
    )
    db.add(row)
    db.flush()
    _drop(db, old)
    db.refresh(row)
    return row


def delete_edited(db: Session, job: Job) -> None:
    _drop(db, db.query(ApplicationFile).filter_by(job_id=job.id, kind=EDITED).all())


@dataclass
class Snapshot:
    """A resume file's contents, read before anything is recorded."""

    data: bytes
    name: str
    suffix: str
    source: str
    version_id: Optional[str]


def snapshot(db: Session, job: Job, key: str, profile: dict[str, Any]) -> Snapshot:
    path, name = resume_file(db, job, key, profile)
    source = resume_source(db, job, profile)
    edited = key.startswith("edited")
    return Snapshot(
        data=path.read_bytes(),
        name=name,
        suffix=path.suffix.lower(),
        source="Your edited copy" if edited else source.label,
        version_id=source.version.id if source.version is not None else None,
    )


def record_sent(db: Session, application: Application, shot: Snapshot) -> ApplicationFile:
    """Keep the exact file sent with ``application``, in place of an earlier record.

    The application then points at the draft the file came from. What it
    pointed at before is kept, so :func:`forget_sent` can put it back.
    """
    old = db.query(ApplicationFile).filter_by(application_id=application.id, kind=SENT).all()
    previous = old[0].previous_version_id if old else application.resume_version_id
    row = ApplicationFile(
        job_id=application.job_id,
        application_id=application.id,
        kind=SENT,
        name=shot.name,
        path=_write(application.job_id, SENT, shot.suffix, shot.data),
        sha256=hashlib.sha256(shot.data).hexdigest(),
        size=len(shot.data),
        source=shot.source,
        resume_version_id=shot.version_id,
        previous_version_id=previous,
    )
    db.add(row)
    application.resume_version_id = shot.version_id or previous
    db.flush()
    _drop(db, old)
    db.refresh(row)
    return row


def forget_sent(db: Session, application: Application) -> None:
    rows = db.query(ApplicationFile).filter_by(application_id=application.id, kind=SENT).all()
    if rows:
        application.resume_version_id = rows[0].previous_version_id
        _drop(db, rows)


def remove_all_files() -> None:
    """Delete every kept file; for a reset, which backs the database up first."""
    shutil.rmtree(files_root(), ignore_errors=True)


# --------------------------------------------------------------------------
# The rest of the form


def form_document(db: Session, job: Job, source: ResumeSource) -> tuple[Optional[Path], str]:
    """The Word file to read work history from, and a warning when it is not
    the file being sent (an edited PDF cannot be read back)."""
    edited = edited_file(db, job.id)
    if edited is not None:
        path = stored_path(edited)
        if path.suffix == ".docx" and path.is_file():
            try:
                if forms.parse_resume_docx(path):
                    return path, ""
            except Exception:  # a file another program wrote may hold anything
                pass
        return source.docx, (
            "Work history below comes from the app's own draft, not from your edited copy. "
            "Check that they say the same."
        )
    return source.docx, ""


def form_facts(docx: Optional[Path], profile: dict[str, Any]) -> dict[str, Any]:
    boxes: list[dict[str, Any]] = []
    warnings: list[str] = []
    if docx is not None:
        try:
            boxes, warnings = forms.build_work_experience(forms.parse_resume_docx(docx), profile)
        except Exception:
            warnings = ["The resume's work history could not be read."]
    return {
        "personal": profile.get("personal") or {},
        "links": profile.get("links") or {},
        "work_experience": boxes,
        "education": profile.get("education") or [],
        "languages": profile.get("languages") or [],
        "skills": profile.get("skills") or [],
        "warnings": warnings,
    }
