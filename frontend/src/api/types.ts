export interface PromptHarnessSummary {
  id: string;
  label: string;
  description: string;
  default_path: string;
  has_override: boolean;
  effective_source: "default" | "override";
  updated_at: string | null;
}

export interface PromptHarnessDetail {
  id: string;
  label: string;
  description: string;
  default_path: string;
  has_override: boolean;
  effective_source: "default" | "override";
  default_content: string;
  override_content: string | null;
  effective_content: string;
  effective_hash: string;
  updated_at: string | null;
}

export interface PromptValidationResult {
  valid: boolean;
  warnings: string[];
}

export interface CaptureDiagnostics {
  extractor?: string;
  selectors_matched?: {
    title?: boolean;
    company?: boolean;
    location?: boolean;
    description?: boolean;
  };
  fallbacks_used?: Record<string, boolean>;
  document_title?: string | null;
  body_text_length?: number;
  url_has_current_job_id?: boolean;
  has_selected_text?: boolean;
}

export interface JobCapture {
  id: string;
  source_platform: string;
  capture_method: string;
  external_url: string | null;
  // Task 110: ``source_url`` is the raw URL the extension captured;
  // ``canonical_url`` is the deterministically cleaned form. Both are
  // optional so captures from before the canonicalizer landed still load.
  source_url?: string | null;
  canonical_url?: string | null;
  external_job_id: string | null;
  company: string | null;
  title: string | null;
  location: string | null;
  description_text: string;
  application_method: string | null;
  raw_text: string | null;
  // Task 109: fallback fields populated by the browser extension when
  // LinkedIn's structured selectors did not resolve. Older captures may
  // not have any of these (all nullable).
  page_title?: string | null;
  page_text?: string | null;
  selected_text?: string | null;
  diagnostics?: CaptureDiagnostics | null;
  captured_at: string;
  user_confirmed: boolean;
  // Set when the capture was dismissed from the review inbox. The server
  // hides dismissed captures from the default listing.
  dismissed_at?: string | null;
  /** When its board stopped listing it; such a posting is not up for review. */
  gone_at?: string | null;
  created_at: string;
  job_id: string | null;
}

export interface ManualJob {
  external_url: string;
  title: string;
  company: string;
  location: string | null;
  description_text: string;
}

export interface CaptureResult extends JobCapture {
  auto_confirmed: boolean;
  job_reused: boolean;
}

export interface JobCaptureConfirm {
  company: string;
  title: string;
  location: string;
  external_url: string;
  description_text: string;
  application_method: string;
}

export type FitVerdict = "strong" | "possible" | "stretch" | "skip";
export type FitImportance = "required" | "preferred";

export interface FitRequirement {
  requirement: string;
  importance: FitImportance;
  skill: string;
}

export interface JobFitMeta {
  provider: string;
  model?: string | null;
  // A dry run stores a placeholder; it is not a real score.
  dry_run: boolean;
  // The verdict the model gave before a dealbreaker forced ``skip``.
  model_verdict: FitVerdict;
  dealbreakers_supplied: boolean;
  truncated_inputs: string[];
}

export interface JobFit {
  score: number;
  verdict: FitVerdict;
  dealbreakers_hit: string[];
  matched_requirements: FitRequirement[];
  missing_requirements: FitRequirement[];
  reasons: string[];
  scored_at: string;
  meta: JobFitMeta;
}

export interface Job {
  id: string;
  source_platform: string;
  external_url: string | null;
  // Task 110: same canonical/source URL pair as JobCapture.
  source_url?: string | null;
  canonical_url?: string | null;
  external_job_id: string | null;
  company: string;
  title: string;
  location: string | null;
  description_text: string;
  application_method: string | null;
  created_from_capture_id: string | null;
  created_at: string;
  updated_at: string;
  // Fit scoring. ``fit`` is null when a stored result no longer validates
  // while ``fit_score`` and ``fit_verdict`` are still set.
  fit_score?: number | null;
  fit_verdict?: string | null;
  fit_scored_at?: string | null;
  fit?: JobFit | null;
  // Set while the server is scoring this job. ``fit_scoring`` is false for a
  // flag old enough to be left over from a call that never finished.
  fit_scoring_started_at?: string | null;
  fit_scoring?: boolean;
  // Why the last scoring call failed; the earlier score is kept.
  fit_scoring_error?: string | null;
  // Whether the posting is still up on its site; null until checked.
  posting_state?: "open" | "closed" | "unknown" | null;
  posting_note?: string | null;
  posting_checked_at?: string | null;
  // When this job was applied to; null if it was not.
  applied_at?: string | null;
  /** Set while the application waits to be finished on a computer. */
  finish_on_pc_at?: string | null;
}

export interface MasterResume {
  id: string;
  name: string;
  source_path: string | null;
  content_markdown: string;
  created_at: string;
  updated_at: string;
  // ``source`` is "filesystem" for resumes discovered from
  // candidate_context/master_resumes/ and "database" for DB-backed rows.
  // ``source_format`` is the lowercase file extension for filesystem
  // entries (e.g. "docx") and null otherwise. ``is_demo`` flags the
  // seeded demo row so real files render ahead of it.
  source?: "filesystem" | "database";
  source_format?: string | null;
  is_demo?: boolean;
}

export interface MasterResumeCreate {
  name: string;
  source_path?: string | null;
  content_markdown: string;
}

export interface EvidenceBank {
  id: string;
  name: string;
  source_path: string | null;
  content_markdown: string;
  created_at: string;
  updated_at: string;
}

export interface EvidenceBankCreate {
  name: string;
  source_path?: string | null;
  content_markdown: string;
}

// Result of importing a file into an app-managed candidate_context folder
// (task 121). The original upload is copied so the app owns a stable copy;
// ``stored_path`` is the managed project-relative path.
export interface FileImportResult {
  id: string;
  name: string;
  source_type: string;
  source_format: string;
  original_filename: string;
  stored_path: string;
  imported_at: string;
}

// Response from POST /settings/reset-local-data (task 121).
export interface ResetLocalDataResponse {
  ok: boolean;
  backup_path: string | null;
  deleted: Record<string, number>;
}

export type EvidenceSourceType =
  | "evidence_bank"
  | "resume_variant"
  | "master_resume"
  | "project_note"
  | "candidate_note"
  | "other";

// Combined selector shape for tailoring-run evidence: DB-backed
// EvidenceBank rows and filesystem discoveries under
// candidate_context/ subfolders share this representation so the
// multi-select picker renders both with a uniform badge set.
export interface EvidenceSource {
  id: string;
  name: string;
  source_type: EvidenceSourceType;
  source_format: string | null;
  source: "database" | "filesystem";
  source_path: string | null;
  updated_at: string;
  is_demo: boolean;
}

// ---- Provider trace (task 129) ----
// Records which execution provider produced each step of a tailoring run so
// the UI can answer "was the local LLM used?" without log spelunking. The
// compact fields drive the default (subtle) view; advanced/technical fields
// live under ``details`` so they only show behind a disclosure. No
// credentials are ever included.

export interface ProviderTraceDetails {
  context_budget_tokens?: number | null;
  usable_input_tokens?: number | null;
  requested_num_ctx?: number | null;
  server_reported_context_tokens?: number | null;
  context_verified?: boolean | null;
  endpoint_host?: string | null;
  // Local LLM generation telemetry from the preflight manifest's per-task
  // ``performance`` object (tasks 142–145). Present only on a task that
  // actually issued a local call; a deterministic-only step carries none of
  // them. ``tokens_per_second`` / ``eval_count`` / ``prompt_eval_count`` are
  // server-reported and Ollama-native only. ``thinking_returned`` is recorded
  // on every attempted-local task and is ``true`` when the model returned
  // reasoning (the reasoning text itself is never persisted).
  tokens_per_second?: number | null;
  eval_count?: number | null;
  prompt_eval_count?: number | null;
  thinking_returned?: boolean | null;
  diagnostic_request_id?: string | null;
}

export interface ProviderTraceEvent {
  step: string;
  label: string;
  provider: string;
  provider_label: string;
  model: string | null;
  status: string;
  duration_ms?: number | null;
  started_at?: string | null;
  completed_at?: string | null;
  compression_used?: boolean;
  fallback_used?: boolean;
  warning?: string | null;
  details?: ProviderTraceDetails;
}

export interface ProviderSummary {
  label: string;
  preflight?: string;
  tailoring?: string;
  docx?: string;
  providers_used: string[];
  warnings?: string[];
  has_warnings: boolean;
}

export interface ClaudeRun {
  id: string;
  job_id: string;
  master_resume_id: string;
  evidence_bank_id: string | null;
  run_dir: string;
  status: string;
  prompt_hash: string | null;
  input_hash: string | null;
  output_hash: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  error_message: string | null;
  llm_provider?: string | null;
  evidence_source_ids?: string[];
  provider_summary?: ProviderSummary | null;
  provider_trace?: ProviderTraceEvent[];
  // "auto" or "word_handoff". Only auto runs are started by the server.
  tailoring_method?: string | null;
}

export interface RunLog {
  run_id: string;
  lines: string[];
  truncated: boolean;
}

// ---- Activity center (task 117) ----
// The bottom-left activity center renders this domain-agnostic feed without
// knowing about runs/captures/applications. ``group`` decides the section,
// ``status`` drives the coloured dot, and ``href`` is a ready frontend route.

export interface ActivityItem {
  id: string;
  type: string;
  status: string;
  group: "running" | "attention" | "recent" | string;
  title: string;
  subtitle?: string | null;
  detail?: string | null;
  started_at?: string | null;
  href: string;
}

export interface ActivitySummary {
  running_count: number;
  attention_count: number;
  pending_capture_count: number;
}

export interface ActivityResponse {
  summary: ActivitySummary;
  items: ActivityItem[];
}

export interface RunProgress {
  run_id: string;
  lines: string[];
  truncated: boolean;
}

export interface RecruiterReview {
  run_id: string;
  available: boolean;
  content: string | null;
  path: string | null;
}

export interface ResumeVersion {
  id: string;
  job_id: string;
  master_resume_id: string;
  claude_run_id: string | null;
  version_number: number;
  content_markdown: string | null;
  docx_path: string | null;
  pdf_path: string | null;
  content_hash: string | null;
  prompt_hash: string | null;
  source: string;
  approved_at: string | null;
  created_at: string;
}

// ---- Resume export / download (task 122) ----

export interface RunExportFile {
  name: string;
  source: string;
}

export interface RunExport {
  ok: boolean;
  export_dir: string;
  files: RunExportFile[];
}

export interface ExportSettings {
  path: string;
}

export interface EmailLink {
  id: string;
  application_id: string;
  gmail_message_id: string;
  gmail_thread_id: string | null;
  subject: string | null;
  sender: string | null;
  snippet?: string | null;
  received_at: string | null;
  classified_status: string | null;
  confidence: number | null;
  // Task 093: manual-linking metadata. Present on rows created (or
  // re-linked) through ``POST /applications/{id}/gmail/link-email``.
  match_method?: string | null;
  match_score?: number | null;
  linked_by_user?: boolean;
  evidence?: Array<{ field: string; text: string; reason: string }> | null;
  created_at: string;
}

export interface EmailLinkCreatePayload {
  gmail_message_id: string;
  classified_status: string;
  gmail_thread_id?: string | null;
  subject?: string | null;
  sender?: string | null;
  received_at?: string | null;
  confidence?: number | null;
}

export interface Application {
  id: string;
  job_id: string;
  resume_version_id: string | null;
  status: string;
  submitted_at: string | null;
  created_at: string;
  updated_at: string;
  timeline_stage: string;
  last_email_link: EmailLink | null;
  email_link_count: number;
  submission_status: string;
  email_status: string;
  next_action: string;
  latest_run_id: string | null;
  latest_run_status: string | null;
  last_email_at: string | null;
  // Gmail tracking surface (docs/contracts/gmail_integration.md).
  gmail_query?: string | null;
  last_gmail_check_at?: string | null;
  last_matched_email_at?: string | null;
  matched_email_count?: number;
  latest_email_subject?: string | null;
  latest_email_from?: string | null;
  latest_email_snippet?: string | null;
  latest_email_classification?: string | null;
  latest_email_confidence?: number | null;
  latest_email_evidence?: string | null;
}

export interface GmailStatusResponse {
  connected: boolean;
  configured: boolean;
  missing_config: string[];
  email: string | null;
  scopes: string[];
  token_path_configured: boolean;
  last_checked_at: string | null;
}

export interface GmailAuthUrlResponse {
  auth_url: string;
  scope: string;
}

export interface GmailCandidateEmail {
  message_id: string | null;
  thread_id: string | null;
  subject: string | null;
  from: string | null;
  date: string | null;
  snippet: string | null;
  matched_signals: string[];
  match_score: number;
}

export interface GmailSearchResponse {
  application_id: string;
  gmail_connected: boolean;
  gmail_query: string | null;
  count: number;
  candidates: GmailCandidateEmail[];
  message?: string | null;
}

export interface GmailEvidenceItem {
  field: string;
  text: string;
  reason: string;
}

export interface GmailClassificationResponse {
  application_id: string;
  message_id: string | null;
  classification: string;
  confidence: number;
  email_status: string;
  application_status: string;
  evidence: GmailEvidenceItem[];
  reason: string;
  application_status_changed: boolean;
  email_link_id: string | null;
}

// Task 093: manual Gmail email linking. These types mirror the
// candidate / link-email / linked-emails surface added by the backend.

export interface GmailManualCandidate {
  message_id: string | null;
  thread_id: string | null;
  subject: string | null;
  from: string | null;
  date: string | null;
  snippet: string | null;
  match_score: number;
  matched_signals: string[];
  classification_guess: string | null;
}

export interface GmailCandidatesResponse {
  application_id: string;
  gmail_connected: boolean;
  query_used: string | null;
  count: number;
  strong_count: number;
  possible_count: number;
  candidates: GmailManualCandidate[];
  message?: string | null;
}

export type ManualLinkClassification =
  | "submission_confirmation"
  | "rejection"
  | "interview_request"
  | "recruiter_followup"
  | "assessment"
  | "offer"
  | "application_update"
  | "unknown";

export interface GmailLinkEmailPayload {
  message_id: string;
  thread_id?: string | null;
  classification?: ManualLinkClassification;
  sender?: string | null;
  subject?: string | null;
  snippet?: string | null;
  received_at?: string | null;
  match_score?: number | null;
  user_confirmed: boolean;
}

export interface GmailLinkEmailResponse {
  application_id: string;
  email_link: EmailLink;
  classification: string;
  email_status: string;
  application_status: string;
  application_status_changed: boolean;
}

export interface GmailLinkedEmailsResponse {
  application_id: string;
  linked_emails: EmailLink[];
}

export interface GmailUnlinkResponse {
  application_id: string;
  removed_email_link_id: string;
  remaining_linked_count: number;
}

export interface GmailSyncApplicationResult {
  application_id: string;
  job_title: string | null;
  company: string | null;
  previous_email_status: string;
  new_email_status: string;
  previous_application_status: string;
  new_application_status: string;
  matched_email_count: number;
  classification: string | null;
  confidence: number | null;
  evidence: GmailEvidenceItem[];
  application_status_changed: boolean;
  /** This sync found something the last one had not. */
  changed: boolean;
  gmail_query: string | null;
  skipped_reason: string | null;
}

export interface GmailSyncApplicationsResponse {
  gmail_connected: boolean;
  checked_count: number;
  updated_count: number;
  no_match_count: number;
  needs_review_count: number;
  results: GmailSyncApplicationResult[];
  message?: string | null;
}

export interface ApplicationCreate {
  job_id: string;
  resume_version_id?: string | null;
  status?: string;
}

export interface ApplicationEvent {
  id: string;
  application_id: string;
  event_type: string;
  event_time: string;
  notes: string | null;
  source: string | null;
  created_at: string;
}

export interface ApplicationEventCreate {
  event_type: string;
  notes?: string | null;
  source?: string | null;
}

export interface RevisionFeedbackCreate {
  feedback_markdown: string;
  structured_flags?: Record<string, unknown>;
  // Optional ids of evidence sources to stage on the revision run in
  // addition to the original sources used by the source draft. Each id
  // is resolved server-side through the same DB + filesystem discovery
  // path as first-draft runs.
  additional_evidence_source_ids?: string[];
  /** A new page limit for the revision; omitted, it keeps the draft's. */
  page_target?: 1 | 2;
}

export interface RevisionFeedback {
  id: string;
  job_id: string;
  source_resume_version_id: string;
  followup_claude_run_id: string | null;
  feedback_markdown: string;
  status: string;
  /** null or "user" for the person; "quality_gate" for the automatic pass. */
  origin?: string | null;
  created_at: string;
}

// ---- Resume suggestions (task 113) ----

export interface EvidenceRef {
  source: string;
  quote: string;
}

export type SuggestionStatus = "pending" | "accepted" | "rejected" | "revised";

export interface ResumeSuggestion {
  id: string;
  section_id: string;
  section_heading: string;
  operation: string;
  current_text: string;
  suggested_text: string;
  reason: string;
  evidence_refs: EvidenceRef[];
  ats_keywords: string[];
  /** "high", "medium" or "low"; older drafts give a number from 0 to 1. */
  confidence: number | string | null;
  risk: string;
  status: SuggestionStatus;
  revision_instruction: string;
}

// ---- Structured resume (tailored_resume.json schema, task 111/114) ----
// The deterministic resume document the DOCX renderer consumes. The review
// workspace renders this as a Word-like page. Fields are intentionally loose
// (most optional) so the preview degrades gracefully across section types.

export interface StructuredResumeHeader {
  name: string;
  contact_items?: string[];
  subtitle?: string;
}

export interface StructuredResumeEntry {
  id?: string;
  // experience entries
  title?: string;
  organization?: string;
  location?: string;
  dates?: string;
  subtitle?: string;
  bullets?: string[];
  // education entries
  institution?: string;
  degree?: string;
}

export interface StructuredResumeSkillGroup {
  label?: string;
  items: string[];
}

export interface StructuredResumeSection {
  id?: string;
  type: string;
  heading: string;
  paragraphs?: string[];
  groups?: StructuredResumeSkillGroup[];
  entries?: StructuredResumeEntry[];
  items?: string[];
}

export interface StructuredResume {
  header: StructuredResumeHeader;
  sections: StructuredResumeSection[];
  metadata?: Record<string, unknown>;
}

export interface ResumeSuggestions {
  resume_version_id: string;
  target_company: string;
  target_job_title: string;
  suggestions: ResumeSuggestion[];
  applied_at: string | null;
  has_working_resume: boolean;
  // Task 114: structured resume documents backing the document preview.
  // ``base_resume`` is the tailored resume captured at import; ``working_resume``
  // is the rebuilt document after accepted suggestions were applied. Both are
  // optional — pre-task-114 drafts return neither.
  base_resume?: StructuredResume | null;
  working_resume?: StructuredResume | null;
  /** Entries you chose to leave out; applied with the suggestions. */
  removed_entries?: RemovedEntry[];
}

export interface RemovedEntry {
  section_id: string;
  entry_id: string;
}

export interface ApplySuggestionsResult {
  resume_version_id: string;
  applied_at: string;
  accepted_count: number;
  working_resume: Record<string, unknown> | null;
}

export interface WordHandoffMetadata {
  run_id: string;
  status: string;
  tailoring_method: string;
  handoff_dir: string;
  resume_docx: string | null;
  prompt_file: string | null;
  instructions_file: string | null;
  expected_output: string;
}

export interface WordHandoffTextRead {
  run_id: string;
  content: string;
}

export interface WordResultImportResponse {
  run_id: string;
  status: string;
  message: string;
  word_result?: string | null;
  final_resume?: string | null;
  expected_output?: string | null;
}

export interface WordHandoffFileStatus {
  name: string;
  path: string;
  exists: boolean;
}

// Filesystem-derived view of a run's Word handoff package — see task 112.
// ``state`` drives which UI block renders; the ``files`` map drives the
// per-file existence indicators and copy-path actions.
export type WordHandoffState =
  | "not_prepared"
  | "prepared"
  | "missing_files"
  | "import_ready"
  | "imported";

export interface WordHandoffStatus {
  run_id: string;
  state: WordHandoffState;
  handoff_dir: string;
  handoff_dir_exists: boolean;
  files: {
    resume_docx: WordHandoffFileStatus;
    prompt_txt: WordHandoffFileStatus;
    instructions_md: WordHandoffFileStatus;
    expected_output_docx: WordHandoffFileStatus;
    final_resume_docx: WordHandoffFileStatus;
  };
  missing_required_files: string[];
  message: string;
}

export interface LlmProvider {
  id: string;
  display_name: string;
  default_binary: string;
  binary_env_var: string;
}

export interface LlmProviderSetting {
  default_provider: string;
  available: LlmProvider[];
}

// Experimental local LLM provider (task 123). Separate from the CLI
// tailoring provider above: this drives only opt-in, low-risk tasks and is
// never the default for high-risk resume tailoring. The plaintext API key
// is never sent — only a masked preview and a boolean flag.
export interface LocalLlmTaskPolicy {
  task: string;
  risk: "low" | "experimental" | "high" | "claude_only";
  configurable: boolean;
  default_local: boolean;
}

export interface LocalLlmSettings {
  enabled: boolean;
  provider: string;
  base_url: string;
  model: string;
  timeout_seconds: number;
  allowed_tasks: Record<string, boolean>;
  context_window_tokens: number;
  reserved_output_tokens: number;
  max_input_tokens: number;
  // Optional Ollama server context length (task 126). Distinct from
  // context_window_tokens: num_ctx configures the model server, while the
  // context-budget fields only drive JobApplicator's own prompt budgeting.
  // null means "leave the server at its own default".
  num_ctx: number | null;
  // Optional per-call output cap (task 140). Sent to the server as the
  // provider-native field — Ollama ``options.num_predict`` /
  // OpenAI-compatible ``max_tokens`` — to bound generation before the
  // deterministic fallback. null means "use the server's own limit".
  max_output_tokens: number | null;
  // Reasoning control (task 131). Values: strip_thinking (default),
  // hide_thinking, no_thinking. Unknown/missing values fall back to
  // strip_thinking in the UI.
  thinking_mode: string;
  // Reasoning mode (task 153). Values: off (default), allowed.
  // off sends top-level think:false for Ollama-native structured JSON calls;
  // allowed does not. Distinct from thinking_mode (which controls <think>
  // block stripping).
  reasoning_mode: string;
  allow_compression: boolean;
  allow_fallback: boolean;
  abort_on_over_budget: boolean;
  has_api_key: boolean;
  api_key_preview: string;
  updated_at: string | null;
  task_policy: LocalLlmTaskPolicy[];
  // Per-step output budget controls (task 163). Sent as options.num_predict
  // (Ollama-native) or max_tokens (OpenAI-compatible). Non-null defaults
  // ensure generation is always bounded.
  output_budget_default: number;
  output_budget_job_summary: number | null;
  output_budget_ats_keywords: number | null;
  output_budget_role_requirements: number | null;
  output_budget_evidence_gap_plan: number | null;
  output_budget_repair_retry: number | null;
}

export interface LocalLlmSettingsUpdate {
  enabled: boolean;
  provider: string;
  base_url: string;
  model: string;
  timeout_seconds: number;
  allowed_tasks: Record<string, boolean>;
  context_window_tokens: number;
  reserved_output_tokens: number;
  max_input_tokens?: number | null;
  num_ctx?: number | null;
  max_output_tokens?: number | null;
  // Reasoning control (task 131). Omit to keep the backend default
  // (strip_thinking); backend rejects unrecognized values.
  thinking_mode?: string;
  // Reasoning mode (task 153). Omit to keep the backend default (off).
  reasoning_mode?: string;
  allow_compression: boolean;
  allow_fallback: boolean;
  abort_on_over_budget: boolean;
  api_key?: string | null;
  preserve_existing_key?: boolean;
  // Per-step output budget controls (task 163).
  output_budget_default?: number;
  output_budget_job_summary?: number | null;
  output_budget_ats_keywords?: number | null;
  output_budget_role_requirements?: number | null;
  output_budget_evidence_gap_plan?: number | null;
  output_budget_repair_retry?: number | null;
}

export interface LocalLlmTestResult {
  ok: boolean;
  message: string;
  model: string;
  provider: string;
  latency_ms: number | null;
  error: string | null;
  // Connection-error classification (task 136). ``error_kind`` is a stable
  // tag — ``none`` on success, otherwise ``endpoint_unavailable``,
  // ``bad_url``, ``model_not_installed``, or ``unexpected`` — so the UI can
  // render a distinct message per class. ``installed_models`` carries the
  // server's installed models (Ollama-native only; empty for the
  // OpenAI-compatible surface, which cannot list models).
  error_kind: string | null;
  installed_models: string[];
  context_window_tokens: number;
  max_input_tokens: number;
  // Server-context detection (task 127). server_reported_context_tokens is
  // the context the model server says it is running (Ollama-native only);
  // context_verified is true only when that read succeeded; context_warning
  // explains why the context could not be verified.
  server_reported_context_tokens: number | null;
  context_verified: boolean;
  context_warning: string | null;
}

// Response of GET /llm/local/models (task 135). Lists the models installed on
// the configured local endpoint. ``ok`` is true only when the listing actually
// succeeded; ``models`` is the installed-model names (empty otherwise).
// ``error`` / ``error_kind`` explain a failure — including ``unsupported`` when
// the configured provider is OpenAI-compatible, which has no model-listing
// endpoint.
export interface LocalLlmModelsResult {
  provider: string;
  ok: boolean;
  models: string[];
  error: string | null;
  error_kind: string | null;
}

export interface LocalLlmDiagnosticRecord {
  request_id: string;
  run_id: string | null;
  step: string | null;
  provider: string;
  model: string;
  endpoint_host: string;
  endpoint_path: string;
  status: string;
  started_at: string;
  completed_at: string | null;
  elapsed_ms: number;
  configured_context_budget_tokens: number | null;
  usable_input_budget_tokens: number | null;
  estimated_input_tokens: number | null;
  requested_num_ctx: number | null;
  num_ctx_sent: boolean;
  num_predict: number | null;
  temperature: number | null;
  stream: boolean;
  server_reported_context_tokens: number | null;
  active_runner_context_tokens: number | null;
  context_trust_status: string;
  time_to_first_chunk_ms: number | null;
  time_to_first_content_ms: number | null;
  prompt_eval_count: number | null;
  prompt_eval_duration_ms: number | null;
  eval_count: number;
  eval_duration_ms: number;
  total_duration_ms: number | null;
  load_duration_ms: number | null;
  tokens_per_second: number | null;
  approx_thinking_chars: number;
  approx_thinking_tokens: number;
  approx_generated_chars: number;
  approx_generated_tokens: number;
  thinking_detected: boolean;
  content_detected: boolean;
  last_chunk_at: string | null;
  fallback_used: boolean;
  fallback_reason: string | null;
  error: string | null;
  timeout_kind: string | null;
  // Granular status fields (task 153): separate transport and output from
  // overall task status so HTTP completion ≠ task success.
  think_sent: boolean;
  transport_status: string;
  output_status: string;
  // Ollama done_reason from the final chunk: "stop" (normal) or "length"
  // (truncated). null for OpenAI-compatible or incomplete requests (task 163).
  done_reason: string | null;
  // Bounded generated-content preview for truncation diagnosis (task 163).
  // First and last 500 chars of generated output; never raw prompt text.
  content_preview_head: string | null;
  content_preview_tail: string | null;
}

// Result of a raw JSON API probe (task 153). POST /llm/local/probe-json.
// Reports transport status, thinking/content detection, JSON validity,
// and a sanitized copyable curl command.
export interface LocalLlmJsonProbeResult {
  provider: string;
  endpoint_host: string;
  endpoint_path: string;
  model: string;
  stream: boolean;
  think_sent: boolean;
  num_ctx: number | null;
  num_predict: number;
  temperature: number;
  http_status: number | null;
  reached_server: boolean;
  completed: boolean;
  done_reason: string | null;
  total_duration_ms: number | null;
  thinking_present: boolean;
  content_present: boolean;
  content_length: number;
  content_json_valid: boolean;
  parsed_content: Record<string, unknown> | null;
  prompt_eval_count: number | null;
  eval_count: number | null;
  prompt_eval_duration_ms: number | null;
  eval_duration_ms: number | null;
  conclusion: string;
  curl_command: string;
  error: string | null;
  error_kind: string | null;
}

export interface LocalLlmDiagnosticEvent {
  event_id: string;
  request_id: string | null;
  run_id: string | null;
  step: string | null;
  created_at: string;
  message: string;
  kind: string;
}

export interface LocalLlmProviderDegradedState {
  run_id: string | null;
  degraded: boolean;
  reason: string | null;
  timeout_failures: number;
  updated_at: string;
}

export interface LocalLlmDiagnosticsSnapshot {
  active_request: LocalLlmDiagnosticRecord | null;
  active_requests: LocalLlmDiagnosticRecord[];
  recent_requests: LocalLlmDiagnosticRecord[];
  recent_events: LocalLlmDiagnosticEvent[];
  provider_degraded: LocalLlmProviderDegradedState[];
}

// ---- Explicit model pull (task 137 backend / task 139 UI) ----
// POST /llm/local/pull installs a model on the configured Ollama server. The
// request must name the model explicitly (there is no "pull whatever is
// configured" behaviour) and is Ollama-native only. The response is a
// newline-delimited JSON (NDJSON) progress stream — one event object per line.

export interface LocalLlmPullRequest {
  model: string;
  // Optional overrides mirroring the test-connection rule, so the UI can pull
  // against unsaved edits. The Ollama-only refusal is evaluated against the
  // resolved (overridden) provider.
  provider?: string | null;
  base_url?: string | null;
  api_key?: string | null;
  preserve_existing_key?: boolean;
}

// The advisory line is always emitted first and restates that the backend
// cannot verify whether the model will fit the host's disk/VRAM.
export interface LocalLlmPullAdvisoryEvent {
  type: "advisory";
  model: string;
  provider: string;
  message: string;
}

// One progress line per server update. ``status`` is Ollama's progress string
// (e.g. "pulling manifest", "downloading", "success"); ``completed`` / ``total``
// are byte counts when the server reports them (null otherwise).
export interface LocalLlmPullProgressEvent {
  type: "progress";
  status: string;
  completed: number | null;
  total: number | null;
  digest: string | null;
}

// The result line is always emitted last. ``ok`` is false with a populated
// ``error`` / ``error_kind`` when the pull failed (unknown model, mid-stream
// connection loss, …); ``error_kind`` reuses the connection-test classification.
export interface LocalLlmPullResultEvent {
  type: "result";
  ok: boolean;
  error: string | null;
  error_kind: string | null;
}

export type LocalLlmPullEvent =
  | LocalLlmPullAdvisoryEvent
  | LocalLlmPullProgressEvent
  | LocalLlmPullResultEvent;

export interface LocalLlmTestRequest {
  base_url?: string | null;
  model?: string | null;
  timeout_seconds?: number | null;
  context_window_tokens?: number | null;
  reserved_output_tokens?: number | null;
  max_input_tokens?: number | null;
  num_ctx?: number | null;
  api_key?: string | null;
  provider?: string | null;
  preserve_existing_key?: boolean;
}

// Sanitized snapshot of the persisted Gmail OAuth config (task 088).
// The plaintext client secret is never sent — only a masked preview and
// a boolean flag.
export interface GmailOAuthSettings {
  configured: boolean;
  source: "settings" | "environment" | "none";
  google_client_id: string | null;
  has_google_client_secret: boolean;
  google_client_secret_preview: string;
  google_redirect_uri: string;
  gmail_token_path: string;
  updated_at: string | null;
}

export interface GmailOAuthSettingsUpdate {
  google_client_id: string;
  google_client_secret?: string | null;
  google_redirect_uri: string;
  gmail_token_path?: string | null;
  preserve_existing_secret?: boolean;
}

// Per-job evidence-source selection (task 157/158/159).
// Mirrors the { "evidence_source_ids": [...] } shape from
// GET/PUT /jobs/{job_id}/evidence-selection.
export interface JobEvidenceSelection {
  evidence_source_ids: string[];
}

// ----- Assisted job discovery -----

export type DiscoveryProvider =
  | "greenhouse"
  | "lever"
  | "ashby"
  | "comeet"
  | "workday"
  | "eightfold"
  // amazon.jobs: board_token is three-letter country codes, "ISR" or "ISR,AUS".
  | "amazon"
  // A JSearch search (ADR-016): board_token is "<country>:<query>".
  | "jsearch"
  // A WordPress job board on the backend's list: board_token is "<host>/<path>".
  | "wpjobmanager"
  | "deloitte";

export interface DiscoverySource {
  id: string;
  provider: DiscoveryProvider;
  board_token: string;
  company_name: string;
  enabled: boolean;
  last_polled_at: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
  // Comeet only: the last four characters of the company token behind an
  // ellipsis. The full token is never returned. Null for the other providers.
  api_token_masked: string | null;
  /** Read by the browser extension, because the site turns programs away. */
  browser?: boolean;
  /** Read too recently for the next run: a board in the last day, a search in the last days. */
  resting?: boolean;
}

// A board address of any provider. A Comeet URL makes the backend look the
// company's uid and token up on its hosted page.
export interface DiscoverySourceCreateByUrl {
  board_url: string;
  company_name?: string;
  enabled?: boolean;
}

// A Comeet company by its uid and token, for when the page has no token.
export interface DiscoverySourceCreateComeet {
  provider: "comeet";
  board_token: string;
  api_token: string;
  company_name: string;
  enabled?: boolean;
}

// A JSearch search: board_token is "<country>:<query>"; the query names it.
export interface DiscoverySourceCreateJSearch {
  provider: "jsearch";
  board_token: string;
  company_name?: string;
  enabled?: boolean;
}

// A board found by name (POST /discovery/find-board).
export interface DiscoverySourceCreateFound {
  provider: "greenhouse" | "lever" | "ashby";
  board_token: string;
  company_name: string;
}

export type DiscoverySourceCreate =
  | DiscoverySourceCreateFound
  | DiscoverySourceCreateByUrl
  | DiscoverySourceCreateComeet
  | DiscoverySourceCreateJSearch;

/** Where the JSearch key comes from; the key itself is never returned. */
export interface JSearchKeySettings {
  configured: boolean;
  source: "settings" | "environment" | "none";
  key_last4: string | null;
}

// The backend rejects any other key.
export interface DiscoverySourceUpdate {
  enabled?: boolean;
  company_name?: string;
}

// PUT replaces the whole record, so callers send every field.
export interface DiscoveryFilters {
  include_keywords: string[];
  exclude_keywords: string[];
  locations: string[];
  remote_ok: boolean;
  max_new_per_run: number;
}

export type DiscoveryErrorKind =
  | "not_found"
  | "rate_limited"
  | "unavailable"
  | "bad_payload"
  | "invalid_source";

/** What started a run. Board runs are manual or scheduled. */
export type DiscoveryRunTrigger =
  | "manual"
  | "scheduled"
  | "import"
  | "alert_check";

/** The `capture_method` values software files into the Discover inbox. */
export type DiscoveryCaptureMethod =
  | "ats_board_poll"
  | "aggregator_search"
  | "gmail_job_alert"
  | "operator_import"
  | "chat_share"
  | "job_site_page";

export interface DiscoverySourceResult {
  // Null for an import and an alert check: they have no watched board.
  source_id: string | null;
  // The board provider; for an import or alert check, the capture method.
  provider: DiscoveryProvider | DiscoveryCaptureMethod | (string & {});
  board_token: string | null;
  // A board's company name; for an import or alert check, a label.
  company_name: string;
  fetched: number;
  filtered_out: number;
  duplicate: number;
  created: number;
  over_limit: number;
  // Typed loosely so a kind added on the server still renders.
  error_kind: DiscoveryErrorKind | (string & {}) | null;
  error: string | null;
  // Alert checks only: job links with no recoverable title.
  skipped?: number;
}

export interface DiscoveryRunTotals {
  fetched: number;
  filtered_out: number;
  duplicate: number;
  created: number;
  over_limit: number;
  sources: number;
  errors: number;
}

export interface DiscoveryRun {
  id: string;
  trigger: DiscoveryRunTrigger;
  // "completed" includes runs where some sources errored; "failed" means the
  // run itself stopped early. The HTTP status is 201 for both.
  status: "running" | "completed" | "failed";
  started_at: string;
  finished_at: string | null;
  source_results: DiscoverySourceResult[];
  totals: DiscoveryRunTotals;
  /** Only on a run asked to read the alert emails too: that check, or why there was none. */
  alerts?: {
    run: DiscoveryRun | null;
    error: { status: number; detail: unknown } | null;
  } | null;
}

// GET /applications/insights (docs/contracts/application_status.md#insights).
export interface ApplicationFunnel {
  sent: number;
  heard: number;
  interview: number;
  offer: number;
  no_reply: number;
  rejected: number;
  withdrawn: number;
}

export interface ApplicationInsightsWeek {
  week_start: string;
  sent: number;
  heard: number;
}

export interface ApplicationInsights {
  days: number | null;
  funnel: ApplicationFunnel;
  weeks: ApplicationInsightsWeek[];
}

// ---- Phase 4: cover letters, interviews, offers ----

export interface CoverLetter {
  id: string;
  application_id: string;
  resume_version_id: string | null;
  letter_markdown: string;
  email_subject: string;
  email_body: string;
  model: string | null;
  dry_run: boolean;
  generated_at: string;
  edited_at: string | null;
}

export type InterviewKind = "phone" | "video" | "onsite" | "take_home" | "other";
export type InterviewState = "scheduled" | "done" | "cancelled";

export interface Interview {
  id: string;
  application_id: string;
  title: string;
  kind: InterviewKind;
  scheduled_at: string | null;
  with_whom: string | null;
  notes: string | null;
  state: InterviewState;
  created_at: string;
}

export interface InterviewInput {
  title: string;
  kind: InterviewKind;
  scheduled_at: string | null;
  with_whom?: string | null;
  notes?: string | null;
}

export type OfferDecision = "pending" | "accepted" | "declined";

export interface Offer {
  id: string;
  application_id: string;
  salary: string | null;
  equity: string | null;
  start_date: string | null;
  respond_by: string | null;
  notes: string | null;
  decision: OfferDecision;
  created_at: string;
  updated_at: string;
}

export interface OfferInput {
  salary: string | null;
  equity: string | null;
  start_date: string | null;
  respond_by: string | null;
  notes: string | null;
  decision: OfferDecision;
}

export interface UpcomingItem {
  kind: "interview" | "offer_deadline";
  application_id: string;
  job_title: string;
  company: string | null;
  /** Sort key (UTC). For an offer deadline, the end of `day`. */
  when: string;
  /** An offer's reply-by date as entered ("2030-01-10"); null for interviews. */
  day?: string | null;
  title: string;
}

// ----- Past applications found in Gmail -----

/** One email a past-application proposal found; only Gmail metadata. */
export interface PastApplicationEmail {
  message_id: string;
  thread_id: string | null;
  subject: string | null;
  sender: string | null;
  snippet: string | null;
  received_at: string | null;
  /** The classifier's label, for example `submission_confirmation`. */
  classification: string;
}

export interface PastApplicationProposal {
  company: string;
  /** Null when the mail does not say which of the company's jobs it is. */
  job_id: string | null;
  job_title: string | null;
  candidate_jobs: { id: string; title: string }[];
  applied_on: string | null;
  emails: PastApplicationEmail[];
}

export interface PastApplicationsResponse {
  gmail_connected: boolean;
  proposals: PastApplicationProposal[];
  messages_read: number;
  message: string | null;
}

export interface PastApplicationRecord {
  applied_at: string;
  emails: PastApplicationEmail[];
}
