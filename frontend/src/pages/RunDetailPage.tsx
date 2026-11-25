import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  getJob,
  getRun,
  getRunLog,
  getRunProgress,
  getRunRecruiterReview,
  importRun,
  listResumeVersions,
  startRun,
} from "../api";
import type {
  ClaudeRun,
  Job,
  ProviderTraceEvent,
  RecruiterReview,
  ResumeVersion,
} from "../api";
import { extractApiDetail } from "../lib/api-errors";
import { ResumeDownloadActions } from "../components/ResumeDownloadActions";
import { ProviderTracePanel } from "../components/ProviderTrace";
import {
  WORK_POLL_INTERVAL_MS,
  runImportFailed,
  runInProgress,
  runNotStarted,
  usePollWhile,
} from "../components/jobs";
import { parseTimestamp, runStatusLabel } from "../lib/workflow";

export const RUN_POLL_INTERVAL_MS = WORK_POLL_INTERVAL_MS;
export const RUN_LOG_POLL_INTERVAL_MS = 2000;
export const RUN_PROGRESS_POLL_INTERVAL_MS = 2000;
export const RUN_LOG_DEFAULT_DISPLAY_LINES = 8;

const ANSI_ESCAPE_RE = /\x1B\[[0-?]*[ -/]*[@-~]/g;

/**
 * The stable marker the preflight backend (task 133) emits into the run trace
 * (the progress feed and run.log) when the experimental local LLM was
 * *attempted* and the run then fell back to the deterministic extractor (or
 * Claude Code). A fallback is an expected, non-fatal outcome (ADR-009: the
 * local LLM is experimental and opt-in), so the UI surfaces it as an
 * informational notice, not an error. Matched as a prefix so the trailing
 * ``: <reason>`` and any ``(local provider degraded/skipped …)`` annotation
 * can vary without breaking detection.
 */
export const LOCAL_LLM_FELL_BACK_MARKER = "Local LLM attempted but fell back";

/**
 * Scan run-trace lines (progress events and/or raw run.log) for the task-133
 * "attempted but fell back" marker. Returns the trailing detail (the reason
 * plus any degraded/skipped annotation, e.g.
 * ``timeout (local provider degraded)``) when the marker is present, an empty
 * string when it is present without a reason, or ``null`` when no marker is
 * found. ``indexOf`` tolerates any ``jobapply:`` prefix the log feed may add.
 */
export function detectLocalLlmFellBack(lines: string[]): string | null {
  for (const raw of lines) {
    const cleaned = raw.replace(ANSI_ESCAPE_RE, "").trim();
    const idx = cleaned.indexOf(LOCAL_LLM_FELL_BACK_MARKER);
    if (idx === -1) continue;
    const rest = cleaned.slice(idx + LOCAL_LLM_FELL_BACK_MARKER.length);
    return rest.replace(/^:\s*/, "").trim();
  }
  return null;
}

/**
 * A run is in a terminal state once we should stop live-polling it. The
 * intermediate `completed` state is non-terminal because the server may
 * still be importing its draft.
 */
export function runIsTerminal(status: string): boolean {
  return status === "imported" || status === "failed";
}

/**
 * Sanitize raw run.log lines into a compact, user-readable list:
 *   - strip ANSI escape codes (in case any leaked through the backend)
 *   - drop blank/whitespace-only lines
 *   - collapse adjacent duplicates (Claude tends to repeat spinner ticks)
 *   - strip the `jobapply: ` prefix so milestones read cleanly
 *   - keep only the last `maxLines` lines
 */
export function sanitizeRunLogLines(
  lines: string[],
  maxLines: number = RUN_LOG_DEFAULT_DISPLAY_LINES,
): string[] {
  const cleaned: string[] = [];
  for (const raw of lines) {
    const stripped = raw.replace(ANSI_ESCAPE_RE, "").trim();
    if (!stripped) continue;
    const display = stripped.startsWith("jobapply: ")
      ? stripped.slice("jobapply: ".length)
      : stripped;
    if (cleaned.length > 0 && cleaned[cleaned.length - 1] === display) continue;
    cleaned.push(display);
  }
  if (cleaned.length <= maxLines) return cleaned;
  return cleaned.slice(cleaned.length - maxLines);
}

export function runStatusBadge(status: string): {
  label: string;
  variant: string;
} {
  switch (status) {
    case "created":
      return { label: runStatusLabel(status), variant: "pending" };
    case "running":
      return { label: runStatusLabel(status), variant: "running" };
    case "completed":
      return { label: runStatusLabel(status), variant: "completed" };
    case "imported":
      return { label: runStatusLabel(status), variant: "completed" };
    case "failed":
      return { label: runStatusLabel(status), variant: "failed" };
    default:
      return {
        label: status.charAt(0).toUpperCase() + status.slice(1),
        variant: "default",
      };
  }
}

interface RunLogPollingArgs {
  runId: string | null;
  active: boolean;
  intervalMs?: number;
}

export interface RunLogPollingState {
  /** Raw lines (post-sanitization order). May be empty until the worker
   *  writes the first milestone or while a non-existent log returns []. */
  lines: string[];
  /** True for one render after the very first response, regardless of
   *  whether it was empty — lets callers distinguish "loading" from "no
   *  activity yet". */
  hasLoadedOnce: boolean;
  truncated: boolean;
}

/**
 * Poll `GET /runs/{id}/log` while `active`. Polling is cheaper than the
 * run-row poll because the endpoint reads only the file tail, so we tick
 * faster (2s vs 5s) — the user wants the activity feed to feel live.
 *
 * Stops polling on `runIsTerminal(status)` so a final failed/imported
 * panel keeps its last lines without spamming the backend.
 */
export function useRunLogPolling({
  runId,
  active,
  intervalMs = RUN_LOG_POLL_INTERVAL_MS,
}: RunLogPollingArgs): RunLogPollingState {
  const [lines, setLines] = useState<string[]>([]);
  const [truncated, setTruncated] = useState(false);
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false);

  // Reset when the run we're following changes.
  useEffect(() => {
    setLines([]);
    setTruncated(false);
    setHasLoadedOnce(false);
  }, [runId]);

  const currentRunId = useRef(runId);
  currentRunId.current = runId;
  const load = useCallback(async () => {
    if (!runId) return;
    try {
      const res = await getRunLog(runId);
      // A reply for a run the page has since moved off is dropped.
      if (currentRunId.current !== runId) return;
      setLines(res.lines);
      setTruncated(res.truncated);
      setHasLoadedOnce(true);
    } catch {
      // Swallow polling errors — the activity panel is best-effort.
    }
  }, [runId]);

  // One read when the run changes, then repeats while `active`, never two at
  // once.
  // Also read once more when `active` flips, so the final lines are shown.
  useEffect(() => {
    void load();
  }, [load, active]);
  usePollWhile({
    active: !!runId && active,
    key: runId,
    intervalMs,
    tick: load,
  });

  return { lines, hasLoadedOnce, truncated };
}

interface RunProgressPollingArgs {
  runId: string | null;
  active: boolean;
  intervalMs?: number;
}

export interface RunProgressPollingState {
  /** User-facing progress lines from ``progress/progress.log``. Empty until
   *  the worker writes its first event (or while a non-existent file
   *  returns []). These are the lines the default UI prefers. */
  lines: string[];
  hasLoadedOnce: boolean;
  truncated: boolean;
}

/**
 * Poll `GET /runs/{id}/progress` while `active`. Mirrors `useRunLogPolling`
 * but targets the user-facing progress feed, which is what the default
 * `Recent activity` panel displays.
 */
export function useRunProgressPolling({
  runId,
  active,
  intervalMs = RUN_PROGRESS_POLL_INTERVAL_MS,
}: RunProgressPollingArgs): RunProgressPollingState {
  const [lines, setLines] = useState<string[]>([]);
  const [truncated, setTruncated] = useState(false);
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false);

  useEffect(() => {
    setLines([]);
    setTruncated(false);
    setHasLoadedOnce(false);
  }, [runId]);

  const currentRunId = useRef(runId);
  currentRunId.current = runId;
  const load = useCallback(async () => {
    if (!runId) return;
    try {
      const res = await getRunProgress(runId);
      if (currentRunId.current !== runId) return;
      setLines(res.lines);
      setTruncated(res.truncated);
      setHasLoadedOnce(true);
    } catch {
      // Best-effort polling: the activity panel falls back to logs if
      // this endpoint errors or is unreachable.
    }
  }, [runId]);

  // Also read once more when `active` flips, so the final lines are shown.
  useEffect(() => {
    void load();
  }, [load, active]);
  usePollWhile({
    active: !!runId && active,
    key: runId,
    intervalMs,
    tick: load,
  });

  return { lines, hasLoadedOnce, truncated };
}

interface RunActivityPanelProps {
  /** Plain user-facing progress lines (from /progress). Preferred. */
  progressLines?: string[];
  /** Raw run.log lines (from /log) — used as fallback when no progress
   *  lines exist yet. Kept as the back-compat single source if
   *  `progressLines` is not supplied. */
  lines: string[];
  hasLoadedOnce: boolean;
  truncated?: boolean;
  maxLines?: number;
}

/**
 * Renders the "Recent activity" list shown on RunDetailPage and as part of
 * the in-progress card on JobDetailPage. Prefers user-facing progress
 * events (one bullet per phase) and only falls back to the technical
 * run.log stream when no progress events have been written yet.
 */
export function RunActivityPanel({
  progressLines,
  lines,
  hasLoadedOnce,
  truncated = false,
  maxLines = RUN_LOG_DEFAULT_DISPLAY_LINES,
}: RunActivityPanelProps) {
  const sanitizedProgress = (progressLines ?? [])
    .map((raw) => raw.replace(ANSI_ESCAPE_RE, "").trim())
    .filter((cleaned) => cleaned.length > 0);
  const cappedProgress =
    sanitizedProgress.length <= maxLines
      ? sanitizedProgress
      : sanitizedProgress.slice(sanitizedProgress.length - maxLines);
  const useProgress = cappedProgress.length > 0;
  const display = useProgress
    ? cappedProgress
    : sanitizeRunLogLines(lines, maxLines);
  if (!hasLoadedOnce) {
    return (
      <div className="run-activity" aria-live="polite">
        <p className="run-activity-empty">Loading recent activity…</p>
      </div>
    );
  }
  if (display.length === 0) {
    return (
      <div className="run-activity" aria-live="polite">
        <p className="run-activity-empty">
          Waiting for the tailoring agent to start…
        </p>
      </div>
    );
  }
  return (
    <div className="run-activity" aria-live="polite">
      <p className="run-activity-label">Recent activity</p>
      <ul className="run-activity-list">
        {display.map((line, idx) => (
          <li key={`${idx}:${line}`} className="run-activity-item">
            {line}
          </li>
        ))}
      </ul>
      {truncated ? (
        <p className="run-activity-truncated">
          Earlier log lines hidden — see Advanced details for the full log.
        </p>
      ) : null}
    </div>
  );
}

export function isMissingOutputsError(message: string | null): boolean {
  if (!message) return false;
  return message.toLowerCase().includes("expected output file missing");
}

function truncateHash(hash: string | null): string {
  if (!hash) return "—";
  return hash.length > 12 ? `${hash.slice(0, 12)}…` : hash;
}

function formatTimestamp(value: string | null): string {
  const parsed = parseTimestamp(value);
  if (!parsed) return "—";
  return parsed.toLocaleString();
}

/**
 * A trace step carries local LLM generation telemetry (tasks 142–145) only when
 * it actually issued a local call: ``thinking_returned`` is recorded on every
 * attempted-local task, while the server-reported counts (``tokens_per_second`` /
 * ``eval_count``) are Ollama-native only and present only when the server
 * reported them. A deterministic-only step carries none of these, so this is
 * also the predicate for "should we surface a telemetry row at all".
 */
export function hasLocalGenerationTelemetry(event: ProviderTraceEvent): boolean {
  const details = event.details;
  if (!details) return false;
  return (
    details.thinking_returned != null ||
    details.tokens_per_second != null ||
    details.eval_count != null
  );
}

export function RunDetailPage() {
  const { runId } = useParams<{ runId: string }>();
  const [run, setRun] = useState<ClaudeRun | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [resumeVersions, setResumeVersions] = useState<ResumeVersion[] | null>(
    null,
  );
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const [isStarting, setIsStarting] = useState(false);
  const [isImporting, setIsImporting] = useState(false);
  const [recruiterReview, setRecruiterReview] =
    useState<RecruiterReview | null>(null);

  useEffect(() => {
    if (!runId) return;
    let cancelled = false;
    Promise.all([getRun(runId), listResumeVersions()])
      .then(async ([r, versions]) => {
        if (cancelled) return;
        setRun(r);
        setResumeVersions(versions);
        const j = await getJob(r.job_id).catch(() => null);
        if (cancelled || !j) return;
        setJob(j);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setLoadError(extractApiDetail(err));
      });
    return () => {
      cancelled = true;
    };
  }, [runId]);

  // Fetch the recruiter review whenever the run reaches a state where
  // output/recruiter_review.md may exist. The endpoint reports
  // available=false when the file has not been written, so we can
  // safely poll it on every status change without surfacing errors.
  useEffect(() => {
    if (!runId || !run) return;
    if (run.status !== "completed" && run.status !== "imported") return;
    let cancelled = false;
    getRunRecruiterReview(runId)
      .then((review) => {
        if (cancelled) return;
        setRecruiterReview(review);
      })
      .catch(() => {
        if (cancelled) return;
        setRecruiterReview(null);
      });
    return () => {
      cancelled = true;
    };
  }, [runId, run]);

  const resumeVersion =
    resumeVersions?.find((v) => v.claude_run_id === runId) ?? null;
  const inProgress = run ? runInProgress(run, resumeVersions ?? []) : false;
  const importFailed = run ? runImportFailed(run, resumeVersions ?? []) : false;
  const notStarted = run ? runNotStarted(run) : false;

  // The server starts the run and imports its draft; this page reads the
  // run's state until that is done.
  usePollWhile({
    active: inProgress,
    key: runId ?? null,
    intervalMs: RUN_POLL_INTERVAL_MS,
    tick: async () => {
      if (!runId) return;
      setRun(await getRun(runId));
    },
  });

  // Once the run is imported, load the draft it produced.
  const importedWithoutDraft =
    !!run &&
    run.status === "imported" &&
    resumeVersions !== null &&
    !resumeVersion;
  useEffect(() => {
    if (!importedWithoutDraft) return;
    let cancelled = false;
    listResumeVersions()
      .then((rows) => {
        if (!cancelled) setResumeVersions(rows);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [importedWithoutDraft, runId]);

  // Keep streaming the log while the run is still working through the
  // tailoring + import handshake. After it terminates we still load it
  // once on mount (the hook's initial tick) so the panel shows the final
  // recent activity.
  const logPollingActive = inProgress;
  const {
    lines: logLines,
    hasLoadedOnce: logHasLoadedOnce,
    truncated: logTruncated,
  } = useRunLogPolling({
    runId: runId ?? null,
    active: logPollingActive,
  });
  const {
    lines: progressLines,
    hasLoadedOnce: progressHasLoadedOnce,
    truncated: progressTruncated,
  } = useRunProgressPolling({
    runId: runId ?? null,
    active: logPollingActive,
  });
  // The panel is "loaded" once either feed has responded — the progress
  // endpoint is the preferred source but the technical log is a valid
  // fallback while the worker hasn't written any user-facing lines yet.
  const activityHasLoadedOnce = progressHasLoadedOnce || logHasLoadedOnce;
  const activityTruncated =
    progressLines.length > 0 ? progressTruncated : logTruncated;

  // Detect the task-133 "local LLM attempted but fell back" marker in the
  // run trace the page already loads (progress feed + raw run.log). When
  // present we surface a prominent, non-error notice in addition to leaving
  // the raw trace rendering untouched.
  const localFallbackDetail = detectLocalLlmFellBack([
    ...progressLines,
    ...logLines,
  ]);

  // Per-task local LLM generation telemetry surfaced from the preflight
  // manifest via the provider trace (tasks 142–145). Empty for a
  // deterministic-only run, so the Advanced-details block renders nothing.
  const localTelemetryEvents = (run?.provider_trace ?? []).filter(
    hasLocalGenerationTelemetry,
  );

  async function handleStartTailoring() {
    if (!runId || !run || !notStarted) return;
    setIsStarting(true);
    setActionError(null);
    try {
      setRun(await startRun(runId));
    } catch (err: unknown) {
      setActionError(extractApiDetail(err));
    } finally {
      setIsStarting(false);
    }
  }

  // Load the draft again after the server finished the run but could not
  // import it. The only import the browser makes, and only on request.
  async function handleImportAgain() {
    if (!runId || !run || run.status !== "completed") return;
    setIsImporting(true);
    setActionError(null);
    setImportError(null);
    try {
      const version = await importRun(runId);
      setResumeVersions((prev) => {
        if (!prev) return [version];
        const without = prev.filter((v) => v.id !== version.id);
        return [...without, version];
      });
      const refreshed = await getRun(runId);
      setRun(refreshed);
    } catch (err: unknown) {
      setImportError(extractApiDetail(err));
    } finally {
      setIsImporting(false);
    }
  }

  if (loadError) {
    return (
      <section className="run-detail">
        <h2>Resume tailoring run</h2>
        <p role="alert" className="error">
          {loadError}
        </p>
      </section>
    );
  }

  if (!run) {
    return (
      <section className="run-detail">
        <h2>Resume tailoring run</h2>
        <p>Loading…</p>
      </section>
    );
  }

  const badge = runStatusBadge(run.status);
  const heading = job
    ? `Resume tailoring run — ${job.title} — ${job.company}`
    : "Resume tailoring run";

  const statusDisplay = importFailed
    ? "Draft could not be loaded"
    : resumeVersion
      ? "Draft ready to review"
      : notStarted
        ? "Not started"
        : runStatusLabel(run.status);

  const showSpinner = inProgress || isImporting;

  return (
    <section className="run-detail">
      <h2>
        {heading}
        <span className={`status-badge status-badge-${badge.variant}`}>
          {badge.label}
        </span>
      </h2>

      <div
        className="tailoring-progress"
        role="status"
        aria-live="polite"
      >
        {showSpinner ? (
          <span className="tailoring-spinner" aria-hidden="true" />
        ) : null}
        <span className="tailoring-progress-label">{statusDisplay}</span>
      </div>

      {localFallbackDetail !== null ? (
        <div
          className="local-fallback-notice"
          role="note"
          data-testid="local-fallback-notice"
        >
          <span className="local-fallback-notice-title">
            Local LLM attempted but fell back
          </span>
          {localFallbackDetail ? (
            <span className="local-fallback-notice-reason">
              {localFallbackDetail}
            </span>
          ) : null}
        </div>
      ) : null}

      {inProgress ? (
        <p className="tailoring-server-notice" role="note">
          The new draft is being generated on the server. You can leave this
          page; it will appear on the job page when it is ready.
        </p>
      ) : null}

      {notStarted ? (
        <div className="tailoring-not-started">
          <p>This run has not been started.</p>
          <button
            type="button"
            onClick={handleStartTailoring}
            disabled={isStarting}
          >
            {isStarting ? "Starting…" : "Start the draft"}
          </button>
        </div>
      ) : null}

      {run.status === "failed" && isMissingOutputsError(run.error_message) ? (
        <p className="tailoring-failure-explanation">
          The tailoring process finished without producing the required
          output files.
        </p>
      ) : null}

      <RunActivityPanel
        progressLines={progressLines}
        lines={logLines}
        hasLoadedOnce={activityHasLoadedOnce}
        truncated={activityTruncated}
      />

      <ProviderTracePanel
        summary={run.provider_summary}
        trace={run.provider_trace}
      />

      <dl className="run-meta">
        <dt>Status</dt>
        <dd>{statusDisplay}</dd>
        <dt>Created</dt>
        <dd>{formatTimestamp(run.created_at)}</dd>
        <dt>Started</dt>
        <dd>{formatTimestamp(run.started_at)}</dd>
        <dt>Completed</dt>
        <dd>{formatTimestamp(run.completed_at)}</dd>
        {run.error_message ? (
          <>
            <dt>Error</dt>
            <dd className="error">{run.error_message}</dd>
          </>
        ) : null}
      </dl>

      {importFailed || importError ? (
        <div className="import-failure">
          <p role="alert" className="error">
            The tailoring run finished, but the draft could not be loaded.
            <br />
            {importError ?? run.error_message}
          </p>
          <button
            type="button"
            onClick={() => void handleImportAgain()}
            disabled={isImporting}
          >
            {isImporting ? "Loading draft…" : "Import again"}
          </button>
        </div>
      ) : null}

      {resumeVersion ? (
        <>
          <p className="resume-version-link">
            Resume version:{" "}
            <Link to={`/resume-versions/${resumeVersion.id}`}>
              {resumeVersion.id}
            </Link>
            {" · "}
            <Link
              className="review-workspace-link"
              to={`/resume-versions/${resumeVersion.id}/review`}
            >
              Open review workspace
            </Link>
          </p>
          <ResumeDownloadActions runId={run.id} showExport showMarkdown />
        </>
      ) : null}

      {recruiterReview && recruiterReview.available ? (
        <details className="recruiter-review">
          <summary>Open recruiter review</summary>
          <pre className="job-description">{recruiterReview.content}</pre>
        </details>
      ) : recruiterReview && !recruiterReview.available ? (
        <p className="recruiter-review-missing">
          Recruiter review not produced for this run yet.
        </p>
      ) : null}

      <details className="advanced-details">
        <summary>Advanced details</summary>
        {progressLines.length > 0 ? (
          <>
            <p className="advanced-section-label">Technical run log</p>
            {logHasLoadedOnce && sanitizeRunLogLines(logLines).length > 0 ? (
              <ul className="run-activity-list run-activity-list-technical">
                {sanitizeRunLogLines(logLines).map((line, idx) => (
                  <li key={`${idx}:${line}`} className="run-activity-item">
                    {line}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="run-activity-empty">
                No technical log entries yet.
              </p>
            )}
            {logTruncated ? (
              <p className="run-activity-truncated">
                Earlier log lines were truncated.
              </p>
            ) : null}
          </>
        ) : null}
        {localTelemetryEvents.length > 0 ? (
          <div
            className="local-llm-telemetry"
            data-testid="local-llm-telemetry"
          >
            <p className="advanced-section-label">Local LLM generation</p>
            <ul className="local-llm-telemetry-list">
              {localTelemetryEvents.map((event) => {
                const details = event.details ?? {};
                return (
                  <li
                    key={event.step}
                    className="local-llm-telemetry-item"
                    data-testid={`local-llm-telemetry-${event.step}`}
                  >
                    <span className="local-llm-telemetry-task">
                      {event.label}
                    </span>
                    <dl className="run-meta">
                      {details.tokens_per_second != null ? (
                        <>
                          <dt>Tokens/sec</dt>
                          <dd>{details.tokens_per_second}</dd>
                        </>
                      ) : null}
                      {details.eval_count != null ? (
                        <>
                          <dt>Output tokens</dt>
                          <dd>{details.eval_count}</dd>
                        </>
                      ) : null}
                    </dl>
                    {details.thinking_returned === true ? (
                      <span
                        className="local-llm-thinking-badge"
                        data-testid={`local-llm-thinking-${event.step}`}
                      >
                        Reasoning returned
                      </span>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}
        <dl className="run-meta">
          <dt>Run id</dt>
          <dd>
            <code>{run.id}</code>
          </dd>
          <dt>Run directory</dt>
          <dd>
            <code>{run.run_dir}</code>
          </dd>
          <dt>Raw status</dt>
          <dd>
            <code>{run.status}</code>
          </dd>
          <dt>Prompt hash</dt>
          <dd>
            <code>{truncateHash(run.prompt_hash)}</code>
          </dd>
          <dt>Input hash</dt>
          <dd>
            <code>{truncateHash(run.input_hash)}</code>
          </dd>
          <dt>Output hash</dt>
          <dd>
            <code>{truncateHash(run.output_hash)}</code>
          </dd>
        </dl>
        <div className="run-actions advanced-run-actions">
          <button
            type="button"
            onClick={handleStartTailoring}
            disabled={!notStarted || isStarting}
          >
            {isStarting ? "Starting…" : "Start tailoring"}
          </button>
          <button
            type="button"
            onClick={() => void handleImportAgain()}
            disabled={run.status !== "completed" || isImporting}
          >
            {isImporting ? "Importing…" : "Retry import"}
          </button>
        </div>
        {actionError ? (
          <p role="alert" className="error">
            {actionError}
          </p>
        ) : null}
      </details>
    </section>
  );
}
