from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .job_boards import mask_token


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _decode_json_object(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    """Decode a JSON-as-TEXT column into a dict, tolerating null/invalid data.

    Returns ``None`` when ``raw`` is falsy or does not parse to a JSON object.
    Shared by the model properties that surface JSON-text columns (SQLite has
    no native JSON type).
    """
    if not raw:
        return None
    try:
        decoded = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return decoded if isinstance(decoded, dict) else None


# Status string constants. Kept as module-level tuples (not Enum) because SQLite
# stores them as TEXT and we want to keep migrations simple.
CLAUDE_RUN_STATUSES = ("created", "running", "completed", "failed", "imported")
REVISION_FEEDBACK_STATUSES = ("created", "used", "superseded")
APPLICATION_STATUSES = (
    "draft",
    "generated",
    "approved",
    "submitted",
    "response_received",
    "rejected",
    "interview",
    "offer",
    "withdrawn",
)
# Job fit scoring: verdict vocabulary and requirement importance labels.
FIT_VERDICTS = ("strong", "possible", "stretch", "skip")
FIT_IMPORTANCE = ("required", "preferred")
FIT_MAX_REASONS = 5
# ``manual`` and ``scheduled`` are board runs; ``import`` is an operator import
# and ``alert_check`` a check of the LinkedIn job-alert emails.
DISCOVERY_BOARD_RUN_TRIGGERS = ("manual", "scheduled")
DISCOVERY_RUN_TRIGGERS = DISCOVERY_BOARD_RUN_TRIGGERS + ("import", "alert_check")
DISCOVERY_RUN_STATUSES = ("running", "completed", "failed")
EMAIL_CLASSIFIED_STATUSES = (
    "confirmation",
    "rejection",
    "next_step",
    "offer",
    "other",
)
# Per-application Gmail tracking state surfaced on ApplicationRead. The full
# vocabulary and derivation rules live in docs/contracts/gmail_integration.md;
# the manual-entry path only emits a subset today, but ``no_match`` and
# ``error`` are pinned here so the future Gmail-poll path can land without a
# contract change.
EMAIL_STATUSES = (
    "not_watching",
    "watching",
    "confirmation_found",
    "email_received",
    "needs_review",
    "classified_rejection",
    "classified_interview",
    "classified_assessment",
    "classified_offer",
    "classified_neutral",
    "no_match",
    "error",
)


class JobCapture(Base):
    __tablename__ = "job_captures"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    source_platform: Mapped[str] = mapped_column(String(64), nullable=False)
    capture_method: Mapped[str] = mapped_column(String(64), nullable=False)
    external_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    # Task 110: ``source_url`` preserves the raw URL the extension shipped
    # so messy collections/search URLs remain recoverable for debugging.
    # ``canonical_url`` is the cleaned form (e.g. LinkedIn
    # ``/jobs/view/<id>``) computed deterministically by
    # ``backend/app/url_canonicalizer.py``. Both are nullable so historical
    # rows load unchanged; new rows always populate them.
    source_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    canonical_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    external_job_id: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    company: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    title: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    location: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    description_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    application_method: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    raw_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Fallback fields populated by the browser extension when LinkedIn's
    # structured selectors do not resolve (task 109). ``page_title`` is the
    # raw <title> tag, ``page_text`` is a bounded visible-text excerpt of
    # <body>, ``selected_text`` is whatever the user had selected on the
    # page at capture time, and ``diagnostics_json`` is a JSON blob the
    # extension fills in with which selectors matched and which fallbacks
    # were used. All four are nullable so existing rows and the chrome
    # capture path that already populates the structured fields keep
    # working unchanged.
    page_title: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    page_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    selected_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    diagnostics_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    user_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    # Set when the user rejects an unconfirmed capture. A dismissed capture is
    # hidden from the default listing and can no longer be confirmed. Nullable
    # so rows that predate the column load unchanged.
    dismissed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Set by a discovery run when the posting's own board no longer lists it;
    # cleared when it is listed again. The row leaves the review list.
    gone_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # A fit score made while the posting waits for review
    # (``app.inbox_shortlist``); copied to the job on confirm.
    fit_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fit_scored_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    fit_scoring_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    @property
    def fit(self) -> Optional[Dict[str, Any]]:
        """Decode ``fit_json`` into a dict, or ``None`` when absent or invalid."""
        return _decode_json_object(self.fit_json)

    created_job: Mapped[Optional["Job"]] = relationship(
        back_populates="source_capture", uselist=False
    )

    @property
    def job_id(self) -> Optional[str]:
        return self.created_job.id if self.created_job is not None else None

    @property
    def diagnostics(self) -> Optional[Dict[str, Any]]:
        """Decode ``diagnostics_json`` for serialization through Pydantic.

        Stored as a JSON string (SQLite has no native JSON type and we
        don't want to pull in a separate column type). Returns ``None``
        when the column is null or contains invalid JSON.
        """
        if not self.diagnostics_json:
            return None
        try:
            decoded = json.loads(self.diagnostics_json)
        except (TypeError, ValueError):
            return None
        return decoded if isinstance(decoded, dict) else None


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    source_platform: Mapped[str] = mapped_column(String(64), nullable=False)
    external_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    # Task 110: ``source_url`` / ``canonical_url`` mirror the equivalent
    # columns on JobCapture so a Job carries both the original captured URL
    # (for debugging) and the clean canonical form (for display and dedup).
    # Both are nullable so historical rows load unchanged.
    source_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    canonical_url: Mapped[Optional[str]] = mapped_column(String(2048), nullable=True)
    external_job_id: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    company: Mapped[str] = mapped_column(String(512), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    location: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    description_text: Mapped[str] = mapped_column(Text, nullable=False)
    application_method: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_from_capture_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("job_captures.id"), nullable=True
    )
    # Task 157 (ADR-011): ordered list of selected evidence-source ids stored
    # as JSON text. NULL on pre-existing rows; always surfaced as list[str]
    # via the ``evidence_source_ids`` property below.
    evidence_selection: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Latest fit score (see ``app.job_fit``). ``fit_json`` holds the full
    # result; the other three columns are copies kept for sorting and lists.
    # All are NULL until the job has been scored.
    fit_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fit_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    fit_verdict: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    fit_scored_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Set (and committed) before a fit-scoring model call and cleared when the
    # call ends. NULL means no scoring under way; see ``app.job_fit``.
    fit_scoring_started_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Why the last scoring call failed; cleared when the next one starts or
    # succeeds. The earlier fit result is kept.
    fit_scoring_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Whether the posting is still up on its site (``app.posting_check``):
    # "open", "closed" or "unknown"; NULL until first checked.
    posting_state: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    posting_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    posting_checked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Set while an application waits to be finished on a computer.
    finish_on_pc_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )

    source_capture: Mapped[Optional[JobCapture]] = relationship(
        back_populates="created_job", foreign_keys=[created_from_capture_id]
    )

    claude_runs: Mapped[list["ClaudeRun"]] = relationship(back_populates="job", cascade="all, delete-orphan")
    resume_versions: Mapped[list["ResumeVersion"]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )
    applications: Mapped[list["Application"]] = relationship(
        back_populates="job", cascade="all, delete-orphan"
    )

    @property
    def evidence_source_ids(self) -> list[str]:
        """Decode ``evidence_selection`` JSON text into a list of string ids.

        Returns an empty list when the column is NULL, empty, or invalid JSON.
        Stale ids are retained; callers resolve them against live sources.
        """
        if not self.evidence_selection:
            return []
        try:
            decoded = json.loads(self.evidence_selection)
        except (TypeError, ValueError):
            return []
        return decoded if isinstance(decoded, list) else []

    @property
    def applied_at(self) -> Optional[datetime]:
        """When this job was applied to: the earliest submitted application."""
        times = [a.submitted_at for a in self.applications if a.submitted_at is not None]
        return min(times) if times else None

    @property
    def fit(self) -> Optional[Dict[str, Any]]:
        """Decode ``fit_json`` into a dict, or ``None`` when absent or invalid."""
        return _decode_json_object(self.fit_json)

    @property
    def fit_scoring(self) -> bool:
        """True while a scoring call is under way (a stale flag does not count)."""
        from .job_fit import is_fit_scoring

        return is_fit_scoring(self.fit_scoring_started_at)


class MasterResume(Base):
    __tablename__ = "master_resumes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    source_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    content_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )


class EvidenceBank(Base):
    __tablename__ = "evidence_banks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    source_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    content_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )


class ClaudeRun(Base):
    __tablename__ = "claude_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("jobs.id"), nullable=False)
    master_resume_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("master_resumes.id"), nullable=False
    )
    evidence_bank_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("evidence_banks.id"), nullable=True
    )
    run_dir: Mapped[str] = mapped_column(String(1024), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="created")
    # ``llm_provider`` records which CLI worker produced the run's artifacts.
    # Per ADR-009 this is persisted on the run so provenance survives the
    # user later changing the application-wide default. Default ``claude_code``
    # preserves the pre-registry behavior for existing rows and for runs
    # that do not opt into a different provider explicitly.
    llm_provider: Mapped[str] = mapped_column(
        String(32), nullable=False, default="claude_code", server_default="claude_code"
    )
    prompt_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    input_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    output_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    job: Mapped[Job] = relationship(back_populates="claude_runs")
    resume_versions: Mapped[list["ResumeVersion"]] = relationship(back_populates="claude_run")


class ResumeVersion(Base):
    __tablename__ = "resume_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("jobs.id"), nullable=False)
    master_resume_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("master_resumes.id"), nullable=False
    )
    claude_run_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("claude_runs.id"), nullable=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    content_markdown: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    docx_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    pdf_path: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    content_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    prompt_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="claude_run")
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Task 113: interactive resume suggestion review. ``suggestions_json``
    # holds the normalized suggestions document
    # (``{target_company, target_job_title, suggestions: [...]}``) imported
    # from ``output/resume_suggestions.json``; per-suggestion ``status`` is
    # mutated in place by the accept/reject/revise endpoints.
    # ``suggestion_review_state`` holds the review working state
    # (``{base_resume_json, working_resume_json, applied_at}``) so the apply
    # step can rebuild a renderable resume from the accepted suggestions.
    # Both are JSON-as-TEXT (SQLite has no native JSON type) and nullable so
    # older rows and one-shot drafts without suggestions load unchanged.
    suggestions_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    suggestion_review_state: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)

    job: Mapped[Job] = relationship(back_populates="resume_versions")
    claude_run: Mapped[Optional[ClaudeRun]] = relationship(back_populates="resume_versions")
    applications: Mapped[list["Application"]] = relationship(back_populates="resume_version")

    @property
    def suggestions(self) -> Optional[Dict[str, Any]]:
        """Decode ``suggestions_json`` into a dict, or ``None`` when absent.

        Stored as a JSON string for the same reason as
        ``JobCapture.diagnostics``: SQLite has no native JSON type. Returns
        ``None`` when the column is null or holds invalid JSON.
        """
        return _decode_json_object(self.suggestions_json)

    @property
    def review_state(self) -> Optional[Dict[str, Any]]:
        """Decode ``suggestion_review_state`` into a dict, or ``None``."""
        return _decode_json_object(self.suggestion_review_state)


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("jobs.id"), nullable=False)
    resume_version_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("resume_versions.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Gmail tracking columns. See docs/contracts/gmail_integration.md.
    # ``gmail_query`` holds an optional user override for the auto-built
    # search query; ``last_gmail_check_at`` records the wall-clock of the
    # most recent Gmail poll attempt. Both are NULL on existing rows and
    # for any application that has not opted into Gmail tracking yet.
    gmail_query: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_gmail_check_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Outcome of the most recent Gmail application-search (task 083). Stores
    # only the small derived label ``"no_match"`` / ``"email_received"`` /
    # ``"error"`` produced by the search endpoint; full candidate metadata
    # is returned in the search response, not persisted here. ``NULL``
    # means "no search has run yet" and falls back to the EmailLink-driven
    # derivation in ``derive_email_status``.
    email_search_state: Mapped[Optional[str]] = mapped_column(
        String(32), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )

    job: Mapped[Job] = relationship(back_populates="applications")
    resume_version: Mapped[Optional[ResumeVersion]] = relationship(back_populates="applications")
    events: Mapped[list["ApplicationEvent"]] = relationship(
        back_populates="application", cascade="all, delete-orphan"
    )
    email_links: Mapped[list["EmailLink"]] = relationship(
        back_populates="application", cascade="all, delete-orphan"
    )
    cover_letter: Mapped[Optional["CoverLetterDraft"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", uselist=False
    )
    interviews: Mapped[list["Interview"]] = relationship(
        back_populates="application", cascade="all, delete-orphan"
    )
    offer: Mapped[Optional["Offer"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", uselist=False
    )


class ApplicationEvent(Base):
    __tablename__ = "application_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    application_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("applications.id"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # The status a user move replaced, so ``undo-move`` can put it back.
    previous_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)

    application: Mapped[Application] = relationship(back_populates="events")


INTERVIEW_KINDS = ("phone", "video", "onsite", "take_home", "other")
INTERVIEW_STATES = ("scheduled", "done", "cancelled")
OFFER_DECISIONS = ("pending", "accepted", "declined")


class CoverLetterDraft(Base):
    """A cover letter and covering email drafted for one application.

    Drafts only (ADR-003): nothing here is ever sent. Written from the
    application's resume version and the job description, so its claims
    rest on a draft that was already evidence-checked (ADR-004).
    ``edited_at`` is set once the user changes the text, and a regenerate
    then needs ``replace_edits``.
    """

    __tablename__ = "cover_letter_drafts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    application_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("applications.id"), nullable=False, unique=True
    )
    resume_version_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    letter_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    email_subject: Mapped[str] = mapped_column(String(200), nullable=False)
    email_body: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    edited_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    application: Mapped[Application] = relationship(back_populates="cover_letter")


class Interview(Base):
    """One interview round the user records for an application."""

    __tablename__ = "interviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    application_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("applications.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="video")
    scheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    with_whom: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="scheduled")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)

    application: Mapped[Application] = relationship(back_populates="interviews")


class Offer(Base):
    """The offer an application received, and what the user decided."""

    __tablename__ = "offers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    application_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("applications.id"), nullable=False, unique=True
    )
    salary: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    equity: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    respond_by: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    decision: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )

    application: Mapped[Application] = relationship(back_populates="offer")


class ApplicationFill(Base):
    """How far the browser extension got filling one job's application form.

    One row per job, keyed by the posting's own id. ``state`` is one of
    ``requested`` (the app asked for a fill and no page has picked it up
    yet), ``filling``, ``needs_you``, ``ready`` (filled up to the point where
    the applicant reviews and submits) and ``error``. It records the form
    being filled, never that anything was submitted: the applicant submits.
    """

    __tablename__ = "application_fills"

    external_job_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    job_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("jobs.id"), nullable=True)
    url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="requested")
    step: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    requested_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )


class ApplicationFile(Base):
    """A resume file kept for a job: ``edited`` (uploaded after changing it
    outside the app) or ``sent`` (the exact file an employer got). ``path`` is
    relative to the application files folder; see ``app.apply_kit``."""

    __tablename__ = "application_files"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("jobs.id"), nullable=False, index=True)
    application_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("applications.id"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    path: Mapped[str] = mapped_column(String(255), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    # In words, where the file came from: "Draft v3, approved".
    source: Mapped[str] = mapped_column(String(128), nullable=False)
    resume_version_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    # What the application pointed at before this file was recorded, for undo.
    previous_version_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class ApplicationQuestion(Base):
    """A question copied from an employer's form, and the answer drafted for it.

    Saved because a phone drops a page left in the background, and the answer
    with it. ``status`` is one of ``application_form``'s ``STATUS_*`` values,
    or ``edited`` once the user changed the answer.
    """

    __tablename__ = "application_questions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("jobs.id"), nullable=False, index=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class RevisionFeedback(Base):
    """User feedback on a prior ResumeVersion, joining that draft to a follow-up ClaudeRun.

    See ADR-008. Storage shape is intentionally a join row, not columns on
    Run or ResumeVersion, so that one draft can collect multiple feedback
    attempts over time. `followup_claude_run_id` is nullable so the row can
    be inserted before / independently of its run; status lifecycle is
    `created -> used | superseded` (run-level failure stays on ClaudeRun,
    per ADR-008's explicit non-rule).
    """

    __tablename__ = "revision_feedbacks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("jobs.id"), nullable=False)
    source_resume_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("resume_versions.id"), nullable=False
    )
    followup_claude_run_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("claude_runs.id"), nullable=True
    )
    feedback_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="created")
    # Who asked: NULL or "user" for the person, "quality_gate" for the one
    # automatic revision of a faulted first draft.
    origin: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)

    job: Mapped[Job] = relationship()
    source_resume_version: Mapped[ResumeVersion] = relationship(
        foreign_keys=[source_resume_version_id]
    )
    followup_claude_run: Mapped[Optional[ClaudeRun]] = relationship(
        foreign_keys=[followup_claude_run_id]
    )


class DiscoverySource(Base):
    """One company job board on the discovery watchlist."""

    __tablename__ = "discovery_sources"
    __table_args__ = (
        UniqueConstraint(
            "provider",
            "board_token",
            name="uq_discovery_sources_provider_board_token",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    board_token: Mapped[str] = mapped_column(String(256), nullable=False)
    company_name: Mapped[str] = mapped_column(String(512), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    last_polled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # The last read filed everything it found: nothing waits for a next one.
    read_in_full: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    # Comeet's company token; NULL for the other providers. It is public but
    # is never returned unmasked, logged or written to a run record.
    api_token: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )

    @property
    def api_token_masked(self) -> Optional[str]:
        """The last four characters of ``api_token``, or ``None`` when unset."""
        return mask_token(self.api_token) if self.api_token else None


DISCOVERY_COUNT_KEYS = (
    "fetched",
    "filtered_out",
    "duplicate",
    "created",
    "over_limit",
)


class DiscoveryRun(Base):
    """One discovery run: a pass over the watchlist, or an intake of postings.

    ``source_results_json`` holds one result object per polled source, or one
    for the whole intake of an import (see
    docs/contracts/job_discovery.md). It deliberately has no foreign key to
    ``discovery_sources``: the run history outlives a deleted source.
    """

    __tablename__ = "discovery_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    trigger: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )
    finished_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    source_results_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    @property
    def source_results(self) -> list:
        """Decode ``source_results_json``; an unreadable value is ``[]``."""
        try:
            decoded = json.loads(self.source_results_json or "[]")
        except (TypeError, ValueError):
            return []
        if not isinstance(decoded, list):
            return []
        return [item for item in decoded if isinstance(item, dict)]

    @property
    def totals(self) -> Dict[str, int]:
        """Sums over the source results, plus ``sources`` and ``errors``."""
        results = self.source_results
        totals = {
            key: sum(int(item.get(key) or 0) for item in results)
            for key in DISCOVERY_COUNT_KEYS
        }
        totals["sources"] = len(results)
        totals["errors"] = sum(1 for item in results if item.get("error_kind"))
        return totals


class ProcessedAlertMessage(Base):
    """A Gmail job-alert message the alert check has finished with.

    Keeps the message id and the time and nothing else (no subject, sender,
    snippet or body), so a processed message is not fetched again.
    """

    __tablename__ = "gmail_alert_messages"

    gmail_message_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now
    )


class AppSetting(Base):
    """Singleton-style key/value store for application-wide settings.

    Used today only for ``default_llm_provider`` (ADR-009 / task 066). The
    table is intentionally a simple key/value shape — not a general-purpose
    feature-flag system — so additional settings, if ever needed, slot in
    without a schema change. ``value`` is TEXT; callers serialize/parse
    typed values themselves.
    """

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )


class EmailLink(Base):
    __tablename__ = "email_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    application_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("applications.id"), nullable=False
    )
    gmail_message_id: Mapped[str] = mapped_column(String(128), nullable=False)
    gmail_thread_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    subject: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    sender: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    snippet: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    received_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    classified_status: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    # Task 093: manual linking metadata. ``match_method`` records whether
    # the link came from the manual-entry UI (``"manual"``), the
    # classifier (``"classifier"``), or the auto-sync top-candidate
    # writer (``"auto"``). ``linked_by_user`` is true when the row was
    # created by an explicit user click. ``match_score`` mirrors the
    # candidate score the manual UI showed at the time of linking.
    # ``evidence_json`` stores the evidence list as JSON text (snippets
    # only — full bodies are never persisted).
    match_method: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    match_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    linked_by_user: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    evidence_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)

    application: Mapped[Application] = relationship(back_populates="email_links")


class CompanyRole(Base):
    """One open role a watched company lists, kept for its referral shortlist.

    Filled by a company scan (``app.company_roles``), apart from the To review
    captures: a role is not a job. ``company_key`` groups a company's roles
    across its boards (NVIDIA's Workday site and jobs.nvidia.com list the same
    JR ids), so one role is one row however many boards list it.
    """

    __tablename__ = "company_roles"
    __table_args__ = (
        UniqueConstraint("company_key", "external_job_id", name="uq_company_roles_company_job"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    company_key: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    company: Mapped[str] = mapped_column(String(512), nullable=False)
    external_job_id: Mapped[str] = mapped_column(String(256), nullable=False)
    # The board that last listed it; kept when that board is removed.
    source_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    title: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    location: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    url: Mapped[str] = mapped_column(String(2048), nullable=False, default="")
    posted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    description_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Why the title screen set it aside; NULL when it was kept.
    screen_reason: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    # Put back on the shortlist by the user after the screen set it aside.
    included: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    fit_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    fit_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    fit_verdict: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    fit_scored_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    fit_scoring_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    fit_scoring_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    # Set when a full scan of its board no longer lists it.
    gone_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Where you are with a referral for it: one of REFERRAL_STAGES, or None
    # when you have not picked it. Kept when the role stops being listed.
    referral_stage: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    referral_stage_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # Your own note: who you asked, what they said.
    referral_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    @property
    def fit(self) -> Optional[Dict[str, Any]]:
        """Decode ``fit_json`` into a dict, or ``None`` when absent or invalid."""
        return _decode_json_object(self.fit_json)


class Contact(Base):
    """Someone you are connected to, from the file LinkedIn gives you (ADR-019).

    Only what matching needs is kept: the email address in the file is not.
    """

    __tablename__ = "contacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    # The profile's address, which names the person across imports.
    linkedin_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True, index=True)
    company: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    position: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    connected_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class Introducer(Base):
    """A connection who offered to introduce you, for LinkedIn's search (ADR-019)."""

    __tablename__ = "introducers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    # LinkedIn's id for the person, from its "Connections of" search filter.
    member_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class Introduction(Base):
    """One ask: a connection of yours, a company, and who they can reach there.

    The names are stored here as text, so an ask outlives a new import.
    """

    __tablename__ = "introductions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # The job it is for; an ask can also be about a company alone.
    job_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True, index=True)
    company: Mapped[str] = mapped_column(String(512), nullable=False)
    # Your connection: the person you write to.
    connector_name: Mapped[str] = mapped_column(String(256), nullable=False)
    # True when your connection works at the company themselves.
    direct: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Whom they could introduce you to; blank when you are asking who they know.
    employee_name: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    employee_position: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="to_ask")
    status_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
