from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Any, Dict, Literal, Optional, Union
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    StringConstraints,
    Tag,
    computed_field,
    field_validator,
    model_validator,
)

from .models import (
    APPLICATION_STATUSES,
    DISCOVERY_RUN_STATUSES,
    DISCOVERY_RUN_TRIGGERS,
    EMAIL_CLASSIFIED_STATUSES,
    EMAIL_STATUSES,
    FIT_IMPORTANCE,
    FIT_MAX_REASONS,
    FIT_VERDICTS,
    REVISION_FEEDBACK_STATUSES,
)
from .job_boards import is_browser_source
from .jsearch import resting as search_resting
from .url_canonicalizer import canonicalize_job_url


class _ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    """Attach UTC to a naive datetime; SQLite returns stored values naive."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


# ---- JobCapture ----

class JobCaptureCreate(BaseModel):
    source_platform: str
    capture_method: str
    external_url: str
    external_job_id: Optional[str] = None
    company: Optional[str] = None
    title: Optional[str] = None
    location: Optional[str] = None
    description_text: str = ""
    application_method: Optional[str] = None
    raw_text: Optional[str] = None
    # Task 109 fallback fields populated by the browser extension when
    # LinkedIn's structured selectors fail to resolve. ``diagnostics`` is a
    # free-form dict the extension fills with which selectors matched and
    # which fallbacks were exercised; the router serializes it to JSON
    # before storing.
    page_title: Optional[str] = None
    page_text: Optional[str] = None
    selected_text: Optional[str] = None
    diagnostics: Optional[Dict[str, Any]] = None
    captured_at: Optional[datetime] = None


class JobCaptureRead(_ORMModel):
    id: str
    source_platform: str
    capture_method: str
    external_url: str
    # Task 110: ``source_url`` is the raw URL the extension captured;
    # ``canonical_url`` is the deterministically cleaned form. Both are
    # nullable so historical captures (pre-canonicalizer) still serialize.
    source_url: Optional[str] = None
    canonical_url: Optional[str] = None
    external_job_id: Optional[str]
    company: Optional[str]
    title: Optional[str]
    location: Optional[str]
    description_text: str
    application_method: Optional[str]
    raw_text: Optional[str]
    page_title: Optional[str] = None
    page_text: Optional[str] = None
    selected_text: Optional[str] = None
    diagnostics: Optional[Dict[str, Any]] = Field(default=None)
    captured_at: datetime
    user_confirmed: bool
    created_at: datetime
    dismissed_at: Optional[datetime] = None
    gone_at: Optional[datetime] = None
    job_id: Optional[str] = None

    @field_validator("dismissed_at", "gone_at")
    @classmethod
    def _dismissed_at_utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        return _as_utc(value)


class JobCaptureCreateResponse(JobCaptureRead):
    """Response shape for POST /captures.

    Extends JobCaptureRead so the extension can act on the auto-confirm
    outcome without a follow-up round trip: ``auto_confirmed`` tells the
    popup whether to surface an "Open job workspace" link, ``job_id`` is
    populated for both freshly created and reused (dedup-by-url) jobs,
    and ``job_reused`` distinguishes the two so the popup can say "Job
    created" vs "Job already exists". ``filled_in`` is true when the request
    updated an existing software-filed capture (discovery, import or alert)
    in place instead of inserting a new row.
    """

    auto_confirmed: bool = False
    job_reused: bool = False
    filled_in: bool = False


class JobCaptureConfirm(BaseModel):
    company: Optional[str] = None
    title: Optional[str] = None
    location: Optional[str] = None
    external_url: Optional[str] = None
    description_text: Optional[str] = None
    application_method: Optional[str] = None


# ---- Job ----

class JobCreate(BaseModel):
    source_platform: str
    external_url: Optional[str] = None
    external_job_id: Optional[str] = None
    company: str
    title: str
    location: Optional[str] = None
    description_text: str
    application_method: Optional[str] = None
    created_from_capture_id: Optional[str] = None


class FitRequirement(BaseModel):
    requirement: str
    importance: Literal[*FIT_IMPORTANCE]
    skill: str


class SkippedInput(BaseModel):
    """An input that was not sent to the model, and why."""

    input: str
    # Plain string so a reason added later never invalidates a stored fit.
    reason: str


class JobFitMeta(BaseModel):
    provider: str
    model: Optional[str] = None
    dry_run: bool
    # The verdict the model gave before a dealbreaker hit forced ``skip``.
    model_verdict: Literal[*FIT_VERDICTS]
    dealbreakers_supplied: bool
    # Names of inputs that were cut to fit the prompt cap.
    truncated_inputs: list[str]
    # File name (no folder) of the master resume that was sent, if any.
    master_resume: Optional[str] = None
    # Inputs that were not sent, with a short reason each. Absent in fits
    # stored before this field existed.
    skipped_inputs: list[SkippedInput] = Field(default_factory=list)


class JobFit(BaseModel):
    """Stored fit result for one job."""

    score: int = Field(strict=True, ge=0, le=100)
    verdict: Literal[*FIT_VERDICTS]
    dealbreakers_hit: list[str]
    matched_requirements: list[FitRequirement]
    missing_requirements: list[FitRequirement]
    reasons: list[str] = Field(max_length=FIT_MAX_REASONS)
    scored_at: datetime
    meta: JobFitMeta

    @field_validator("scored_at")
    @classmethod
    def _scored_at_utc(cls, value: datetime) -> datetime:
        return _as_utc(value)


class JobRead(_ORMModel):
    id: str
    source_platform: str
    external_url: Optional[str]
    # Task 110: same canonical/source URL pair surfaced by JobCaptureRead.
    source_url: Optional[str] = None
    canonical_url: Optional[str] = None
    external_job_id: Optional[str]
    company: str
    title: str
    location: Optional[str]
    description_text: str
    application_method: Optional[str]
    created_from_capture_id: Optional[str]
    created_at: datetime
    updated_at: datetime
    fit_score: Optional[int] = None
    fit_verdict: Optional[str] = None
    fit_scored_at: Optional[datetime] = None
    fit: Optional[JobFit] = None
    # Set while a fit-scoring call is under way; ``fit_scoring`` is false for a
    # flag older than ``job_fit.FIT_SCORING_STALE_AFTER``.
    fit_scoring_started_at: Optional[datetime] = None
    fit_scoring: bool = False
    # Why the last scoring call failed, while no newer call has started or
    # succeeded.
    fit_scoring_error: Optional[str] = None
    # Whether the posting is still up ("open", "closed", "unknown"; null until
    # checked), and when this job was applied to (null if it was not).
    posting_state: Optional[str] = None
    posting_note: Optional[str] = None
    posting_checked_at: Optional[datetime] = None
    applied_at: Optional[datetime] = None
    # Set while the application waits to be finished on a computer.
    finish_on_pc_at: Optional[datetime] = None

    @field_validator(
        "fit_scored_at", "fit_scoring_started_at", "posting_checked_at", "applied_at", "finish_on_pc_at"
    )
    @classmethod
    def _fit_scored_at_utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        return _as_utc(value)

    @field_validator("fit", mode="before")
    @classmethod
    def _fit_tolerant(cls, value: Any) -> Any:
        """Drop a stored fit that no longer validates instead of failing reads."""
        if value is None or isinstance(value, JobFit):
            return value
        try:
            return JobFit.model_validate(value)
        except ValueError:
            return None


# ---- Job evidence selection (task 157, ADR-011) ----

class JobEvidenceSelectionRead(BaseModel):
    """Persisted evidence-source selection for a job workspace."""

    evidence_source_ids: list[str]


class JobEvidenceSelectionUpdate(BaseModel):
    """Write payload for updating a job's persisted evidence-source selection."""

    evidence_source_ids: list[str]


# ---- MasterResume ----

class MasterResumeCreate(BaseModel):
    name: str
    source_path: Optional[str] = None
    content_markdown: str


class MasterResumeRead(_ORMModel):
    id: str
    name: str
    source_path: Optional[str]
    content_markdown: str
    created_at: datetime
    updated_at: datetime
    # ``source`` distinguishes database-backed rows from filesystem
    # discoveries (``candidate_context/master_resumes/``). ``source_format``
    # is the lowercase extension for filesystem entries (``docx``, ``md``,
    # ``txt``) and ``None`` for database rows. ``is_demo`` flags the seeded
    # demo record so the UI can sort real files ahead of it.
    source: str = "database"
    source_format: Optional[str] = None
    is_demo: bool = False


# ---- File import (task 121) ----

class FileImportResult(BaseModel):
    """Metadata for a file imported into an app-managed candidate folder.

    Returned by the master-resume and evidence file-import endpoints. The
    imported file is copied into ``candidate_context/`` so the app owns a
    stable copy; ``stored_path`` is the project-relative managed path and
    ``original_filename`` preserves the name the user uploaded. ``id`` is
    the filesystem-discovery id so the frontend can immediately reference
    the imported source.
    """

    id: str
    name: str
    source_type: str
    source_format: str
    original_filename: str
    stored_path: str
    imported_at: datetime


# ---- EvidenceBank ----

class EvidenceBankCreate(BaseModel):
    name: str
    source_path: Optional[str] = None
    content_markdown: str


class EvidenceBankRead(_ORMModel):
    id: str
    name: str
    source_path: Optional[str]
    content_markdown: str
    created_at: datetime
    updated_at: datetime


# ---- EvidenceSource ----

# Supported ``source_type`` values surfaced to the API. The list is
# intentionally short — adding a new type means adding a new subfolder to
# ``evidence_source_discovery.SUBFOLDER_SOURCE_TYPES`` (and probably a UI
# badge) rather than introducing a parallel storage shape.
EVIDENCE_SOURCE_TYPES = (
    "evidence_bank",
    "resume_variant",
    "master_resume",
    "project_note",
    "candidate_note",
    "other",
)


class EvidenceSourceRead(BaseModel):
    """Selector-shaped view of a tailoring run evidence source.

    Combines database-backed ``EvidenceBank`` rows and filesystem
    discoveries from ``candidate_context/`` under a single shape so the
    frontend's multi-select picker can render both kinds with a uniform
    badge set. ``source`` is ``"database"`` for DB rows and
    ``"filesystem"`` for discoveries; ``source_path`` is only set for
    filesystem entries. ``is_demo`` flags the seeded demo evidence bank
    so the UI can push it below real files.
    """

    id: str
    name: str
    source_type: str
    source_format: Optional[str] = None
    source: str
    source_path: Optional[str] = None
    updated_at: datetime
    is_demo: bool = False


# ---- Application ----

class ApplicationCreate(BaseModel):
    job_id: str
    resume_version_id: Optional[str] = None
    status: str = Field(default="draft")


class EmailLinkRead(_ORMModel):
    id: str
    application_id: str
    gmail_message_id: str
    gmail_thread_id: Optional[str]
    subject: Optional[str]
    sender: Optional[str]
    snippet: Optional[str] = None
    received_at: Optional[datetime]
    classified_status: Optional[str]
    confidence: Optional[float]
    match_method: Optional[str] = None
    match_score: Optional[float] = None
    linked_by_user: bool = False
    evidence: Optional[list[Dict[str, Any]]] = None
    created_at: datetime


class EmailLinkCreate(BaseModel):
    gmail_message_id: str = Field(min_length=1)
    gmail_thread_id: Optional[str] = None
    subject: Optional[str] = None
    sender: Optional[str] = None
    snippet: Optional[str] = None
    received_at: Optional[datetime] = None
    classified_status: str
    confidence: Optional[float] = None


class ApplicationRead(_ORMModel):
    id: str
    job_id: str
    resume_version_id: Optional[str]
    status: str
    submitted_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    timeline_stage: str
    last_email_link: Optional[EmailLinkRead] = None
    email_link_count: int = 0
    # Richer dashboard fields. All are derived server-side from the
    # existing status/submitted_at/email_links/resume_version data so no
    # schema migration is required.
    submission_status: str = "not_submitted"
    email_status: str = "not_watching"
    next_action: str = ""
    latest_run_id: Optional[str] = None
    latest_run_status: Optional[str] = None
    last_email_at: Optional[datetime] = None
    # Gmail tracking surface. See docs/contracts/gmail_integration.md.
    # ``gmail_query`` and ``last_gmail_check_at`` mirror persisted columns
    # on Application; the rest are derived from the most recent attached
    # EmailLink (``latest_email_snippet`` and ``latest_email_evidence``
    # are reserved for the future Gmail-poll path and are always null
    # today).
    gmail_query: Optional[str] = None
    last_gmail_check_at: Optional[datetime] = None
    last_matched_email_at: Optional[datetime] = None
    matched_email_count: int = 0
    latest_email_subject: Optional[str] = None
    latest_email_from: Optional[str] = None
    latest_email_snippet: Optional[str] = None
    latest_email_classification: Optional[str] = None
    latest_email_confidence: Optional[float] = None
    latest_email_evidence: Optional[str] = None


APPLICATION_STATUS_SET = set(APPLICATION_STATUSES)
EMAIL_CLASSIFIED_STATUS_SET = set(EMAIL_CLASSIFIED_STATUSES)
EMAIL_STATUS_SET = frozenset(EMAIL_STATUSES)


# ---- ApplicationEvent ----

class ApplicationEventCreate(BaseModel):
    event_type: str
    notes: Optional[str] = None
    source: Optional[str] = None


class ApplicationEventRead(_ORMModel):
    id: str
    application_id: str
    event_type: str
    event_time: datetime
    notes: Optional[str]
    source: Optional[str]
    created_at: datetime


# ---- File open ----

class FileOpenRequest(BaseModel):
    path: Optional[str] = None
    resume_version_id: Optional[str] = None


# ---- ClaudeRun ----

class WritingBrief(BaseModel):
    """The "before writing" step: how the first draft should read."""

    tone: Optional[Literal["plain", "warm", "formal"]] = None
    language: Optional[str] = Field(default=None, max_length=40)
    notes: Optional[str] = Field(default=None, max_length=2000)
    # Page limit for this draft; omitted, the Settings default applies.
    pages: Optional[Literal[1, 2]] = None


class ClaudeRunCreate(BaseModel):
    job_id: str
    # Optional tone, language and notes for this draft. Staged as
    # ``input/writing_brief.md``; never a source of facts (ADR-004).
    writing_brief: Optional[WritingBrief] = None
    # Omitted: the run uses the defaults of ``app.tailoring_defaults`` — the
    # resume content file and, unless evidence is named here, every evidence
    # file.
    master_resume_id: Optional[str] = None
    # ``evidence_bank_id`` is the legacy single-source field — preserved
    # so older clients (and the existing tests/demo seed) keep working.
    # When ``evidence_source_ids`` is also supplied, it is merged in as
    # a first entry; callers that send both are not ambiguous, they are
    # additive. A future task may deprecate the singular form.
    evidence_bank_id: Optional[str] = None
    evidence_source_ids: Optional[list[str]] = None
    # Optional provider override. When omitted the route falls back to the
    # application-wide default (currently stubbed to ``claude_code``;
    # task 066 wires it to a persisted setting). Unknown ids are rejected
    # at the route layer against the provider registry, not by this schema,
    # so the error returns a clean 400 with a registry-aware message.
    llm_provider: Optional[str] = None


class ClaudeRunRead(_ORMModel):
    id: str
    job_id: str
    master_resume_id: str
    evidence_bank_id: Optional[str]
    run_dir: str
    status: str
    llm_provider: str
    prompt_hash: Optional[str]
    input_hash: Optional[str]
    output_hash: Optional[str]
    created_at: datetime
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    error_message: Optional[str]
    # Multi-source selections live in metadata.json (not on the DB
    # row), so this is best-effort: the router populates it after the
    # ClaudeRun is created; older runs without the field default to [].
    evidence_source_ids: list[str] = []
    # Provider trace (task 129). Both fields live on disk in the run
    # directory (``metadata.json`` summary + ``provider_trace.json``), not
    # on the DB row, so the router attaches them after load. Older runs
    # without a trace report ``None`` / ``[]``. ``provider_trace`` rows carry
    # compact fields at the top level and advanced/technical fields under a
    # nested ``details`` block; no credentials are ever included.
    provider_summary: Optional[Dict[str, Any]] = None
    provider_trace: list[Dict[str, Any]] = []
    # ``auto`` or ``word_handoff``, read from ``metadata.json``. Only ``auto``
    # runs are started and imported by the server without the operator.
    tailoring_method: Optional[str] = None


# ---- LLMProvider ----


class LLMProviderRead(BaseModel):
    """Read shape for the provider registry listing endpoint (ADR-009).

    Returned by ``GET /llm-providers`` so the frontend can render a
    selector without having to embed the registry. Only fields that are
    safe to surface to the UI live here — the argv builder and the
    prompt-delivery sentinel stay server-side.
    """

    id: str
    display_name: str
    default_binary: str
    binary_env_var: str


class ClaudeRunLogRead(BaseModel):
    """Tail of recent ``run.log`` lines for live progress polling.

    Empty ``lines`` means either the run hasn't started writing yet or the
    log file does not exist; either way the UI should show its "waiting"
    state instead of an error. ``truncated`` signals the log is longer than
    the returned tail.
    """

    run_id: str
    lines: list[str]
    truncated: bool


class ClaudeRunProgressRead(BaseModel):
    """Tail of recent user-facing progress events from ``progress/progress.log``.

    Separate from ``ClaudeRunLogRead`` so the UI can show plain-language
    phase events (and worker heartbeats) as the default ``Recent activity``
    feed without having to filter the technical ``run.log`` stream. Empty
    ``lines`` means the worker has not started writing yet — the UI should
    keep its "waiting" state or fall back to the technical log if it has
    user-facing material to show.
    """

    run_id: str
    lines: list[str]
    truncated: bool


class ClaudeRunRecruiterReviewRead(BaseModel):
    """Contents of the recruiter review file for a run, when present.

    ``available`` is False (and ``content`` is None) when the file has
    not been written yet — the UI shows a "review not produced" hint
    rather than treating the absence as an error.
    """

    run_id: str
    available: bool
    content: Optional[str] = None
    path: Optional[str] = None


# ---- Resume export (task 122) ----


class RunArtifactExportFileRead(BaseModel):
    """One file copied into a managed export folder.

    ``name`` is the file's name inside the export folder (the DOCX carries
    the human-readable export name; audits keep their stable names);
    ``source`` is the project-relative path of the run artifact it was
    copied from.
    """

    name: str
    source: str


class RunExportRead(BaseModel):
    """Result of copying a run's artifacts into the managed exports folder.

    ``export_dir`` is the project-relative export subfolder; ``files`` lists
    every artifact copied into it.
    """

    ok: bool
    export_dir: str
    files: list[RunArtifactExportFileRead] = []


# ---- Activity center (task 117) ----


class ActivityItemRead(BaseModel):
    """A single row in the sidebar activity center.

    The bottom-left activity component is intentionally domain-agnostic: it
    renders whatever items this endpoint emits without knowing about runs,
    captures, or applications. ``group`` ("running" / "attention" /
    "recent") drives which section the item lands in; ``href`` is a ready
    frontend route so the component can link straight to the relevant
    detail page. ``status`` is the normalized lifecycle label
    ("running" / "failed" / "attention" / "completed") used only for the
    coloured status dot.
    """

    id: str
    type: str
    status: str
    group: str
    title: str
    subtitle: Optional[str] = None
    detail: Optional[str] = None
    started_at: Optional[datetime] = None
    href: str


class ActivitySummaryRead(BaseModel):
    """Compact counts the collapsed activity center renders without opening.

    ``running_count`` powers the "N running" label, ``attention_count`` the
    "N need attention" label (failed runs plus pending captures), and
    ``pending_capture_count`` is surfaced separately so the nav can decide
    whether to show the demoted Captures inbox link.
    """

    running_count: int = 0
    attention_count: int = 0
    pending_capture_count: int = 0


class ActivityRead(BaseModel):
    """Unified activity feed for the sidebar activity center."""

    summary: ActivitySummaryRead
    items: list[ActivityItemRead] = []


# ---- ResumeVersion ----

class ResumeVersionRead(_ORMModel):
    id: str
    job_id: str
    master_resume_id: str
    claude_run_id: Optional[str]
    version_number: int
    content_markdown: Optional[str]
    docx_path: Optional[str]
    pdf_path: Optional[str]
    content_hash: Optional[str]
    prompt_hash: Optional[str]
    source: str
    approved_at: Optional[datetime]
    created_at: datetime


# ---- Resume Suggestions (task 113) ----


class EvidenceRefRead(BaseModel):
    """A single piece of evidence backing a suggestion."""

    source: str = ""
    quote: str = ""


class ResumeSuggestionRead(BaseModel):
    """One section-level suggestion in the interactive review surface.

    Shapes the normalized suggestion stored in
    ``ResumeVersion.suggestions_json``. ``status`` walks the
    ``pending -> accepted | rejected | revised`` lifecycle;
    ``revision_instruction`` is the free-text captured by "Ask to revise"
    (empty until the user requests one).
    """

    id: str
    section_id: str
    # Entry / bullet targeting for bullet- and entry-level operations (v2
    # contract). Null on section-level suggestions.
    entry_id: Optional[str] = None
    bullet_index: Optional[int] = None
    section_heading: str = ""
    operation: str
    current_text: str = ""
    suggested_text: str = ""
    reason: str
    evidence_refs: list[EvidenceRefRead] = []
    ats_keywords: list[str] = []
    # ``high``/``medium``/``low`` under the v2 contract; legacy drafts may
    # carry a numeric confidence in [0, 1], so accept either form.
    confidence: Optional[Union[str, float]] = None
    risk: str = "medium"
    status: str = "pending"
    revision_instruction: str = ""


class ResumeSuggestionsRead(BaseModel):
    """The full suggestions surface for a resume version."""

    resume_version_id: str
    target_company: str = ""
    target_job_title: str = ""
    suggestions: list[ResumeSuggestionRead] = []
    # Review working state. ``applied_at`` is set once the user applies the
    # accepted suggestions; ``has_working_resume`` tells the UI whether an
    # applied structured resume exists to preview/download.
    applied_at: Optional[datetime] = None
    has_working_resume: bool = False
    # Entries you chose to leave out; applied with the suggestions.
    removed_entries: list["RemovedEntry"] = []
    # Task 114: the structured resume documents backing the review
    # workspace. ``base_resume`` is the tailored resume captured at import
    # (``tailored_resume.json`` schema); ``working_resume`` is the rebuilt
    # document once accepted suggestions have been applied. Both let the
    # frontend render a real document preview instead of a card list. They
    # are optional so pre-task-114 drafts still load.
    base_resume: Optional[Dict[str, Any]] = None
    working_resume: Optional[Dict[str, Any]] = None


class SuggestionReviseRequest(BaseModel):
    instruction: str = Field(min_length=1)


class RemovedEntry(BaseModel):
    """An entry (a job or project block) left out of the resume you send."""

    section_id: str = Field(min_length=1, max_length=200)
    entry_id: str = Field(min_length=1, max_length=200)


class EntryRemovalRequest(RemovedEntry):
    removed: bool = True


class ApplySuggestionsRead(BaseModel):
    """Result of rebuilding the working resume from accepted suggestions."""

    resume_version_id: str
    applied_at: datetime
    accepted_count: int
    working_resume: Optional[Dict[str, Any]] = None


# ---- RevisionFeedback ----

# Request body shape for the (future, task 045) endpoint at
# POST /api/resume-versions/{resume_version_id}/revision-feedback.
# The source ResumeVersion is supplied via the path, not the body.
# `structured_flags` is accepted here but not persisted as a column;
# the endpoint renders it into runs/<run_id>/input/revision_feedback.md
# as frontmatter, per ADR-008.
class RevisionFeedbackCreate(BaseModel):
    feedback_markdown: str = Field(min_length=1)
    structured_flags: Optional[Dict[str, Any]] = None
    # Optional additional evidence to stage on the revision run alongside
    # the original evidence sources. Each id is resolved through the same
    # database + filesystem discovery path used for first-draft runs (see
    # ``backend/app/routers/runs.py``). The field is accepted even when no
    # additional evidence is wanted — callers may send an empty list or
    # omit the key entirely.
    additional_evidence_source_ids: Optional[list[str]] = None
    # A new page limit for the revision; omitted, it keeps the source draft's.
    page_target: Optional[Literal[1, 2]] = None


class RevisionFeedbackRead(_ORMModel):
    id: str
    job_id: str
    source_resume_version_id: str
    followup_claude_run_id: Optional[str]
    feedback_markdown: str
    status: str
    origin: Optional[str] = None
    created_at: datetime


REVISION_FEEDBACK_STATUS_SET = set(REVISION_FEEDBACK_STATUSES)


# ---- Discovery ----

DiscoveryProvider = Literal["greenhouse", "lever", "ashby", "comeet", "workday", "eightfold", "amazon", "jsearch", "wpjobmanager", "deloitte"]


class DiscoverySourceRead(_ORMModel):
    id: str
    provider: DiscoveryProvider
    board_token: str
    company_name: str
    enabled: bool
    last_polled_at: Optional[datetime] = None
    last_error: Optional[str] = None
    read_in_full: Optional[bool] = Field(default=None, exclude=True)
    created_at: datetime
    updated_at: datetime
    # Comeet only: the last four characters of the company token, never all of it.
    api_token_masked: Optional[str] = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def browser(self) -> bool:
        """Read by the browser extension, because the site turns programs away."""
        return is_browser_source(self.provider, self.board_token)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def resting(self) -> bool:
        """Read too recently for the next run to read it again."""
        return search_resting(self, datetime.now(timezone.utc))

    @field_validator("last_polled_at", "created_at", "updated_at")
    @classmethod
    def _utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        return _as_utc(value)


class DiscoverySourceCreate(BaseModel):
    """Explicit fields, or ``board_url`` from which provider and token derive.

    ``api_token`` (the Comeet company token) is checked in the router, not by a
    validator here, because a validation error would echo the rejected value.
    """

    provider: Optional[DiscoveryProvider] = None
    board_token: Optional[str] = None
    api_token: Optional[str] = None
    company_name: Optional[str] = None
    board_url: Optional[str] = None
    enabled: bool = True


class DiscoverySourceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: Optional[bool] = None
    company_name: Optional[str] = None
    # Declared only so the router can refuse it without echoing the value.
    api_token: Optional[object] = None


def _clean_entries(values: list[str]) -> list[str]:
    return [item.strip() for item in values if item.strip()]


class DiscoveryFilters(BaseModel):
    include_keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    remote_ok: bool = True
    max_new_per_run: int = Field(default=1000, ge=1, strict=True)

    @field_validator("include_keywords", "exclude_keywords", "locations")
    @classmethod
    def _trim_and_drop_blanks(cls, values: list[str]) -> list[str]:
        return _clean_entries(values)


class DiscoverySourceResult(BaseModel):
    # Null for an import, which has no watchlist source.
    source_id: Optional[str] = None
    provider: str
    board_token: Optional[str] = None
    company_name: str
    fetched: int = 0
    filtered_out: int = 0
    duplicate: int = 0
    created: int = 0
    over_limit: int = 0
    error_kind: Optional[str] = None
    error: Optional[str] = None


class DiscoveryAlertSourceResult(DiscoverySourceResult):
    """The source result of an alert check: counts, plus the skipped job links."""

    # Job links with no recoverable title.
    skipped: int = 0


def _source_result_kind(value: Any) -> str:
    has_skipped = "skipped" in value if isinstance(value, dict) else hasattr(value, "skipped")
    return "alert" if has_skipped else "board"


# A result with a ``skipped`` key is an alert result; board and import results
# keep exactly the keys of ``DiscoverySourceResult``.
DiscoveryRunSourceResult = Annotated[
    Union[
        Annotated[DiscoveryAlertSourceResult, Tag("alert")],
        Annotated[DiscoverySourceResult, Tag("board")],
    ],
    Discriminator(_source_result_kind),
]


class DiscoveryRunTotals(BaseModel):
    fetched: int = 0
    filtered_out: int = 0
    duplicate: int = 0
    created: int = 0
    over_limit: int = 0
    sources: int = 0
    errors: int = 0


class DiscoveryRunRead(_ORMModel):
    id: str
    trigger: Literal[*DISCOVERY_RUN_TRIGGERS]
    status: Literal[*DISCOVERY_RUN_STATUSES]
    started_at: datetime
    finished_at: Optional[datetime] = None
    source_results: list[DiscoveryRunSourceResult] = Field(default_factory=list)
    totals: DiscoveryRunTotals

    @field_validator("started_at", "finished_at")
    @classmethod
    def _utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        return _as_utc(value)


class DiscoveryRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_ids: Optional[list[str]] = None
    # Read the boards read in the last day too.
    again: bool = False
    # Read the job-alert emails afterwards, in the same request.
    alerts: bool = False


class DiscoveryAlertsOutcome(BaseModel):
    """The alert check that followed a run: its own run, or why there is none.

    ``error`` holds what ``POST /discovery/alerts/check`` would have answered.
    """

    run: Optional[DiscoveryRunRead] = None
    error: Optional[dict] = None


class DiscoveryRunStarted(DiscoveryRunRead):
    alerts: Optional[DiscoveryAlertsOutcome] = None


# ---- Discovery import ----

IMPORT_MAX_POSTINGS = 200
IMPORT_SOURCE_LABEL_MAX = 120
IMPORT_DESCRIPTION_MAX = 100_000
# JobCapture column limits (see app.models).
IMPORT_JOB_ID_MAX = 256
IMPORT_TEXT_MAX = 512
IMPORT_URL_MAX = 2048

ImportPlatform = Literal["linkedin", "greenhouse", "lever", "ashby"]
_Trimmed = Annotated[str, StringConstraints(strip_whitespace=True)]


class DiscoveryImportItem(BaseModel):
    """One externally found posting. Strict: an unknown field is an error."""

    model_config = ConfigDict(extra="forbid")

    source_platform: ImportPlatform
    external_job_id: Annotated[
        _Trimmed, Field(min_length=1, max_length=IMPORT_JOB_ID_MAX)
    ]
    title: Annotated[_Trimmed, Field(min_length=1, max_length=IMPORT_TEXT_MAX)]
    external_url: Annotated[_Trimmed, Field(min_length=1, max_length=IMPORT_URL_MAX)]
    company: Optional[Annotated[_Trimmed, Field(max_length=IMPORT_TEXT_MAX)]] = None
    location: Optional[Annotated[_Trimmed, Field(max_length=IMPORT_TEXT_MAX)]] = None
    description_text: Optional[str] = Field(None, max_length=IMPORT_DESCRIPTION_MAX)
    posted_at: Optional[datetime] = None

    @field_validator("company", "location")
    @classmethod
    def _blank_is_absent(cls, value: Optional[str]) -> Optional[str]:
        return value or None

    @field_validator("posted_at")
    @classmethod
    def _utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        return _as_utc(value)

    @field_validator("external_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        try:
            parts = urlsplit(value)
            host = parts.hostname
        except ValueError as exc:
            raise ValueError("external_url is not a valid URL") from exc
        if parts.scheme.lower() not in ("http", "https") or not host:
            raise ValueError("external_url must be an http or https URL with a host")
        return value

    @model_validator(mode="after")
    def _identity(self) -> "DiscoveryImportItem":
        canonical = canonicalize_job_url(self.external_url)
        if len(canonical.canonical_url) > IMPORT_URL_MAX:
            raise ValueError("the canonical form of external_url is too long")
        if self.source_platform == "linkedin":
            if not self.external_job_id.isascii() or not self.external_job_id.isdigit():
                raise ValueError(
                    "external_job_id must be the numeric LinkedIn job id"
                )
            if (
                canonical.source_platform != "linkedin"
                or canonical.external_job_id != self.external_job_id
            ):
                raise ValueError(
                    "external_url must be the LinkedIn posting external_job_id names"
                )
        return self


class DiscoveryImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_label: Annotated[
        _Trimmed, Field(min_length=1, max_length=IMPORT_SOURCE_LABEL_MAX)
    ]
    postings: list[DiscoveryImportItem] = Field(
        min_length=1, max_length=IMPORT_MAX_POSTINGS
    )


class ChatJob(BaseModel):
    """One job shared in a chat: its title and link, nothing else of the message."""

    model_config = ConfigDict(extra="forbid")

    url: Annotated[_Trimmed, Field(max_length=IMPORT_URL_MAX, pattern=r"^https?://[^\s/]+")]
    title: Annotated[_Trimmed, Field(max_length=IMPORT_TEXT_MAX)] = ""
    company: Annotated[_Trimmed, Field(max_length=IMPORT_TEXT_MAX)] = ""
    # What a Workday site told the user's browser.
    external_job_id: Annotated[_Trimmed, Field(max_length=IMPORT_JOB_ID_MAX)] = ""
    location: Annotated[_Trimmed, Field(max_length=IMPORT_TEXT_MAX)] = ""
    description: str = Field("", max_length=IMPORT_DESCRIPTION_MAX)


class ChatJobsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    jobs: list[ChatJob] = Field(min_length=1, max_length=IMPORT_MAX_POSTINGS)
    #: Where the user had them open: a WhatsApp chat or a jobify360.co.il page.
    source: Literal["whatsapp", "jobify"] = "whatsapp"


# ---- Phase 4: cover letters, interviews, offers ----


class CoverLetterRead(_ORMModel):
    id: str
    application_id: str
    resume_version_id: Optional[str]
    letter_markdown: str
    email_subject: str
    email_body: str
    model: Optional[str]
    dry_run: bool
    generated_at: datetime
    edited_at: Optional[datetime]

    @field_validator("generated_at", "edited_at")
    @classmethod
    def _utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        return _as_utc(value)


class CoverLetterGenerate(BaseModel):
    # A regenerate over a draft the user edited must say so.
    replace_edits: bool = False


class CoverLetterUpdate(BaseModel):
    letter_markdown: Optional[str] = Field(default=None, min_length=1, max_length=20000)
    email_subject: Optional[str] = Field(default=None, min_length=1, max_length=200)
    email_body: Optional[str] = Field(default=None, min_length=1, max_length=10000)


InterviewKind = Literal["phone", "video", "onsite", "take_home", "other"]
InterviewState = Literal["scheduled", "done", "cancelled"]


class InterviewCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    kind: InterviewKind = "video"
    scheduled_at: Optional[datetime] = None
    with_whom: Optional[str] = Field(default=None, max_length=300)
    notes: Optional[str] = Field(default=None, max_length=10000)


class InterviewUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=120)
    kind: Optional[InterviewKind] = None
    scheduled_at: Optional[datetime] = None
    with_whom: Optional[str] = Field(default=None, max_length=300)
    notes: Optional[str] = Field(default=None, max_length=10000)
    state: Optional[InterviewState] = None


class InterviewRead(_ORMModel):
    id: str
    application_id: str
    title: str
    kind: str
    scheduled_at: Optional[datetime]
    with_whom: Optional[str]
    notes: Optional[str]
    state: str
    created_at: datetime

    @field_validator("scheduled_at", "created_at")
    @classmethod
    def _utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        return _as_utc(value)


class OfferWrite(BaseModel):
    salary: Optional[str] = Field(default=None, max_length=120)
    equity: Optional[str] = Field(default=None, max_length=200)
    start_date: Optional[date] = None
    respond_by: Optional[date] = None
    notes: Optional[str] = Field(default=None, max_length=10000)
    decision: Literal["pending", "accepted", "declined"] = "pending"


class OfferRead(_ORMModel):
    id: str
    application_id: str
    salary: Optional[str]
    equity: Optional[str]
    start_date: Optional[date]
    respond_by: Optional[date]
    notes: Optional[str]
    decision: str
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def _utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        return _as_utc(value)


class UpcomingItem(BaseModel):
    """One dated thing ahead: an interview, or an offer's reply-by date."""

    kind: Literal["interview", "offer_deadline"]
    application_id: str
    job_title: str
    company: Optional[str]
    # Sort key, in UTC. For an offer deadline it is the end of ``day``.
    when: datetime
    # An offer's reply-by date as entered, so the reader counts days in
    # their own calendar rather than from a UTC instant.
    day: Optional[date] = None
    title: str
