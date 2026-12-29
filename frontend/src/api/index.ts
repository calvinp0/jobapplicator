import { API_BASE, ApiError, apiHeaders, apiRequest, apiUpload } from "./client";
import {
  parseContentDispositionFilename,
  triggerBrowserDownload,
} from "../lib/downloads";
import type {
  CoverLetter,
  Interview,
  InterviewInput,
  InterviewKind,
  InterviewState,
  Offer,
  OfferDecision,
  OfferInput,
  UpcomingItem,
  ActivityItem,
  ActivityResponse,
  ActivitySummary,
  Application,
  ApplicationFunnel,
  ApplicationInsights,
  ApplicationInsightsWeek,
  ApplicationCreate,
  ApplicationEvent,
  ApplicationEventCreate,
  ClaudeRun,
  DiscoveryCaptureMethod,
  DiscoveryErrorKind,
  DiscoveryFilters,
  DiscoveryProvider,
  DiscoveryRun,
  DiscoveryRunTotals,
  DiscoveryRunTrigger,
  DiscoverySource,
  DiscoverySourceCreate,
  DiscoverySourceResult,
  DiscoverySourceUpdate,
  EmailLink,
  EmailLinkCreatePayload,
  EvidenceBank,
  EvidenceBankCreate,
  EvidenceSource,
  EvidenceSourceType,
  ExportSettings,
  FileImportResult,
  FitImportance,
  FitRequirement,
  FitVerdict,
  ResetLocalDataResponse,
  GmailAuthUrlResponse,
  GmailCandidateEmail,
  GmailCandidatesResponse,
  GmailClassificationResponse,
  GmailEvidenceItem,
  GmailLinkedEmailsResponse,
  GmailLinkEmailPayload,
  GmailLinkEmailResponse,
  GmailManualCandidate,
  ManualLinkClassification,
  GmailSearchResponse,
  GmailStatusResponse,
  GmailSyncApplicationResult,
  GmailSyncApplicationsResponse,
  GmailUnlinkResponse,
  GmailOAuthSettings,
  JSearchKeySettings,
  PastApplicationEmail,
  PastApplicationProposal,
  PastApplicationsResponse,
  PastApplicationRecord,
  GmailOAuthSettingsUpdate,
  Job,
  JobCapture,
  CaptureResult,
  JobCaptureConfirm,
  ManualJob,
  JobFit,
  JobFitMeta,
  LlmProvider,
  LlmProviderSetting,
  LocalLlmJsonProbeResult,
  LocalLlmModelsResult,
  LocalLlmDiagnosticEvent,
  LocalLlmDiagnosticRecord,
  LocalLlmDiagnosticsSnapshot,
  LocalLlmProviderDegradedState,
  LocalLlmPullEvent,
  LocalLlmPullRequest,
  LocalLlmSettings,
  LocalLlmSettingsUpdate,
  LocalLlmTaskPolicy,
  LocalLlmTestRequest,
  LocalLlmTestResult,
  MasterResume,
  MasterResumeCreate,
  PromptHarnessDetail,
  PromptHarnessSummary,
  PromptValidationResult,
  ProviderTraceEvent,
  ApplySuggestionsResult,
  ResumeSuggestion,
  ResumeSuggestions,
  ResumeVersion,
  RevisionFeedback,
  RevisionFeedbackCreate,
  RecruiterReview,
  RunExport,
  RunExportFile,
  RunLog,
  RunProgress,
  WordHandoffMetadata,
  WordHandoffStatus,
  WordHandoffTextRead,
  WordResultImportResponse,
  JobEvidenceSelection,
} from "./types";

export { API_BASE, ApiError } from "./client";
export type {
  CoverLetter,
  Interview,
  InterviewInput,
  InterviewKind,
  InterviewState,
  Offer,
  OfferDecision,
  OfferInput,
  UpcomingItem,
  ActivityItem,
  ActivityResponse,
  ActivitySummary,
  Application,
  ApplicationFunnel,
  ApplicationInsights,
  ApplicationInsightsWeek,
  ApplicationCreate,
  ApplicationEvent,
  ApplicationEventCreate,
  ClaudeRun,
  DiscoveryCaptureMethod,
  DiscoveryErrorKind,
  DiscoveryFilters,
  DiscoveryProvider,
  DiscoveryRun,
  DiscoveryRunTotals,
  DiscoveryRunTrigger,
  DiscoverySource,
  DiscoverySourceCreate,
  DiscoverySourceResult,
  DiscoverySourceUpdate,
  EmailLink,
  EmailLinkCreatePayload,
  EvidenceBank,
  EvidenceBankCreate,
  EvidenceSource,
  EvidenceSourceType,
  ExportSettings,
  FileImportResult,
  FitImportance,
  FitRequirement,
  FitVerdict,
  ResetLocalDataResponse,
  GmailAuthUrlResponse,
  GmailCandidateEmail,
  GmailCandidatesResponse,
  GmailClassificationResponse,
  GmailEvidenceItem,
  GmailLinkedEmailsResponse,
  GmailLinkEmailPayload,
  GmailLinkEmailResponse,
  GmailManualCandidate,
  ManualLinkClassification,
  GmailSearchResponse,
  GmailStatusResponse,
  GmailSyncApplicationResult,
  GmailSyncApplicationsResponse,
  GmailUnlinkResponse,
  GmailOAuthSettings,
  JSearchKeySettings,
  PastApplicationEmail,
  PastApplicationProposal,
  PastApplicationsResponse,
  PastApplicationRecord,
  GmailOAuthSettingsUpdate,
  Job,
  JobCapture,
  JobCaptureConfirm,
  JobFit,
  JobFitMeta,
  LlmProvider,
  LlmProviderSetting,
  LocalLlmJsonProbeResult,
  LocalLlmModelsResult,
  LocalLlmDiagnosticEvent,
  LocalLlmDiagnosticRecord,
  LocalLlmDiagnosticsSnapshot,
  LocalLlmProviderDegradedState,
  LocalLlmPullEvent,
  LocalLlmPullRequest,
  LocalLlmSettings,
  LocalLlmSettingsUpdate,
  LocalLlmTaskPolicy,
  LocalLlmTestRequest,
  LocalLlmTestResult,
  MasterResume,
  MasterResumeCreate,
  PromptHarnessDetail,
  PromptHarnessSummary,
  PromptValidationResult,
  ProviderTraceEvent,
  ApplySuggestionsResult,
  ResumeSuggestion,
  ResumeSuggestions,
  ResumeVersion,
  RevisionFeedback,
  RevisionFeedbackCreate,
  RecruiterReview,
  RunExport,
  RunExportFile,
  RunLog,
  RunProgress,
  WordHandoffMetadata,
  WordHandoffStatus,
  WordHandoffTextRead,
  WordResultImportResponse,
  JobEvidenceSelection,
};

export function getHealth(): Promise<{ status: string }> {
  return apiRequest("/health");
}

export function getActivity(): Promise<ActivityResponse> {
  return apiRequest("/activity");
}

/** Empties the feed up to now; returns what is left. Deletes no run or job. */
export function clearActivity(): Promise<ActivityResponse> {
  return apiRequest("/activity/clear", { method: "POST" });
}

export function listCaptures(): Promise<JobCapture[]> {
  return apiRequest("/captures");
}

export function getCapture(captureId: string): Promise<JobCapture> {
  return apiRequest(`/captures/${captureId}`);
}

/**
 * File a posting typed in by hand. With a title, company and description it
 * becomes a job at once (``job_id``), or finds the one already there.
 */
export function captureJobByHand(job: ManualJob): Promise<CaptureResult> {
  return apiRequest("/captures", {
    method: "POST",
    // An empty platform is filled in from the link by the server.
    body: { ...job, source_platform: "", capture_method: "manual_entry" },
  });
}

export function confirmCapture(
  captureId: string,
  payload?: JobCaptureConfirm,
): Promise<Job> {
  return apiRequest(`/captures/${captureId}/confirm`, {
    method: "POST",
    body: payload,
  });
}

export function dismissCapture(captureId: string): Promise<JobCapture> {
  return apiRequest(`/captures/${captureId}/dismiss`, { method: "POST" });
}

export function listDiscoverySources(): Promise<DiscoverySource[]> {
  return apiRequest("/discovery/sources");
}

export function createDiscoverySource(
  payload: DiscoverySourceCreate,
): Promise<DiscoverySource> {
  return apiRequest("/discovery/sources", { method: "POST", body: payload });
}

export function updateDiscoverySource(
  sourceId: string,
  patch: DiscoverySourceUpdate,
): Promise<DiscoverySource> {
  return apiRequest(`/discovery/sources/${sourceId}`, {
    method: "PATCH",
    body: patch,
  });
}

export function deleteDiscoverySource(sourceId: string): Promise<void> {
  return apiRequest(`/discovery/sources/${sourceId}`, { method: "DELETE" });
}

export function getDiscoveryFilters(): Promise<DiscoveryFilters> {
  return apiRequest("/discovery/filters");
}

export function saveDiscoveryFilters(
  filters: DiscoveryFilters,
): Promise<DiscoveryFilters> {
  return apiRequest("/discovery/filters", { method: "PUT", body: filters });
}

/**
 * Start a discovery run. The server finishes the whole run before it
 * answers, so this can take a long time. A run that stopped early still
 * answers 201 with `status: "failed"`.
 */
/** `again` also reads the boards read in the last day. */
export function runDiscovery(again = false): Promise<DiscoveryRun> {
  // The server reads the alert emails too, so closing the page loses neither.
  return apiRequest("/discovery/run", { method: "POST", body: { again, alerts: true } });
}

/**
 * Read the LinkedIn job-alert emails in Gmail (read-only) and file their
 * postings. The server finishes the check before it answers with 201 and a
 * run whose status is `completed` or `failed`. It answers 409 while another
 * run is in progress, or when Gmail is not configured or not connected.
 */
export function checkJobAlerts(): Promise<DiscoveryRun> {
  return apiRequest("/discovery/alerts/check", { method: "POST" });
}

/** The latest discovery runs of every kind, newest first. */
export function listDiscoveryRuns(limit = 5): Promise<DiscoveryRun[]> {
  return apiRequest(`/discovery/runs?limit=${limit}`);
}

export function listJobs(options: { sort?: "fit" } = {}): Promise<Job[]> {
  return apiRequest(options.sort === "fit" ? "/jobs?sort=fit" : "/jobs");
}

/**
 * Score a job against the candidate files. The server answers only after the
 * model has finished, so this can take a minute or two. The server finishes
 * the scoring even if the caller goes away; the job reads `fit_scoring` until
 * it is done.
 */
export function scoreJobFit(jobId: string): Promise<Job> {
  return apiRequest(`/jobs/${jobId}/score-fit`, { method: "POST" });
}

/** Ask the job's site whether the posting is still up. */
export function checkJobPosting(jobId: string): Promise<Job> {
  return apiRequest(`/jobs/${jobId}/check-posting`, { method: "POST" });
}

/** The same for every job not yet applied to; answers with all jobs. */
export function checkAllJobPostings(): Promise<Job[]> {
  return apiRequest("/jobs/check-postings", { method: "POST" });
}

/** Record that the applicant saw for themselves that the posting is gone. */
export function markJobPostingGone(jobId: string): Promise<Job> {
  return apiRequest(`/jobs/${jobId}/posting-answer`, {
    method: "POST",
    body: { status: 404 },
  });
}

/** Undo that: the applicant saw that the posting is still open. */
export function markJobPostingOpen(jobId: string): Promise<Job> {
  return apiRequest(`/jobs/${jobId}/posting-answer`, {
    method: "POST",
    body: { status: 200, has_posting: true },
  });
}

/** Reads hiring mail (metadata only) and proposes applications; records nothing. */
export function findPastApplications(windowDays?: number): Promise<PastApplicationsResponse> {
  return apiRequest("/gmail/past-applications", {
    method: "POST",
    body: windowDays ? { window_days: windowDays } : {},
  });
}

/** Records a confirmed proposal: applied on its date, with its emails linked. */
export function recordPastApplication(jobId: string, record: PastApplicationRecord): Promise<Job> {
  return apiRequest(`/jobs/${jobId}/record-past-application`, { method: "POST", body: record });
}

export function markJobApplied(jobId: string): Promise<Job> {
  return apiRequest(`/jobs/${jobId}/mark-applied`, { method: "POST" });
}

export function unmarkJobApplied(jobId: string): Promise<Job> {
  return apiRequest(`/jobs/${jobId}/unmark-applied`, { method: "POST" });
}

export function getJob(jobId: string): Promise<Job> {
  return apiRequest(`/jobs/${jobId}`);
}

export function listMasterResumes(): Promise<MasterResume[]> {
  return apiRequest("/master-resumes");
}

export function createMasterResume(
  payload: MasterResumeCreate,
): Promise<MasterResume> {
  return apiRequest("/master-resumes", { method: "POST", body: payload });
}

export function listEvidenceBanks(): Promise<EvidenceBank[]> {
  return apiRequest("/evidence-banks");
}

export function createEvidenceBank(
  payload: EvidenceBankCreate,
): Promise<EvidenceBank> {
  return apiRequest("/evidence-banks", { method: "POST", body: payload });
}

export function listEvidenceSources(): Promise<EvidenceSource[]> {
  return apiRequest("/evidence-sources");
}

export function importMasterResumeFile(
  file: File,
): Promise<FileImportResult> {
  const form = new FormData();
  form.append("file", file);
  return apiUpload("/master-resumes/import-file", form);
}

export function importEvidenceSourceFile(
  file: File,
): Promise<FileImportResult> {
  const form = new FormData();
  form.append("file", file);
  return apiUpload("/evidence-sources/import-file", form);
}

export function resetLocalData(
  confirmation: string,
): Promise<ResetLocalDataResponse> {
  return apiRequest("/settings/reset-local-data", {
    method: "POST",
    body: { confirmation },
  });
}

export interface CreateRunPayload {
  job_id: string;
  // Omitted: the backend tailors from the resume content file and all evidence.
  master_resume_id?: string;
  evidence_bank_id?: string | null;
  evidence_source_ids?: string[];
  llm_provider?: string;
  /** The writing brief: tone, language and notes for this draft. */
  writing_brief?: {
    tone?: "plain" | "warm" | "formal";
    language?: string;
    notes?: string;
  };
}

export function createRun(payload: CreateRunPayload): Promise<ClaudeRun> {
  return apiRequest("/runs", { method: "POST", body: payload });
}

export function listRuns(): Promise<ClaudeRun[]> {
  return apiRequest("/runs");
}

export function getRun(runId: string): Promise<ClaudeRun> {
  return apiRequest(`/runs/${runId}`);
}

/**
 * Start a run on the server and return at once. The server invokes Claude and
 * imports the draft without any further call, so the page may be left. The
 * answer can be a different run of the same job that is already running.
 */
export function startRun(runId: string): Promise<ClaudeRun> {
  return apiRequest(`/runs/${runId}/start`, { method: "POST" });
}

export function getRunLog(runId: string): Promise<RunLog> {
  return apiRequest(`/runs/${runId}/log`);
}

export function getRunProgress(runId: string): Promise<RunProgress> {
  return apiRequest(`/runs/${runId}/progress`);
}

export function getRunRecruiterReview(
  runId: string,
): Promise<RecruiterReview> {
  return apiRequest(`/runs/${runId}/recruiter-review`);
}

export function importRun(runId: string): Promise<ResumeVersion> {
  return apiRequest(`/runs/${runId}/import`, { method: "POST" });
}

// ---- Resume export / download (task 122) ----

/**
 * Download a known run artifact (DOCX, markdown, audit). The backend sets a
 * ``Content-Disposition: attachment`` header with the human-readable
 * filename, which we honour when saving. Throws {@link ApiError} on a
 * missing/forbidden artifact so callers can surface a clear error.
 */
export function downloadRunArtifact(
  runId: string,
  artifactName: string,
): Promise<void> {
  return downloadFile(
    `/runs/${runId}/artifacts/${encodeURIComponent(artifactName)}/download`,
    artifactName,
  );
}

async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: apiHeaders("*/*"),
  });
  if (!response.ok) {
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    throw new ApiError(
      `Request to ${path} failed with status ${response.status}`,
      response.status,
      body,
    );
  }
  const blob = await response.blob();
  const filename =
    parseContentDispositionFilename(
      response.headers.get("content-disposition"),
    ) ?? fallbackName;
  triggerBrowserDownload(blob, filename);
}

/** Download the tailored resume DOCX — the headline run output. */
export function downloadRunResume(runId: string): Promise<void> {
  return downloadRunArtifact(runId, "tailored_resume.docx");
}

/** Copy a run's artifacts into the managed exports folder. */
export function exportRun(runId: string): Promise<RunExport> {
  return apiRequest(`/runs/${runId}/export`, { method: "POST" });
}

/** Read the app-managed exports folder path shown on the Settings page. */
export function getExportSettings(): Promise<ExportSettings> {
  return apiRequest("/settings/exports");
}

export function listResumeVersions(): Promise<ResumeVersion[]> {
  return apiRequest("/resume-versions");
}

export function getResumeVersion(versionId: string): Promise<ResumeVersion> {
  return apiRequest(`/resume-versions/${versionId}`);
}

export function approveResumeVersion(
  versionId: string,
): Promise<ResumeVersion> {
  return apiRequest(`/resume-versions/${versionId}/approve`, { method: "POST" });
}

/**
 * Approve a draft despite a blocking quality-gate finding. The plain
 * approve call answers 409 with `detail.error === "quality_gate"` for such a
 * draft; call this only after the user has read the findings and confirmed.
 */
export function approveResumeVersionAnyway(
  versionId: string,
): Promise<ResumeVersion> {
  return apiRequest(`/resume-versions/${versionId}/approve?override=true`, {
    method: "POST",
  });
}

export function openResumeVersionFile(versionId: string): Promise<void> {
  return apiRequest(`/files/open`, {
    method: "POST",
    body: { resume_version_id: versionId },
  });
}

export function submitRevisionFeedback(
  versionId: string,
  body: RevisionFeedbackCreate,
): Promise<RevisionFeedback> {
  return apiRequest(`/resume-versions/${versionId}/revision-feedback`, {
    method: "POST",
    body,
  });
}

/** Revision requests, oldest first; only one job's when ``jobId`` is given. */
export function listRevisionFeedbacks(jobId?: string): Promise<RevisionFeedback[]> {
  return apiRequest(
    jobId ? `/revision-feedbacks?job_id=${encodeURIComponent(jobId)}` : "/revision-feedbacks",
  );
}

// ---- Resume suggestion review (task 113) ----

export function getResumeSuggestions(
  versionId: string,
): Promise<ResumeSuggestions> {
  return apiRequest(`/resume-versions/${versionId}/suggestions`);
}

export function acceptSuggestion(
  versionId: string,
  suggestionId: string,
): Promise<ResumeSuggestion> {
  return apiRequest(
    `/resume-versions/${versionId}/suggestions/${suggestionId}/accept`,
    { method: "POST" },
  );
}

export function rejectSuggestion(
  versionId: string,
  suggestionId: string,
): Promise<ResumeSuggestion> {
  return apiRequest(
    `/resume-versions/${versionId}/suggestions/${suggestionId}/reject`,
    { method: "POST" },
  );
}

export function reviseSuggestion(
  versionId: string,
  suggestionId: string,
  instruction: string,
): Promise<ResumeSuggestion> {
  return apiRequest(
    `/resume-versions/${versionId}/suggestions/${suggestionId}/revise`,
    { method: "POST", body: { instruction } },
  );
}

/** Leave an entry (a job or project) out of the resume, or put it back. */
export function setEntryRemoved(
  versionId: string,
  entry: { section_id: string; entry_id: string },
  removed: boolean,
): Promise<ResumeSuggestions> {
  return apiRequest(`/resume-versions/${versionId}/removed-entries`, {
    method: "POST",
    body: { ...entry, removed },
  });
}

export function applyResumeSuggestions(
  versionId: string,
): Promise<ApplySuggestionsResult> {
  return apiRequest(`/resume-versions/${versionId}/apply-suggestions`, {
    method: "POST",
  });
}

export function createWordHandoff(runId: string): Promise<WordHandoffMetadata> {
  return apiRequest(`/runs/${runId}/word-handoff`, { method: "POST" });
}

export function getWordHandoff(runId: string): Promise<WordHandoffMetadata> {
  return apiRequest(`/runs/${runId}/word-handoff`);
}

export function getWordHandoffStatus(
  runId: string,
): Promise<WordHandoffStatus> {
  return apiRequest(`/runs/${runId}/word-handoff/status`);
}

export function getWordHandoffPrompt(
  runId: string,
): Promise<WordHandoffTextRead> {
  return apiRequest(`/runs/${runId}/word-handoff/prompt`);
}

export function getWordHandoffInstructions(
  runId: string,
): Promise<WordHandoffTextRead> {
  return apiRequest(`/runs/${runId}/word-handoff/instructions`);
}

export function importWordResult(
  runId: string,
): Promise<WordResultImportResponse> {
  return apiRequest(`/runs/${runId}/import-word-result`, { method: "POST" });
}

export function listLlmProviders(): Promise<LlmProvider[]> {
  return apiRequest("/llm-providers");
}

export function listPromptHarnesses(): Promise<PromptHarnessSummary[]> {
  return apiRequest("/prompts");
}

export function getPromptHarness(promptId: string): Promise<PromptHarnessDetail> {
  return apiRequest(`/prompts/${promptId}`);
}

export function savePromptOverride(
  promptId: string,
  content: string,
): Promise<PromptHarnessDetail> {
  return apiRequest(`/prompts/${promptId}/override`, {
    method: "PUT",
    body: { content },
  });
}

export function deletePromptOverride(
  promptId: string,
): Promise<PromptHarnessDetail> {
  return apiRequest(`/prompts/${promptId}/override`, { method: "DELETE" });
}

export function validatePromptHarness(
  promptId: string,
): Promise<PromptValidationResult> {
  return apiRequest(`/prompts/${promptId}/validate`, { method: "POST" });
}

export function getLlmProviderSetting(): Promise<LlmProviderSetting> {
  return apiRequest("/settings/llm-provider");
}

export function setLlmProviderSetting(
  defaultProvider: string,
): Promise<LlmProviderSetting> {
  return apiRequest("/settings/llm-provider", {
    method: "PUT",
    body: { default_provider: defaultProvider },
  });
}

export function getLocalLlmSettings(): Promise<LocalLlmSettings> {
  return apiRequest("/settings/local-llm");
}

export function setLocalLlmSettings(
  payload: LocalLlmSettingsUpdate,
): Promise<LocalLlmSettings> {
  return apiRequest("/settings/local-llm", { method: "PUT", body: payload });
}

export function testLocalLlmConnection(
  payload: LocalLlmTestRequest = {},
): Promise<LocalLlmTestResult> {
  return apiRequest("/llm/local/test-connection", {
    method: "POST",
    body: payload,
  });
}

/**
 * List the models installed on the configured local endpoint (task 135).
 *
 * Optional ``base_url`` / ``provider`` overrides mirror the connection-test
 * override rule, so the UI can list models for unsaved edits before saving.
 * Installed-model listing is Ollama-native only; for the OpenAI-compatible
 * provider the call returns ``ok = false`` with ``error_kind = "unsupported"``.
 */
export function listLocalLlmModels(
  overrides: { base_url?: string | null; provider?: string | null } = {},
): Promise<LocalLlmModelsResult> {
  const params = new URLSearchParams();
  if (overrides.base_url) params.set("base_url", overrides.base_url);
  if (overrides.provider) params.set("provider", overrides.provider);
  const query = params.toString();
  return apiRequest(`/llm/local/models${query ? `?${query}` : ""}`);
}

export function getLocalLlmDiagnostics(): Promise<LocalLlmDiagnosticsSnapshot> {
  return apiRequest("/admin/local-llm/diagnostics");
}

/** Fetch sanitized detail for a single local LLM request by ID (task 163). */
export function getLocalLlmRequestDetail(
  requestId: string,
): Promise<LocalLlmDiagnosticRecord> {
  return apiRequest(
    `/admin/local-llm/diagnostics/requests/${encodeURIComponent(requestId)}`,
  );
}

/**
 * Run a minimal raw JSON API probe against the configured Ollama endpoint
 * (task 153). Sends a tiny safe request and reports transport status,
 * thinking/content detection, JSON validity, and a sanitized curl command.
 */
export function runLocalLlmJsonProbe(): Promise<LocalLlmJsonProbeResult> {
  return apiRequest("/llm/local/probe-json", { method: "POST", body: "" });
}

/**
 * Explicitly pull (install) a model on the configured Ollama server (task 137).
 *
 * This is the only path that triggers a model pull — it never fires as a side
 * effect of any other flow, and the UI (task 139) gates it behind a
 * confirmation dialog. Pulling is Ollama-native only; a non-Ollama provider is
 * refused with HTTP 409 (surfaced as an {@link ApiError}).
 *
 * The backend streams newline-delimited JSON (NDJSON): an ``advisory`` line
 * first (disk/VRAM fit is unknown), one ``progress`` line per server update,
 * and a final ``result`` line. Each parsed event is delivered to ``onEvent`` as
 * it arrives so the caller can render live progress. Resolves once the stream
 * ends; rejects (without emitting events) when the request itself fails.
 */
export async function pullLocalLlmModel(
  payload: LocalLlmPullRequest,
  onEvent: (event: LocalLlmPullEvent) => void,
  options: { signal?: AbortSignal } = {},
): Promise<void> {
  const path = "/llm/local/pull";
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: {
      ...apiHeaders("application/x-ndjson"),
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
    signal: options.signal,
  });

  if (!response.ok || !response.body) {
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    throw new ApiError(
      `Request to ${path} failed with status ${response.status}`,
      response.status,
      body,
    );
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const flushLine = (line: string) => {
    const trimmed = line.trim();
    if (!trimmed) return;
    try {
      onEvent(JSON.parse(trimmed) as LocalLlmPullEvent);
    } catch {
      // Ignore a malformed line rather than abort the whole pull stream.
    }
  };

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let newlineIndex = buffer.indexOf("\n");
    while (newlineIndex >= 0) {
      flushLine(buffer.slice(0, newlineIndex));
      buffer = buffer.slice(newlineIndex + 1);
      newlineIndex = buffer.indexOf("\n");
    }
  }
  buffer += decoder.decode();
  flushLine(buffer);
}

export function listApplications(): Promise<Application[]> {
  return apiRequest("/applications");
}

export function getApplication(applicationId: string): Promise<Application> {
  return apiRequest(`/applications/${applicationId}`);
}

export function createApplication(
  payload: ApplicationCreate,
): Promise<Application> {
  return apiRequest("/applications", { method: "POST", body: payload });
}

export function submitApplication(
  applicationId: string,
): Promise<Application> {
  return apiRequest(`/applications/${applicationId}/submit`, {
    method: "POST",
  });
}

/**
 * Take back the last status move (``mark-*``) while nothing has happened
 * since. Answers 409 otherwise.
 */
export function undoApplicationMove(
  applicationId: string,
): Promise<Application> {
  return apiRequest(`/applications/${applicationId}/undo-move`, {
    method: "POST",
  });
}

export function markApplicationRejected(
  applicationId: string,
): Promise<Application> {
  return apiRequest(`/applications/${applicationId}/mark-rejected`, {
    method: "POST",
  });
}

export function markApplicationInterview(
  applicationId: string,
): Promise<Application> {
  return apiRequest(`/applications/${applicationId}/mark-interview`, {
    method: "POST",
  });
}

export function listApplicationEvents(
  applicationId: string,
): Promise<ApplicationEvent[]> {
  return apiRequest(`/applications/${applicationId}/events`);
}

export function markApplicationResponse(
  applicationId: string,
): Promise<Application> {
  return apiRequest(`/applications/${applicationId}/mark-response`, {
    method: "POST",
  });
}

export function markApplicationOffer(
  applicationId: string,
): Promise<Application> {
  return apiRequest(`/applications/${applicationId}/mark-offer`, {
    method: "POST",
  });
}

export function markApplicationWithdrawn(
  applicationId: string,
): Promise<Application> {
  return apiRequest(`/applications/${applicationId}/mark-withdrawn`, {
    method: "POST",
  });
}

/** Dashboard funnel and weekly counts; leave ``days`` out for all time. */
export function getApplicationInsights(
  days?: number,
): Promise<ApplicationInsights> {
  return apiRequest(
    days === undefined ? "/applications/insights" : `/applications/insights?days=${days}`,
  );
}

export function createApplicationEvent(
  applicationId: string,
  payload: ApplicationEventCreate,
): Promise<ApplicationEvent> {
  return apiRequest(`/applications/${applicationId}/events`, {
    method: "POST",
    body: payload,
  });
}

export function getGmailStatus(): Promise<GmailStatusResponse> {
  return apiRequest("/gmail/status");
}

export function getGmailAuthUrl(): Promise<GmailAuthUrlResponse> {
  return apiRequest("/gmail/auth-url");
}

export function getJSearchKey(): Promise<JSearchKeySettings> {
  return apiRequest("/settings/jsearch");
}

/** Saves the key; the answer shows only its last four characters. */
export function setJSearchKey(apiKey: string): Promise<JSearchKeySettings> {
  return apiRequest("/settings/jsearch", { method: "PUT", body: { api_key: apiKey } });
}

export function deleteJSearchKey(): Promise<JSearchKeySettings> {
  return apiRequest("/settings/jsearch", { method: "DELETE" });
}

export type ResumePages = 1 | 2;

export interface ResumeLengthSettings {
  default_pages: ResumePages;
}

export function getResumeLength(): Promise<ResumeLengthSettings> {
  return apiRequest("/settings/resume-length");
}

/** The page limit a new draft gets unless its writing brief sets one. */
export function setResumeLength(pages: ResumePages): Promise<ResumeLengthSettings> {
  return apiRequest("/settings/resume-length", { method: "PUT", body: { default_pages: pages } });
}

export function getGmailOAuthSettings(): Promise<GmailOAuthSettings> {
  return apiRequest("/settings/gmail-oauth");
}

export function setGmailOAuthSettings(
  payload: GmailOAuthSettingsUpdate,
): Promise<GmailOAuthSettings> {
  return apiRequest("/settings/gmail-oauth", { method: "PUT", body: payload });
}

export function deleteGmailOAuthSettings(): Promise<GmailOAuthSettings> {
  return apiRequest("/settings/gmail-oauth", { method: "DELETE" });
}

export interface SearchApplicationGmailPayload {
  max_results?: number;
  extra_terms?: string[];
  include_ats_terms?: boolean;
}

export function searchApplicationGmail(
  applicationId: string,
  payload: SearchApplicationGmailPayload = {},
): Promise<GmailSearchResponse> {
  const body = {
    max_results: payload.max_results ?? 10,
    include_ats_terms:
      payload.include_ats_terms === undefined
        ? true
        : payload.include_ats_terms,
    extra_terms: payload.extra_terms ?? [],
  };
  return apiRequest(`/applications/${applicationId}/gmail/search`, {
    method: "POST",
    body,
  });
}

export interface SyncApplicationsGmailPayload {
  max_applications?: number;
  max_results_per_application?: number;
  classify?: boolean;
  include_terminal?: boolean;
}

export function syncApplicationsGmail(
  payload: SyncApplicationsGmailPayload = {},
): Promise<GmailSyncApplicationsResponse> {
  const body: Record<string, unknown> = {};
  if (payload.max_applications !== undefined)
    body.max_applications = payload.max_applications;
  if (payload.max_results_per_application !== undefined)
    body.max_results_per_application = payload.max_results_per_application;
  if (payload.classify !== undefined) body.classify = payload.classify;
  if (payload.include_terminal !== undefined)
    body.include_terminal = payload.include_terminal;
  return apiRequest("/gmail/sync-applications", {
    method: "POST",
    body,
  });
}

export function classifyApplicationGmail(
  applicationId: string,
  candidate: GmailCandidateEmail,
): Promise<GmailClassificationResponse> {
  return apiRequest(`/applications/${applicationId}/gmail/classify`, {
    method: "POST",
    body: { candidate },
  });
}

export function listApplicationEmailLinks(
  applicationId: string,
): Promise<EmailLink[]> {
  return apiRequest(`/applications/${applicationId}/email-links`);
}

export function createApplicationEmailLink(
  applicationId: string,
  payload: EmailLinkCreatePayload,
): Promise<EmailLink> {
  return apiRequest(`/applications/${applicationId}/email-links`, {
    method: "POST",
    body: payload,
  });
}

// ---- Task 093: manual Gmail email linking --------------------------

export interface ListGmailCandidatesPayload {
  query?: string | null;
  max_results?: number;
  include_low_confidence?: boolean;
}

export function listGmailCandidates(
  applicationId: string,
  payload: ListGmailCandidatesPayload = {},
): Promise<GmailCandidatesResponse> {
  const body: Record<string, unknown> = {
    include_low_confidence:
      payload.include_low_confidence === undefined
        ? true
        : payload.include_low_confidence,
    max_results: payload.max_results ?? 20,
  };
  if (payload.query !== undefined && payload.query !== null) {
    body.query = payload.query;
  }
  return apiRequest(`/applications/${applicationId}/gmail/candidates`, {
    method: "POST",
    body,
  });
}

export function linkGmailEmail(
  applicationId: string,
  payload: GmailLinkEmailPayload,
): Promise<GmailLinkEmailResponse> {
  return apiRequest(`/applications/${applicationId}/gmail/link-email`, {
    method: "POST",
    body: payload,
  });
}

export function listLinkedGmailEmails(
  applicationId: string,
): Promise<GmailLinkedEmailsResponse> {
  return apiRequest(`/applications/${applicationId}/gmail/linked-emails`);
}

export function unlinkGmailEmail(
  applicationId: string,
  linkedEmailId: string,
): Promise<GmailUnlinkResponse> {
  return apiRequest(
    `/applications/${applicationId}/gmail/linked-emails/${linkedEmailId}`,
    { method: "DELETE" },
  );
}

// ---- Per-job evidence-source selection (task 158/159) ----

export function getJobEvidenceSelection(
  jobId: string,
): Promise<JobEvidenceSelection> {
  return apiRequest(`/jobs/${jobId}/evidence-selection`);
}

export function setJobEvidenceSelection(
  jobId: string,
  ids: string[],
): Promise<JobEvidenceSelection> {
  return apiRequest(`/jobs/${jobId}/evidence-selection`, {
    method: "PUT",
    body: { evidence_source_ids: ids },
  });
}

// ---- Filling an application on the employer's site ------------------------

/** How far the browser extension got filling one job's application form. */
export interface ApplicationFill {
  external_job_id: string;
  job_id: string | null;
  url: string | null;
  state: "requested" | "filling" | "needs_you" | "ready" | "error";
  step: string | null;
  detail: string | null;
  requested_at: string | null;
  updated_at: string | null;
}

/** Ask for a job's application to be filled; the answer has the page to open. */
export function launchApplicationFill(jobId: string): Promise<ApplicationFill> {
  return apiRequest("/application-form/launch", {
    method: "POST",
    body: { job_id: jobId },
  });
}

export function listApplicationFills(jobId?: string): Promise<ApplicationFill[]> {
  const query = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  return apiRequest(`/application-form/fills${query}`);
}

// ---- Phase 4: cover letters, interviews, offers ----

export function getCoverLetter(applicationId: string): Promise<CoverLetter> {
  return apiRequest(`/applications/${applicationId}/cover-letter`);
}

/** Write the letter and email (one model call). Never sends anything. */
export function writeCoverLetter(
  applicationId: string,
  replaceEdits = false,
): Promise<CoverLetter> {
  return apiRequest(`/applications/${applicationId}/cover-letter`, {
    method: "POST",
    body: { replace_edits: replaceEdits },
  });
}

/** The saved letter as a file, with the letterhead of its resume. */
export function downloadCoverLetter(
  applicationId: string,
  kind: "pdf" | "docx",
): Promise<void> {
  return downloadFile(
    `/applications/${applicationId}/cover-letter/file?kind=${kind}`,
    `cover-letter.${kind}`,
  );
}

export function saveCoverLetter(
  applicationId: string,
  changes: Partial<Pick<CoverLetter, "letter_markdown" | "email_subject" | "email_body">>,
): Promise<CoverLetter> {
  return apiRequest(`/applications/${applicationId}/cover-letter`, {
    method: "PATCH",
    body: changes,
  });
}

export function listInterviews(applicationId: string): Promise<Interview[]> {
  return apiRequest(`/applications/${applicationId}/interviews`);
}

export function addInterview(applicationId: string, input: InterviewInput): Promise<Interview> {
  return apiRequest(`/applications/${applicationId}/interviews`, {
    method: "POST",
    body: input,
  });
}

export function updateInterview(
  applicationId: string,
  interviewId: string,
  changes: Partial<InterviewInput> & { state?: InterviewState },
): Promise<Interview> {
  return apiRequest(`/applications/${applicationId}/interviews/${interviewId}`, {
    method: "PATCH",
    body: changes,
  });
}

export function deleteInterview(applicationId: string, interviewId: string): Promise<void> {
  return apiRequest(`/applications/${applicationId}/interviews/${interviewId}`, {
    method: "DELETE",
  });
}

export function getOffer(applicationId: string): Promise<Offer> {
  return apiRequest(`/applications/${applicationId}/offer`);
}

export function saveOffer(applicationId: string, input: OfferInput): Promise<Offer> {
  return apiRequest(`/applications/${applicationId}/offer`, { method: "PUT", body: input });
}

export function deleteOffer(applicationId: string): Promise<void> {
  return apiRequest(`/applications/${applicationId}/offer`, { method: "DELETE" });
}

export function listUpcoming(days = 14): Promise<UpcomingItem[]> {
  return apiRequest(`/applications/upcoming?days=${days}`);
}
