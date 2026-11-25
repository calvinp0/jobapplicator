import type { ClaudeRun, ResumeVersion } from "../../api";

/**
 * Run states as the UI reads them now that the server starts and imports runs
 * on its own. A run is "in progress" while the server is working on it; the
 * page follows it by polling and never drives it forward.
 */

/** A Word handoff run waits for the operator, not for the server. */
export function isWaitingForOperator(run: ClaudeRun): boolean {
  return run.status === "created" && run.tailoring_method === "word_handoff";
}

function hasVersion(run: ClaudeRun, versions: ResumeVersion[]): boolean {
  return versions.some((v) => v.claude_run_id === run.id);
}

/**
 * The server is generating the draft or loading it: the run is `running`, or
 * `completed` and its import has neither produced a version nor recorded an
 * error yet.
 */
export function runInProgress(
  run: ClaudeRun,
  versions: ResumeVersion[],
): boolean {
  if (run.status === "running") return true;
  return (
    run.status === "completed" &&
    !run.error_message &&
    !hasVersion(run, versions)
  );
}

/** The run finished but the server could not load its draft. */
export function runImportFailed(
  run: ClaudeRun,
  versions: ResumeVersion[],
): boolean {
  return (
    run.status === "completed" &&
    !!run.error_message &&
    !hasVersion(run, versions)
  );
}

/** A run that was created but never started (and is not a Word handoff). */
export function runNotStarted(run: ClaudeRun): boolean {
  return run.status === "created" && !isWaitingForOperator(run);
}

/** How often pages poll work the server is doing. */
export const WORK_POLL_INTERVAL_MS = 3000;
