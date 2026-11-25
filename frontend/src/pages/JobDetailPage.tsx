import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  createApplication,
  createRun,
  createWordHandoff,
  getJob,
  getJobEvidenceSelection,
  getRun,
  getLlmProviderSetting,
  getWordHandoffInstructions,
  getWordHandoffPrompt,
  getWordHandoffStatus,
  importRun,
  importWordResult,
  listApplications,
  listEvidenceBanks,
  listEvidenceSources,
  listMasterResumes,
  listResumeVersions,
  listRevisionFeedbacks,
  listRuns,
  setJobEvidenceSelection,
  startRun,
} from "../api";
import type {
  Application,
  ClaudeRun,
  EvidenceBank,
  EvidenceSource,
  Job,
  LlmProvider,
  MasterResume,
  ResumeVersion,
  RevisionFeedback,
  WordHandoffMetadata,
  WordHandoffStatus,
  WordResultImportResponse,
} from "../api";
import { extractApiDetail } from "../lib/api-errors";
import {
  draftLabel,
  draftStatusLabel,
  formatElapsedSince,
  parseTimestamp,
  runStartTimestamp,
} from "../lib/workflow";
import {
  RunActivityPanel,
  useRunLogPolling,
  useRunProgressPolling,
} from "./RunDetailPage";
import {
  JobFitCard,
  WORK_POLL_INTERVAL_MS,
  fitView,
  isSkipWarning,
  isWaitingForOperator,
  runImportFailed,
  runInProgress,
  runNotStarted,
  usePollWhile,
  verdictLabel,
} from "../components/jobs";
import { PageHeader } from "../components/ui";

const STEP_TITLES = [
  "Read the job description",
  "Choose resume source",
  "Generate a draft",
  "Review and approve drafts",
  "Send your application",
] as const;

const SKIP_WARNING_ID = "fit-skip-warning";

/** The warning for a job whose fit verdict is skip; null for any other job. */
function skipWarningText(job: Job): string | null {
  if (!isSkipWarning(job)) return null;
  const view = fitView(job);
  const dealbreakers = view.kind === "scored" ? (view.fit?.dealbreakers_hit ?? []) : [];
  const verdict = `This job scored ${verdictLabel("skip")} for your fit.`;
  return dealbreakers.length > 0
    ? `${verdict} Dealbreakers hit: ${dealbreakers.join("; ")}.`
    : verdict;
}

function formatTimestamp(value: string | null): string {
  const parsed = parseTimestamp(value);
  if (!parsed) return "—";
  return parsed.toLocaleString();
}

function WorkspaceStep({
  index,
  title,
  children,
}: {
  index: number;
  title: string;
  children: ReactNode;
}) {
  return (
    <section
      className="workspace-step"
      aria-label={`Step ${index}: ${title}`}
    >
      <header className="workspace-step-header">
        <span className="workspace-step-index" aria-hidden="true">
          {index}
        </span>
        <h3 className="workspace-step-title">{title}</h3>
      </header>
      <div className="workspace-step-body">{children}</div>
    </section>
  );
}

const EXPECTED_WORD_OUTPUT_DISPLAY = "output/word_tailored_resume.docx";

function HandoffFileLine({
  file,
}: {
  file: { name: string; path: string; exists: boolean };
}) {
  return (
    <li className="word-handoff-file">
      <span
        className="word-handoff-file-mark"
        aria-hidden="true"
      >
        {file.exists ? "✓" : "✗"}
      </span>
      <span className="word-handoff-file-name">{file.name}</span>
      <code className="word-handoff-file-path">{file.path}</code>
      <span className="visually-hidden">
        {file.exists ? "present" : "missing"}
      </span>
    </li>
  );
}

function WordHandoffPanel({
  handoff,
  status,
  copyState,
  onCopyPrompt,
  onImport,
  importing,
  importResult,
  importError,
  onRegenerate,
  regenerating,
}: {
  // Inline prompt + instructions text. Only meaningful when ``status.state``
  // is ``prepared`` or further along — for the not-prepared and missing-files
  // branches we never render the prompt/instructions blocks at all.
  handoff: {
    runId: string;
    metadata: WordHandoffMetadata;
    promptText: string;
    instructionsText: string;
  };
  status: WordHandoffStatus;
  copyState: "idle" | "copied";
  onCopyPrompt: () => void;
  onImport: () => void;
  importing: boolean;
  importResult: WordResultImportResponse | null;
  importError: string | null;
  onRegenerate: () => void;
  regenerating: boolean;
}) {
  const sourceMissing = !status.files.resume_docx.exists;
  const isWaiting =
    importResult !== null && importResult.status !== "completed";
  const isImported =
    (importResult !== null && importResult.status === "completed") ||
    status.state === "imported";
  const showImportReady =
    status.state === "import_ready" || isImported || isWaiting;

  if (status.state === "missing_files") {
    return (
      <section
        className="word-handoff-panel"
        aria-label="Claude for Word handoff"
      >
        <h4>Handoff folder exists, but required files are missing</h4>
        <p className="word-handoff-warning" role="alert">
          The folder is at <code>{status.handoff_dir}</code> but these files
          are missing:
        </p>
        <ul className="word-handoff-files">
          {status.missing_required_files.map((name) => (
            <li key={name} className="word-handoff-file">
              <span className="word-handoff-file-mark" aria-hidden="true">
                ✗
              </span>
              <span className="word-handoff-file-name">{name}</span>
            </li>
          ))}
        </ul>
        <button
          type="button"
          onClick={onRegenerate}
          disabled={regenerating}
        >
          {regenerating ? "Regenerating…" : "Regenerate handoff package"}
        </button>
      </section>
    );
  }

  return (
    <section
      className="word-handoff-panel"
      aria-label="Claude for Word handoff"
    >
      <h4>Claude for Word handoff ready</h4>
      <p className="word-handoff-save-path">
        Folder: <code>{status.handoff_dir}</code>
      </p>
      <ul className="word-handoff-files">
        <HandoffFileLine file={status.files.resume_docx} />
        <HandoffFileLine file={status.files.prompt_txt} />
        <HandoffFileLine file={status.files.instructions_md} />
      </ul>
      <ol className="word-handoff-steps">
        <li>Open the prepared DOCX in Word</li>
        <li>Open Claude for Word</li>
        <li>Paste the generated prompt</li>
        <li>
          Save as <code>{EXPECTED_WORD_OUTPUT_DISPLAY}</code>
        </li>
        <li>Click Import Word Result</li>
      </ol>
      {sourceMissing ? (
        <p role="alert" className="word-handoff-warning">
          No source DOCX was found in this run's input. The prompt and
          instructions are still available below, but you will need to open
          your master resume DOCX in Word manually.
        </p>
      ) : null}
      <p className="word-handoff-save-path">
        Expected save path:{" "}
        <code>{EXPECTED_WORD_OUTPUT_DISPLAY}</code>
      </p>
      <div className="word-handoff-prompt">
        <div className="word-handoff-prompt-header">
          <h5>Prompt</h5>
          <button
            type="button"
            onClick={onCopyPrompt}
            aria-label="Copy prompt"
          >
            {copyState === "copied" ? "Copied" : "Copy prompt"}
          </button>
        </div>
        <textarea
          className="word-handoff-prompt-text"
          aria-label="Claude for Word prompt"
          value={handoff.promptText}
          readOnly
          rows={8}
        />
      </div>
      <div className="word-handoff-instructions">
        <h5>Instructions</h5>
        <pre className="word-handoff-instructions-text">
          {handoff.instructionsText}
        </pre>
      </div>
      {showImportReady ? (
        <div className="word-handoff-import">
          <button
            type="button"
            onClick={onImport}
            disabled={importing}
          >
            {importing ? "Importing…" : "Import Word Result"}
          </button>
          {importError ? (
            <p role="alert" className="error">
              {importError}
            </p>
          ) : null}
          {isWaiting ? (
            <p role="status" className="word-handoff-waiting">
              Waiting for Word result. Save the completed document as{" "}
              <code>{EXPECTED_WORD_OUTPUT_DISPLAY}</code>, then click
              Import again.
            </p>
          ) : null}
          {isImported ? (
            <p role="status" className="word-handoff-success">
              Imported. Final resume available at{" "}
              <code>
                {importResult?.final_resume ??
                  status.files.final_resume_docx.path}
              </code>
              .
            </p>
          ) : null}
        </div>
      ) : (
        <p className="word-handoff-waiting" role="status">
          Word result not detected yet at{" "}
          <code>{EXPECTED_WORD_OUTPUT_DISPLAY}</code>. The Import button
          appears here once you save the completed document at that path.
        </p>
      )}
    </section>
  );
}

export function JobDetailPage() {
  const { jobId } = useParams<{ jobId: string }>();
  const navigate = useNavigate();
  const [job, setJob] = useState<Job | null>(null);
  const [resumes, setResumes] = useState<MasterResume[] | null>(null);
  const [evidenceBanks, setEvidenceBanks] = useState<EvidenceBank[] | null>(
    null,
  );
  const [evidenceSources, setEvidenceSources] = useState<
    EvidenceSource[] | null
  >(null);
  const [selectedEvidenceSourceIds, setSelectedEvidenceSourceIds] = useState<
    string[]
  >([]);
  const [resumeVersions, setResumeVersions] = useState<ResumeVersion[] | null>(
    null,
  );
  const [runs, setRuns] = useState<ClaudeRun[] | null>(null);
  const [applications, setApplications] = useState<Application[] | null>(null);
  const [revisionFeedbacks, setRevisionFeedbacks] = useState<
    RevisionFeedback[]
  >([]);
  const [selectedResumeId, setSelectedResumeId] = useState<string>("");
  // ``selectedBankId`` is preserved as state so older test fixtures (and
  // any callers that still funnel a single bank id through this page)
  // continue to send ``evidence_bank_id`` in the create-run payload. The
  // new multi-select UI populates ``evidence_source_ids`` instead, so
  // ``selectedBankId`` stays an empty string in normal use.
  const [selectedBankId] = useState<string>("");
  const [loadError, setLoadError] = useState<string | null>(null);
  const [generateError, setGenerateError] = useState<string | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const [isGenerating, setIsGenerating] = useState(false);
  const [isImporting, setIsImporting] = useState(false);
  const [nowTick, setNowTick] = useState(() => Date.now());
  const trackedRunIdRef = useRef<string | null>(null);
  const [applyError, setApplyError] = useState<string | null>(null);
  const [applyingVersionId, setApplyingVersionId] = useState<string | null>(
    null,
  );
  const [descriptionOpen, setDescriptionOpen] = useState(false);
  const [wordHandoff, setWordHandoff] = useState<{
    runId: string;
    metadata: WordHandoffMetadata;
    promptText: string;
    instructionsText: string;
  } | null>(null);
  const [wordHandoffStatus, setWordHandoffStatus] =
    useState<WordHandoffStatus | null>(null);
  const [isPreparingWordHandoff, setIsPreparingWordHandoff] = useState(false);
  const [wordHandoffError, setWordHandoffError] = useState<string | null>(null);
  const [isImportingWordResult, setIsImportingWordResult] = useState(false);
  const [wordImportResult, setWordImportResult] =
    useState<WordResultImportResponse | null>(null);
  const [wordImportError, setWordImportError] = useState<string | null>(null);
  const [copyState, setCopyState] = useState<"idle" | "copied">("idle");
  const [llmProviders, setLlmProviders] = useState<LlmProvider[] | null>(null);
  const [defaultProviderId, setDefaultProviderId] = useState<string>("");
  const [selectedProviderId, setSelectedProviderId] = useState<string>("");

  useEffect(() => {
    if (!jobId) return;
    let cancelled = false;
    Promise.all([
      getJob(jobId),
      listMasterResumes(),
      listEvidenceBanks(),
      listResumeVersions(),
      listRuns(),
      listApplications(),
    ])
      .then(([j, r, e, v, runRows, appRows]) => {
        if (cancelled) return;
        setJob(j);
        setResumes(r);
        setEvidenceBanks(e);
        setResumeVersions(v.filter((version) => version.job_id === jobId));
        setRuns(runRows.filter((run) => run.job_id === jobId));
        setApplications(appRows.filter((app) => app.job_id === jobId));
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setLoadError(extractApiDetail(err));
      });
    // listEvidenceSources is fetched separately so older test mocks that
    // omit the export still allow the page to render (mirrors the
    // existing pattern for getLlmProviderSetting).
    try {
      listEvidenceSources()
        .then((sources) => {
          if (cancelled) return;
          setEvidenceSources(sources);
        })
        .catch(() => {
          if (cancelled) return;
          setEvidenceSources([]);
        });
    } catch {
      setEvidenceSources([]);
    }
    listRevisionFeedbacks()
      .then((rows) => {
        if (cancelled) return;
        setRevisionFeedbacks(rows.filter((rf) => rf.job_id === jobId));
      })
      .catch(() => {
        if (cancelled) return;
        setRevisionFeedbacks([]);
      });
    // Wrapped in try/catch so older test mocks that omit this export still
    // render the page. A failed fetch leaves the selection empty, which is
    // the pre-task-159 default.
    try {
      getJobEvidenceSelection(jobId)
        .then((sel) => {
          if (cancelled) return;
          setSelectedEvidenceSourceIds(sel.evidence_source_ids);
        })
        .catch(() => {
          // Leave selection empty on error.
        });
    } catch {
      // getJobEvidenceSelection not available in this test environment.
    }
    // Wrapped in try/catch because some legacy JobDetailPage test mocks omit
    // this export from `../api`; vitest throws at call-time in that case.
    // A failure here just disables the selector — generation still works
    // and falls back to the backend's persisted default.
    try {
      getLlmProviderSetting()
        .then((data) => {
          if (cancelled) return;
          setLlmProviders(data.available);
          setDefaultProviderId(data.default_provider);
          setSelectedProviderId(data.default_provider);
        })
        .catch(() => {
          if (cancelled) return;
          setLlmProviders([]);
        });
    } catch {
      setLlmProviders([]);
    }
    return () => {
      cancelled = true;
    };
  }, [jobId]);

  async function handleCreateApplication(versionId: string) {
    if (!jobId) return;
    setApplyingVersionId(versionId);
    setApplyError(null);
    try {
      const application = await createApplication({
        job_id: jobId,
        resume_version_id: versionId,
        status: "approved",
      });
      navigate(`/applications/${application.id}`);
    } catch (err: unknown) {
      setApplyError(extractApiDetail(err));
    } finally {
      setApplyingVersionId(null);
    }
  }

  const mergeRun = useCallback((updated: ClaudeRun) => {
    setRuns((prev) => {
      if (!prev) return [updated];
      const without = prev.filter((r) => r.id !== updated.id);
      return [...without, updated];
    });
  }, []);

  async function handleGenerate() {
    if (!jobId) return;
    if (!selectedResumeId) {
      setGenerateError("Pick a master resume before generating a draft.");
      return;
    }
    setIsGenerating(true);
    setGenerateError(null);
    setImportError(null);
    try {
      const payload: Parameters<typeof createRun>[0] = {
        job_id: jobId,
        master_resume_id: selectedResumeId,
        evidence_bank_id: selectedBankId || null,
      };
      if (selectedEvidenceSourceIds.length > 0) {
        payload.evidence_source_ids = selectedEvidenceSourceIds;
      }
      if (
        selectedProviderId &&
        selectedProviderId !== defaultProviderId
      ) {
        payload.llm_provider = selectedProviderId;
      }
      const run = await createRun(payload);
      try {
        // The server runs the tailoring and imports the draft; this page only
        // follows it. When another run of this job is already running, the
        // server hands that run back, and that is the one to show.
        const started = await startRun(run.id);
        mergeRun(started);
        if (started.id !== run.id) mergeRun(run);
      } catch (err: unknown) {
        // The run exists but was not started: show it so it can be started.
        mergeRun(run);
        throw err;
      }
    } catch (err: unknown) {
      setGenerateError(extractApiDetail(err));
    } finally {
      setIsGenerating(false);
    }
  }

  // Start a run that was created but never started.
  async function handleStartRun(runId: string) {
    setGenerateError(null);
    setIsGenerating(true);
    try {
      mergeRun(await startRun(runId));
    } catch (err: unknown) {
      setGenerateError(extractApiDetail(err));
    } finally {
      setIsGenerating(false);
    }
  }

  // Load the draft again after the server finished the run but could not
  // import it. The only import the browser makes, and only on request.
  async function handleImportAgain(runId: string) {
    setIsImporting(true);
    setImportError(null);
    try {
      const version = await importRun(runId);
      setResumeVersions((prev) => {
        if (!prev) return [version];
        const without = prev.filter((v) => v.id !== version.id);
        return [...without, version];
      });
      const refreshed = await getRun(runId).catch(() => null);
      if (refreshed) mergeRun(refreshed);
    } catch (err: unknown) {
      setImportError(extractApiDetail(err));
    } finally {
      setIsImporting(false);
    }
  }

  async function refreshWordHandoffStatus(runId: string) {
    try {
      const next = await getWordHandoffStatus(runId);
      setWordHandoffStatus(next);
      return next;
    } catch {
      // Best-effort: status is a UI hint, not a hard prerequisite. If the
      // endpoint is unreachable the panel just won't show the file list.
      return null;
    }
  }

  async function handlePrepareWordHandoff() {
    if (!jobId) return;
    if (!selectedResumeId) {
      setWordHandoffError(
        "Pick a master resume before preparing the Word handoff.",
      );
      return;
    }
    setIsPreparingWordHandoff(true);
    setWordHandoffError(null);
    setWordImportError(null);
    setWordImportResult(null);
    try {
      const wordPayload: Parameters<typeof createRun>[0] = {
        job_id: jobId,
        master_resume_id: selectedResumeId,
        evidence_bank_id: selectedBankId || null,
      };
      if (selectedEvidenceSourceIds.length > 0) {
        wordPayload.evidence_source_ids = selectedEvidenceSourceIds;
      }
      const run = await createRun(wordPayload);
      setRuns((prev) => (prev ? [...prev, run] : [run]));
      const metadata = await createWordHandoff(run.id);
      // The create response predates the handoff, so mark the run as waiting
      // for the operator; otherwise it reads as a run that was never started.
      mergeRun({ ...run, tailoring_method: "word_handoff" });
      const [prompt, instructions] = await Promise.all([
        getWordHandoffPrompt(run.id),
        getWordHandoffInstructions(run.id),
      ]);
      setWordHandoff({
        runId: run.id,
        metadata,
        promptText: prompt.content,
        instructionsText: instructions.content,
      });
      // Verify on disk what the API just claimed to write. This is what
      // gates the "prepared" UI — see task 112.
      await refreshWordHandoffStatus(run.id);
    } catch (err: unknown) {
      setWordHandoffError(extractApiDetail(err));
    } finally {
      setIsPreparingWordHandoff(false);
    }
  }

  async function handleRegenerateWordHandoff() {
    if (!wordHandoff) return;
    setIsPreparingWordHandoff(true);
    setWordHandoffError(null);
    try {
      const metadata = await createWordHandoff(wordHandoff.runId);
      const [prompt, instructions] = await Promise.all([
        getWordHandoffPrompt(wordHandoff.runId),
        getWordHandoffInstructions(wordHandoff.runId),
      ]);
      setWordHandoff({
        runId: wordHandoff.runId,
        metadata,
        promptText: prompt.content,
        instructionsText: instructions.content,
      });
      await refreshWordHandoffStatus(wordHandoff.runId);
    } catch (err: unknown) {
      setWordHandoffError(extractApiDetail(err));
    } finally {
      setIsPreparingWordHandoff(false);
    }
  }

  async function handleImportWordResult() {
    if (!wordHandoff) return;
    setIsImportingWordResult(true);
    setWordImportError(null);
    try {
      const response = await importWordResult(wordHandoff.runId);
      setWordImportResult(response);
      // The import either created ``output/final_resume.docx`` or noted that
      // the source DOCX was missing — either way the status changes, so
      // refresh to keep the panel in sync with disk.
      await refreshWordHandoffStatus(wordHandoff.runId);
    } catch (err: unknown) {
      setWordImportError(extractApiDetail(err));
    } finally {
      setIsImportingWordResult(false);
    }
  }

  async function handleCopyPrompt() {
    if (!wordHandoff) return;
    try {
      await navigator.clipboard.writeText(wordHandoff.promptText);
      setCopyState("copied");
      window.setTimeout(() => setCopyState("idle"), 1500);
    } catch {
      // Clipboard may be unavailable (e.g. insecure context); the prompt
      // textarea is still visible and selectable so the user has a fallback.
    }
  }

  const orderedDrafts = useMemo(() => {
    if (!resumeVersions) return [];
    return [...resumeVersions].sort((a, b) =>
      a.created_at.localeCompare(b.created_at),
    );
  }, [resumeVersions]);

  const revisionFollowupRunToSource = useMemo(() => {
    const map = new Map<string, string>();
    for (const rf of revisionFeedbacks) {
      if (rf.followup_claude_run_id) {
        map.set(rf.followup_claude_run_id, rf.source_resume_version_id);
      }
    }
    return map;
  }, [revisionFeedbacks]);

  const revisesLabelForDraft = useMemo(() => {
    const labels = new Map<string, string>();
    for (const draft of orderedDrafts) {
      if (!draft.claude_run_id) continue;
      const sourceId = revisionFollowupRunToSource.get(draft.claude_run_id);
      if (!sourceId) continue;
      const sourceIndex = orderedDrafts.findIndex((d) => d.id === sourceId);
      if (sourceIndex < 0) continue;
      labels.set(draft.id, `revises ${draftLabel(sourceIndex)}`);
    }
    return labels;
  }, [orderedDrafts, revisionFollowupRunToSource]);

  // The run this page follows: a run the server is working on if there is one
  // (it runs one run per job at a time), otherwise the newest. A Word handoff
  // run that was only prepared waits for the operator, so it never stands in
  // for work the server does.
  const latestRun = useMemo(() => {
    if (!runs || runs.length === 0) return null;
    const followed = runs.filter((r) => !isWaitingForOperator(r));
    if (followed.length === 0) return null;
    const newestFirst = [...followed].sort((a, b) =>
      b.created_at.localeCompare(a.created_at),
    );
    return (
      newestFirst.find((r) => runInProgress(r, resumeVersions ?? [])) ??
      newestFirst[0]
    );
  }, [runs, resumeVersions]);

  const latestRunInProgress =
    latestRun && resumeVersions ? runInProgress(latestRun, resumeVersions) : false;

  // The server tailors the run and imports its draft; this page reads the
  // run's state until it is done, so leaving the page and coming back (or
  // reloading it) picks the work up where it is.
  const latestRunId = latestRun?.id ?? null;
  usePollWhile({
    active: latestRunInProgress,
    key: latestRunId,
    intervalMs: WORK_POLL_INTERVAL_MS,
    tick: async () => {
      if (!latestRunId) return;
      mergeRun(await getRun(latestRunId));
    },
  });

  // Scoring runs on the server and finishes even if this page was left, so a
  // job loaded while it is being scored shows "Scoring…" and is reloaded until
  // the flag clears, which leaves the new score (or the previous one when the
  // scoring failed).
  usePollWhile({
    active: job?.fit_scoring === true,
    key: jobId ?? null,
    intervalMs: WORK_POLL_INTERVAL_MS,
    tick: async () => {
      if (!jobId) return;
      const fresh = await getJob(jobId);
      setJob((cur) => (cur && cur.id === fresh.id ? fresh : cur));
    },
  });

  // Once the run is imported, load the draft it produced.
  const latestRunImportedWithoutDraft =
    !!latestRun &&
    latestRun.status === "imported" &&
    !!resumeVersions &&
    !resumeVersions.some((v) => v.claude_run_id === latestRun.id);
  useEffect(() => {
    if (!latestRunImportedWithoutDraft || !jobId) return;
    let cancelled = false;
    listResumeVersions()
      .then((rows) => {
        if (cancelled) return;
        setResumeVersions(rows.filter((v) => v.job_id === jobId));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [latestRunImportedWithoutDraft, latestRunId, jobId]);

  // Poll the Word handoff status while the panel is showing and the run
  // is not yet imported, so the Import Word Result button appears as soon
  // as the operator saves output/word_tailored_resume.docx on disk.
  const handoffRunId = wordHandoff?.runId ?? null;
  const handoffPollActive =
    handoffRunId !== null &&
    wordHandoffStatus !== null &&
    wordHandoffStatus.state !== "imported";
  useEffect(() => {
    if (!handoffPollActive || !handoffRunId) return;
    const id = setInterval(() => {
      void refreshWordHandoffStatus(handoffRunId);
    }, 4000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [handoffPollActive, handoffRunId]);

  // Live recent-activity feed for the most-recent run. Active until the run
  // reaches a terminal state; the final lines stay visible after failure or
  // import so the user sees what happened.
  const logPollingActive = latestRunInProgress;
  const {
    lines: latestRunLogLines,
    hasLoadedOnce: latestRunLogLoaded,
    truncated: latestRunLogTruncated,
  } = useRunLogPolling({
    runId: latestRun?.id ?? null,
    active: logPollingActive,
  });
  const {
    lines: latestRunProgressLines,
    hasLoadedOnce: latestRunProgressLoaded,
    truncated: latestRunProgressTruncated,
  } = useRunProgressPolling({
    runId: latestRun?.id ?? null,
    active: logPollingActive,
  });
  const activityHasLoadedOnce =
    latestRunProgressLoaded || latestRunLogLoaded;
  const activityTruncated =
    latestRunProgressLines.length > 0
      ? latestRunProgressTruncated
      : latestRunLogTruncated;

  // Reset import error when the user starts a new run.
  useEffect(() => {
    const id = latestRun?.id ?? null;
    if (id !== trackedRunIdRef.current) {
      trackedRunIdRef.current = id;
      setImportError(null);
    }
  }, [latestRun?.id]);

  // Tick the elapsed-time display while a run is active.
  const runActiveForTick = latestRunInProgress;
  useEffect(() => {
    if (!runActiveForTick) return;
    const id = setInterval(() => setNowTick(Date.now()), 1000);
    return () => clearInterval(id);
  }, [runActiveForTick]);

  if (loadError) {
    return (
      <section className="job-detail">
        <h2>Job</h2>
        <p role="alert" className="error">
          {loadError}
        </p>
      </section>
    );
  }

  if (
    !job ||
    !resumes ||
    !evidenceBanks ||
    !resumeVersions ||
    !runs ||
    !applications
  ) {
    return (
      <section className="job-detail">
        <h2>Job</h2>
        <p>Loading…</p>
      </section>
    );
  }

  const hasSubmittedApplication = applications.some(
    (a) => a.status === "submitted",
  );
  const submittedApplication = applications.find(
    (a) => a.status === "submitted",
  );
  const approvedDrafts = orderedDrafts.filter((v) => v.approved_at !== null);
  const hasPriorRuns = runs.length > 0;
  const skipWarning = skipWarningText(job);
  const latestRunVersion = latestRun
    ? resumeVersions.find((v) => v.claude_run_id === latestRun.id) ?? null
    : null;
  const latestRunActive = latestRunInProgress;
  const latestRunImportFailed = latestRun
    ? runImportFailed(latestRun, resumeVersions)
    : false;
  const latestRunNotStarted = latestRun ? runNotStarted(latestRun) : false;
  // Step-3 progress copy — must match the task's wording.
  let progressCopy: { title: string; detail: string | null } | null = null;
  let progressTone:
    | "running"
    | "loading"
    | "ready"
    | "failed"
    | "idle"
    | null = null;
  if (latestRun) {
    if (latestRun.status === "failed") {
      progressCopy = {
        title: "Tailoring failed",
        detail: latestRun.error_message ?? null,
      };
      progressTone = "failed";
    } else if (latestRunImportFailed) {
      progressCopy = {
        title:
          "The tailoring run finished, but the draft could not be loaded.",
        detail: importError ?? latestRun.error_message ?? null,
      };
      progressTone = "failed";
    } else if (latestRunVersion || latestRun.status === "imported") {
      progressCopy = { title: "Draft ready to review.", detail: null };
      progressTone = "ready";
    } else if (latestRun.status === "completed") {
      progressCopy = {
        title: "Tailoring finished. Loading the generated draft…",
        detail: null,
      };
      progressTone = "loading";
    } else if (latestRunNotStarted) {
      progressCopy = {
        title: "Draft not started",
        detail: "This run was created but never started.",
      };
      progressTone = "idle";
    } else {
      progressCopy = {
        title: "Tailoring in progress…",
        detail:
          "The app is generating a draft using your selected resume and evidence bank. This can take a little while.",
      };
      progressTone = "running";
    }
  }

  const elapsedLabel = latestRun && latestRunActive
    ? formatElapsedSince(runStartTimestamp(latestRun), new Date(nowTick))
    : null;

  const latestRunProviderName = latestRun?.llm_provider && llmProviders
    ? (llmProviders.find((p) => p.id === latestRun.llm_provider)?.display_name
        ?? latestRun.llm_provider)
    : null;

  const headerMeta = (
    <>
      {job.location ? <p className="job-meta">{job.location}</p> : null}
      {job.external_url ? (
        <p className="job-meta">
          <a
            href={job.canonical_url ?? job.external_url}
            target="_blank"
            rel="noreferrer"
          >
            {job.canonical_url ?? job.external_url}
          </a>
        </p>
      ) : null}
      {job.source_url &&
      job.canonical_url &&
      job.source_url !== job.canonical_url ? (
        <details className="job-source-url" data-testid="job-source-url">
          <summary>Original captured URL</summary>
          <p className="job-source-url-value">{job.source_url}</p>
        </details>
      ) : null}
    </>
  );

  const selectedResume = selectedResumeId
    ? resumes.find((r) => r.id === selectedResumeId) ?? null
    : null;
  const selectedEvidenceCount = selectedEvidenceSourceIds.length;
  const tailoringMethodLabel =
    selectedProviderId && llmProviders
      ? llmProviders.find((p) => p.id === selectedProviderId)?.display_name ?? "Auto"
      : "Auto (CLI)";
  const tailoringSetupAside = (
    <aside
      className="workspace-aside"
      aria-label="Tailoring setup"
      data-testid="tailoring-setup-panel"
    >
      <div className="section-card tailoring-setup">
        <header className="section-card-header">
          <div className="section-card-titles">
            <h4>Tailoring setup</h4>
            <p className="section-card-description">
              Quick view of the inputs that drive the next draft.
            </p>
          </div>
        </header>
        <div className="section-card-body">
          <div className="tailoring-setup-field">
            <span className="tailoring-setup-label">Primary resume</span>
            <span className="tailoring-setup-value">
              {selectedResume
                ? selectedResume.name
                : "Not selected — choose one in step 2."}
            </span>
          </div>
          <div className="tailoring-setup-field">
            <span className="tailoring-setup-label">Evidence sources</span>
            <span className="tailoring-setup-value">
              {evidenceSources === null
                ? "Loading…"
                : evidenceSources.length === 0
                  ? "None available."
                  : selectedEvidenceCount === 0
                    ? "None selected (optional)"
                    : `${selectedEvidenceCount} selected`}
            </span>
          </div>
          <div className="tailoring-setup-field">
            <span className="tailoring-setup-label">Tailoring method</span>
            <span className="tailoring-setup-value">{tailoringMethodLabel}</span>
          </div>
          {latestRun ? (
            <div className="tailoring-setup-field">
              <span className="tailoring-setup-label">Latest run</span>
              <span className="tailoring-setup-value">
                <Link to={`/runs/${latestRun.id}`}>
                  {latestRun.status.replace(/_/g, " ")}
                </Link>
                {latestRunProviderName ? ` · ${latestRunProviderName}` : null}
              </span>
            </div>
          ) : null}
          <p className="tailoring-setup-hint">
            Use step 3 below to generate a draft, or hand off to Claude for
            Word for ATS-preserving edits.
          </p>
        </div>
      </div>

      <div className="section-card">
        <header className="section-card-header">
          <div className="section-card-titles">
            <h4>Workspace summary</h4>
          </div>
        </header>
        <div className="section-card-body">
          <p className="tailoring-setup-hint">
            {orderedDrafts.length} draft
            {orderedDrafts.length === 1 ? "" : "s"} ·{" "}
            {runs.length} run{runs.length === 1 ? "" : "s"} ·{" "}
            {applications.length} application
            {applications.length === 1 ? "" : "s"}
          </p>
        </div>
      </div>
    </aside>
  );

  return (
    <section className="job-detail">
      <PageHeader
        title={`${job.title} — ${job.company}`}
        meta={headerMeta}
      />

      <div className="workspace-layout">
        <div className="workspace-main">
          <ol className="workspace-steps" aria-label="Job workspace">
        <li>
          <WorkspaceStep index={1} title={STEP_TITLES[0]}>
            <p className="workspace-step-help">
              Confirm the role before tailoring a draft.
            </p>
            <button
              type="button"
              className="workspace-description-toggle"
              aria-expanded={descriptionOpen}
              aria-controls="job-description-body"
              onClick={() => setDescriptionOpen((open) => !open)}
            >
              {descriptionOpen ? "Hide job description" : "Read job description"}
            </button>
            {descriptionOpen ? (
              <pre
                id="job-description-body"
                className="job-description"
              >
                {job.description_text}
              </pre>
            ) : null}
            <JobFitCard
              key={job.id}
              job={job}
              onScored={(updated) =>
                setJob((cur) => (cur && cur.id === updated.id ? updated : cur))
              }
              onBusy={(busyJob) =>
                setJob((cur) =>
                  cur && cur.id === busyJob.id
                    ? { ...cur, fit_scoring: true }
                    : cur,
                )
              }
            />
          </WorkspaceStep>
        </li>

        <li>
          <WorkspaceStep index={2} title={STEP_TITLES[1]}>
            {resumes.length === 0 ? (
              <p className="settings-empty">
                No master resumes yet —{" "}
                <Link to="/settings">add one in Settings</Link> to enable
                tailoring.
              </p>
            ) : (
              <label className="field">
                <span>Master resume</span>
                <select
                  value={selectedResumeId}
                  onChange={(e) => setSelectedResumeId(e.target.value)}
                >
                  <option value="">Select a master resume…</option>
                  {resumes.map((r) => {
                    const badge = r.source_format
                      ? r.source_format.toUpperCase()
                      : null;
                    const label = badge ? `${r.name} [${badge}]` : r.name;
                    return (
                      <option key={r.id} value={r.id}>
                        {label}
                      </option>
                    );
                  })}
                </select>
              </label>
            )}
            {evidenceSources === null ? null : evidenceSources.length === 0 ? (
              <p className="workspace-step-help">
                No evidence sources yet — optional, but useful for grounded
                tailoring. Add files under{" "}
                <code>candidate_context/evidence_banks/</code>,{" "}
                <code>candidate_context/project_notes/</code>, or{" "}
                <code>candidate_context/resume_variants/</code>, or{" "}
                <Link to="/settings">add an evidence bank in Settings.</Link>
              </p>
            ) : (
              <fieldset
                className="field evidence-source-fieldset"
                aria-label="Evidence sources"
              >
                <legend>Evidence sources (optional)</legend>
                <ul className="evidence-source-list">
                  {evidenceSources.map((src) => {
                    const checked = selectedEvidenceSourceIds.includes(src.id);
                    const formatBadge = (
                      src.source_format ?? "md"
                    ).toUpperCase();
                    const typeLabel = src.source_type.replace(/_/g, " ");
                    return (
                      <li
                        key={src.id}
                        className="evidence-source-item"
                      >
                        <label className="evidence-source-label">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={(e) => {
                              const next = e.target.checked
                                ? [...selectedEvidenceSourceIds, src.id]
                                : selectedEvidenceSourceIds.filter(
                                    (id) => id !== src.id,
                                  );
                              setSelectedEvidenceSourceIds(next);
                              if (jobId) {
                                try {
                                  setJobEvidenceSelection(jobId, next).catch(
                                    () => {},
                                  );
                                } catch {
                                  // setJobEvidenceSelection not in this environment.
                                }
                              }
                            }}
                          />
                          <span className="evidence-source-name">
                            {src.name}
                          </span>
                          <span className="evidence-source-badges">
                            <span className="evidence-source-badge evidence-source-badge-format">
                              {formatBadge}
                            </span>
                            <span className="evidence-source-badge evidence-source-badge-type">
                              {typeLabel}
                            </span>
                            <span className="evidence-source-badge evidence-source-badge-source">
                              {src.source}
                            </span>
                            {src.is_demo ? (
                              <span className="evidence-source-badge evidence-source-badge-demo">
                                demo
                              </span>
                            ) : null}
                          </span>
                        </label>
                      </li>
                    );
                  })}
                </ul>
              </fieldset>
            )}
          </WorkspaceStep>
        </li>

        <li>
          <WorkspaceStep index={3} title={STEP_TITLES[2]}>
            <p className="workspace-step-help">
              Generate a tailored draft from the resume source above.
            </p>
            {latestRun && progressCopy && progressTone ? (
              <div
                className={`tailoring-progress tailoring-progress-${progressTone}`}
                role="status"
                aria-live="polite"
              >
                <div className="tailoring-progress-header">
                  {progressTone === "running" || progressTone === "loading" ? (
                    <span
                      className="tailoring-spinner"
                      aria-hidden="true"
                    />
                  ) : null}
                  <Link
                    to={`/runs/${latestRun.id}`}
                    className="tailoring-progress-title"
                  >
                    {progressCopy.title}
                  </Link>
                </div>
                {progressCopy.detail ? (
                  <p className="tailoring-progress-detail">
                    {progressCopy.detail}
                  </p>
                ) : null}
                <p className="tailoring-progress-meta">
                  {latestRunNotStarted ? "Created" : "Started"}{" "}
                  {formatTimestamp(latestRun.created_at)}
                  {elapsedLabel ? (
                    <>
                      {" "}
                      · {elapsedLabel === "just now" ||
                        elapsedLabel === "elapsed time unavailable"
                        ? elapsedLabel
                        : `${elapsedLabel} elapsed`}
                    </>
                  ) : null}
                  {latestRunProviderName ? (
                    <>
                      {" "}
                      · Using {latestRunProviderName}
                    </>
                  ) : null}
                </p>
                {latestRunImportFailed ? (
                  <button
                    type="button"
                    onClick={() => void handleImportAgain(latestRun.id)}
                    disabled={isImporting}
                    className="tailoring-progress-retry"
                  >
                    {isImporting ? "Loading draft…" : "Import again"}
                  </button>
                ) : null}
                {latestRunNotStarted ? (
                  <button
                    type="button"
                    onClick={() => void handleStartRun(latestRun.id)}
                    disabled={isGenerating}
                    className="tailoring-progress-retry"
                  >
                    {isGenerating ? "Starting…" : "Start tailoring"}
                  </button>
                ) : null}
                {latestRunInProgress ? (
                  <p className="tailoring-progress-detail">
                    The draft is being generated on the server. You can leave
                    this page; it will show here when it is ready.
                  </p>
                ) : null}
                {latestRunNotStarted ? null : (
                  <RunActivityPanel
                    progressLines={latestRunProgressLines}
                    lines={latestRunLogLines}
                    hasLoadedOnce={activityHasLoadedOnce}
                    truncated={activityTruncated}
                  />
                )}
              </div>
            ) : null}
            {skipWarning ? (
              <p id={SKIP_WARNING_ID} className="fit-skip-warning">
                <strong>Warning:</strong> {skipWarning} You can still generate
                a draft.
              </p>
            ) : null}
            <div className="tailoring-method-actions">
              <button
                type="button"
                aria-describedby={skipWarning ? SKIP_WARNING_ID : undefined}
                onClick={handleGenerate}
                disabled={
                  isGenerating || latestRunInProgress || resumes.length === 0
                }
              >
                {isGenerating || latestRunInProgress
                  ? "Generating…"
                  : hasPriorRuns
                    ? "Generate another draft automatically"
                    : "Generate Automatically"}
              </button>
              {llmProviders && llmProviders.length > 0 ? (
                <label
                  className="tailoring-provider-select"
                  aria-label="LLM provider for this run"
                >
                  <span className="tailoring-provider-select-label">LLM</span>
                  <select
                    aria-label="LLM provider"
                    value={selectedProviderId}
                    onChange={(e) =>
                      setSelectedProviderId(e.target.value)
                    }
                    disabled={isGenerating}
                  >
                    {llmProviders.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.display_name}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}
              <button
                type="button"
                className="tailoring-method-secondary"
                aria-describedby={skipWarning ? SKIP_WARNING_ID : undefined}
                onClick={handlePrepareWordHandoff}
                disabled={
                  isPreparingWordHandoff || resumes.length === 0
                }
              >
                {isPreparingWordHandoff
                  ? "Preparing…"
                  : "Prepare for Claude for Word"}
              </button>
            </div>
            {generateError ? (
              <p role="alert" className="error">
                {generateError}
              </p>
            ) : null}
            {wordHandoffError ? (
              <p role="alert" className="error">
                {wordHandoffError}
              </p>
            ) : null}
            {isPreparingWordHandoff && !wordHandoffStatus ? (
              <p
                className="word-handoff-waiting"
                role="status"
                aria-label="Claude for Word handoff status"
              >
                Preparing Claude for Word handoff…
              </p>
            ) : null}
            {wordHandoff &&
            wordHandoffStatus &&
            wordHandoffStatus.state !== "not_prepared" ? (
              <WordHandoffPanel
                handoff={wordHandoff}
                status={wordHandoffStatus}
                copyState={copyState}
                onCopyPrompt={handleCopyPrompt}
                onImport={handleImportWordResult}
                importing={isImportingWordResult}
                importResult={wordImportResult}
                importError={wordImportError}
                onRegenerate={handleRegenerateWordHandoff}
                regenerating={isPreparingWordHandoff}
              />
            ) : null}
          </WorkspaceStep>
        </li>

        <li>
          <WorkspaceStep index={4} title={STEP_TITLES[3]}>
            {orderedDrafts.length === 0 ? (
              <p className="settings-empty">
                No drafts yet — generate one in step 3.
              </p>
            ) : (
              <ul className="resume-version-list">
                {orderedDrafts.map((v, index) => {
                  const revisesLabel = revisesLabelForDraft.get(v.id);
                  return (
                    <li key={v.id} className="resume-version-list-item">
                      <span className="resume-version-draft-label">
                        <Link to={`/resume-versions/${v.id}`}>
                          {draftLabel(index)}
                        </Link>
                        {revisesLabel ? (
                          <span className="resume-version-revises">
                            {revisesLabel}
                          </span>
                        ) : null}
                      </span>
                      <span className="resume-version-status">
                        {draftStatusLabel(v.approved_at)}
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </WorkspaceStep>
        </li>

        <li>
          <WorkspaceStep index={5} title={STEP_TITLES[4]}>
            {hasSubmittedApplication ? (
              <p className="workspace-step-status">
                Sent
                {submittedApplication?.submitted_at
                  ? ` on ${formatTimestamp(submittedApplication.submitted_at)}`
                  : null}
                .
              </p>
            ) : approvedDrafts.length === 0 ? (
              <p className="application-gating">
                Pick an approved draft on the job page first.
              </p>
            ) : (
              <ul className="resume-version-list">
                {approvedDrafts.map((v) => {
                  const index = orderedDrafts.findIndex((d) => d.id === v.id);
                  return (
                    <li key={v.id} className="resume-version-list-item">
                      <span>
                        {draftLabel(index)}{" "}
                        <span className="resume-version-status">
                          (Approved — ready to send)
                        </span>
                      </span>
                      <button
                        type="button"
                        onClick={() => handleCreateApplication(v.id)}
                        disabled={applyingVersionId !== null}
                      >
                        {applyingVersionId === v.id
                          ? "Starting…"
                          : "Start application"}
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
            {applyError ? (
              <p role="alert" className="error">
                {applyError}
              </p>
            ) : null}
            {applications.length > 0 ? (
              <ul className="application-list workspace-application-list">
                {applications.map((app) => (
                  <li key={app.id} className="application-list-item">
                    <Link to={`/applications/${app.id}`}>
                      Application opened {formatTimestamp(app.created_at)}
                    </Link>
                    {app.status === "submitted" ? (
                      <span className="application-meta">
                        {" "}
                        · Sent {formatTimestamp(app.submitted_at)}
                      </span>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : null}
          </WorkspaceStep>
        </li>
      </ol>
        </div>
        {tailoringSetupAside}
      </div>
    </section>
  );
}
