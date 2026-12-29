import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, checkJobAlerts, runDiscovery } from "../../api";
import type { DiscoveryRun, DiscoverySource } from "../../api";
import { extensionIsThere, scanWorkdayBoards } from "../../lib/extensionBridge";
import type { WorkdayScanResult } from "../../lib/extensionBridge";
import { ExtensionVersion } from "../ExtensionVersion";
import { Button, StatusBadge } from "../ui";
import {
  GMAIL_NOT_SET_UP,
  alertCheckSummaryText,
  boardRunSummary,
  browserBoards,
  discoveryActionError,
  enabledSources,
  errorKindLabel,
  isBoardRun,
  isErrored,
  plural,
  resultSourceMeta,
  runScope,
  readByBrowser,
  scopeText,
} from "./discoverModel";
import type { DiscoveryAction, DiscoveryActionError, RunScope } from "./discoverModel";
import { isLive, isRecent, useRunProgress } from "./runFollow";
import type { RunProgress } from "./runFollow";
import { resetRunState, runState, setRunState, useRunState } from "./runStore";

/** What the server found in the LinkedIn alert emails; nothing when Gmail was never set up. */
function alertSentence(alerts: DiscoveryRun["alerts"]): string {
  if (alerts?.run) {
    if (alerts.run.status === "failed") return "Your LinkedIn alert emails could not be read.";
    return `Your LinkedIn alert emails added ${plural(alerts.run.totals.created, "new job")}.`;
  }
  if (!alerts?.error) return "";
  const { status, detail } = alerts.error;
  const { text, settingsLink } = discoveryActionError(new ApiError("", status, { detail }), "alerts");
  if (text === GMAIL_NOT_SET_UP) return "";
  return `Your LinkedIn alert emails were not read: ${text}${settingsLink ? " Connect it in Settings." : ""}`;
}

function workdaySentence(result: WorkdayScanResult): string {
  const parts = [
    `The browser extension read ${plural(result.total, "board")} and found ${plural(result.created, "new job")}.`,
  ];
  if (result.stopped.length) {
    parts.push(`Turned away by ${result.stopped.join(", ")}: try again later.`);
  }
  if (result.unfinished?.length) {
    parts.push(
      `Too many results to read them all at ${result.unfinished.join(", ")}: every search term was tried, but look on their sites for more.`,
    );
  }
  if (result.errors.length) parts.push(`Failed: ${result.errors.join("; ")}.`);
  return parts.join(" ");
}

export interface DiscoveryRunState {
  busy: DiscoveryAction | null;
  run: DiscoveryRun | null;
  error: DiscoveryActionError | null;
  status: string;
  /** How far the boards are, while they are being read. */
  progress: RunProgress | null;
  enabledCount: number;
  workdayCount: number;
  /** Switched-on sources by how a run reads them. */
  scope: RunScope;
  unavailableReason: string | null;
  canRun: boolean;
  canCheckAlerts: boolean;
  /** Boards the next run skips, because they were read in the last day. */
  fresh: number;
  /** `again` reads the boards read in the last day too. */
  startBoards: (again?: boolean) => void;
  startAlerts: () => void;
}

/** Runs one action to its end, whether or not the page is still there. */
async function start(
  action: DiscoveryAction,
  waiting: string,
  send: () => Promise<DiscoveryRun>,
  summarize: (result: DiscoveryRun) => Promise<string>,
  failedText: string,
) {
  setRunState({
    busy: action,
    own: true,
    error: null,
    run: null,
    status: waiting,
    stage: action === "boards" ? { kind: "server" } : null,
  });
  try {
    // The server finishes the whole run before it answers.
    const result = await send();
    if (result.status === "failed") {
      setRunState({
        error: { text: failedText },
        status: "",
        run: result.source_results.length > 0 ? result : null,
      });
    } else {
      setRunState({ run: result });
      setRunState({ status: await summarize(result) });
    }
    setRunState({ finished: runState().finished + 1 });
  } catch (err: unknown) {
    setRunState({ error: discoveryActionError(err, action), status: "" });
  } finally {
    setRunState({ busy: null, own: false, again: false, stage: null, totals: null });
  }
}

/** The page's view of the search, which goes on while another page is open. */
export function useDiscoveryRun(
  sources: DiscoverySource[] | null,
  sourcesError: string | null,
  onCompleted: () => void,
  /** The run history, to pick up a run that was going before a reload. */
  history: DiscoveryRun[] | null = null,
): DiscoveryRunState {
  // Only one action runs at a time: the server allows one run, and both
  // buttons wait for it.
  const { busy, run, error, status, stage, totals, again, finished } = useRunState();

  // A result is for whoever sees it: it stays until the page is left. One
  // that is only followed is found again in the history.
  useEffect(
    () => () => {
      if (!runState().own) resetRunState();
    },
    [],
  );
  const told = useRef(finished);
  useEffect(() => {
    if (told.current === finished) return;
    told.current = finished;
    onCompleted();
  }, [finished, onCompleted]);

  // A board read in full in the last day rests, and a search for longer, to
  // save its requests.
  const active = enabledSources(sources ?? []);
  const due = active.filter((s) => !s.resting || (again && s.provider !== "jsearch"));
  const fresh = active.filter((s) => s.resting && s.provider !== "jsearch").length;
  const enabledCount = due.length;
  const workdayCount = due.filter(readByBrowser).length;
  const scope = runScope(due);
  const unavailableReason =
    sources === null
      ? sourcesError
        ? "Could not load your boards. Use Reload boards on the Boards tab."
        : "Loading boards…"
      : sources.length === 0
        ? "Add a company board first, on the Boards tab."
        : active.length === 0
          ? "All boards are paused. Turn one on to find new jobs."
          : null;

  // A run goes on when the page is reloaded: follow it to its end.
  const [followed, setFollowed] = useState<string | null>(null);
  // The history still says "running" for a moment after a followed run ends.
  const ended = useRef<string | null>(null);
  const live =
    busy === null ? history?.find((r) => isLive(r) && r.id !== ended.current)?.id : undefined;
  useEffect(() => {
    if (!live) return;
    setFollowed(live);
    setRunState({ busy: "boards", stage: { kind: "server" }, status: "A search was already running." });
  }, [live]);
  const progress = useRunProgress(
    stage,
    stage?.kind === "browser" ? (totals?.browser ?? workdayCount) : (totals?.server ?? enabledCount - workdayCount),
    (runs) => {
      const latest = runs[0];
      if (!followed || !latest) return;
      // The alert emails come after the boards, as a run of their own.
      if (latest.status === "running" && isRecent(latest)) {
        if (latest.id !== followed) setRunState({ status: "Reading your LinkedIn alert emails…" });
        return;
      }
      ended.current = followed;
      setFollowed(null);
      const over = runs.find((r) => r.id === followed && r.status === "completed") ?? null;
      setRunState({
        busy: null,
        stage: null,
        run: over,
        status: over ? boardRunSummary(over, null) : "The search has ended.",
      });
      onCompleted();
    },
  );
  const canRun = unavailableReason === null && busy === null;
  const canCheckAlerts = busy === null;

  const startBoards = (readAgain = false) => {
    if (!canRun) return;
    const reads = readAgain ? active.filter((s) => !s.resting || s.provider !== "jsearch") : due;
    const workday = reads.filter(readByBrowser).length;
    setRunState({ again: readAgain, totals: { server: reads.length - workday, browser: workday } });
    void start(
      "boards",
      reads.length > workday
        ? `Checking ${scopeText({ ...runScope(reads), workday: 0 })}. This can take a few minutes.`
        : "Checking…",
      () => runDiscovery(readAgain),
      async (result) => {
        const alerts = alertSentence(result.alerts);
        const summary = (extension: string) =>
          boardRunSummary(result, [alerts, extension].filter(Boolean).join(" ") || null);
        if (workday === 0) return summary("");
        // Workday turns programs away: the extension reads those boards from
        // this browser, slowly on purpose.
        if (!(await extensionIsThere())) {
          return summary(
            `${plural(workday, "board was", "boards were")} not read: Workday and Microsoft answer only your browser. Install or reload the browser extension, and this button reads them too.`,
          );
        }
        setRunState({
          status: `${summary("")} Now reading ${plural(workday, "board")} through the browser extension. This takes a few minutes; keep this tab open.`,
          stage: { kind: "browser", after: result.alerts?.run?.id ?? result.id },
        });
        try {
          return summary(workdaySentence(await scanWorkdayBoards()));
        } catch (err: unknown) {
          const why = err instanceof Error ? err.message : String(err);
          return summary(`The extension could not read its boards: ${why}`);
        }
      },
      "The run stopped early. Some boards may not have been checked. Try again in a moment.",
    );
  };

  const startAlerts = () => {
    if (!canCheckAlerts) return;
    void start(
      "alerts",
      "Reading job-alert emails in Gmail. This can take a minute.",
      () => checkJobAlerts(),
      async (result) => alertCheckSummaryText(result),
      "The check stopped early. Gmail could not be read, so nothing was filed. Try again in a moment.",
    );
  };

  return {
    busy,
    run,
    error,
    status,
    progress,
    enabledCount,
    workdayCount,
    scope,
    unavailableReason,
    canRun,
    canCheckAlerts,
    fresh: again ? 0 : fresh,
    startBoards,
    startAlerts,
  };
}

/** Not a live region: it changes every second or two. */
function RunProgressBar({ progress }: { progress: RunProgress }) {
  const { stage, done, total, last, postings } = progress;
  const label = stage === "browser" ? "Boards read through your browser" : "Boards read";
  return (
    <div className="discover-progress">
      <progress aria-label={label} value={done} max={Math.max(total, 1)} />
      <p>
        <strong>{`${done} of ${total}`}</strong>
        {` ${label.toLowerCase()} · ${postings.toLocaleString()} postings checked`}
        {stage === "server" && done >= total ? " · saving the new ones…" : last ? ` · last: ${last}` : ""}
      </p>
    </div>
  );
}

/**
 * The page's main actions, at the top: find new jobs on the boards, or in
 * job-alert emails, and what the last of them found.
 */
export function RunBar({
  state,
  onShowResults,
}: {
  state: DiscoveryRunState;
  /** Opens the tab with the per-board results of the run. */
  onShowResults: () => void;
}) {
  const ids = useId();
  const headingId = `${ids}-h`;
  const hintId = `${ids}-hint`;
  const { busy, run, error, status, enabledCount, scope, unavailableReason } = state;
  const onlyBoards = scope.workday === 0 && scope.searches === 0;

  return (
    <section className="discover-run-bar" aria-labelledby={headingId}>
      <div className="discover-run-bar-main">
        <div className="discover-run-bar-text">
          <h3 id={headingId}>Find new jobs</h3>
          <p className="discover-run-bar-scope">
            {enabledCount === 0 && state.fresh
              ? "Every board is up to date. Find new jobs still reads your LinkedIn alert emails."
              : enabledCount === 0
              ? "Reads the company boards you watch, or your job-alert emails, and files what passes your filters for review."
              : onlyBoards
                ? `Reads all ${plural(enabledCount, "board")} you have switched on and files what passes your filters for review.`
                : `Reads everything you have switched on: ${scopeText(scope)}.`}{" "}
            A run files a limited number of new jobs, taking turns across boards; the rest wait for the
            next run.
          </p>
        </div>
        <div className="discover-form-actions" aria-busy={busy ? "true" : undefined}>
          <Button
            aria-disabled={state.canRun ? undefined : "true"}
            aria-describedby={unavailableReason ? hintId : undefined}
            onClick={() => state.startBoards()}
          >
            {busy === "boards" ? "Finding new jobs…" : "Find new jobs"}
          </Button>
          <Button
            variant="secondary"
            aria-disabled={state.canCheckAlerts ? undefined : "true"}
            onClick={state.startAlerts}
          >
            {busy === "alerts" ? "Checking job-alert emails…" : "Check job-alert emails"}
          </Button>
        </div>
      </div>
      {unavailableReason ? (
        <p id={hintId} className="muted discover-hint">
          {unavailableReason}
        </p>
      ) : null}
      {state.fresh && !busy ? (
        <p className="muted discover-hint">
          {plural(state.fresh, "board")} read in the last day {state.fresh === 1 ? "is" : "are"} skipped.{" "}
          <button type="button" className="link-button" onClick={() => state.startBoards(true)}>
            Read {state.fresh === 1 ? "it" : "them"} again now
          </button>
        </p>
      ) : null}
      <ExtensionVersion />
      <p role="status" className="discover-status">
        {status}
      </p>
      {busy === "boards" && state.progress ? <RunProgressBar progress={state.progress} /> : null}
      {error ? (
        <p role="alert" className="error">
          {error.text}
          {error.settingsLink ? (
            <>
              {" "}
              <Link to={error.settingsLink.to}>{error.settingsLink.label}</Link>
            </>
          ) : null}
        </p>
      ) : null}
      {run && run.source_results.length > 0 && !busy ? (
        <button type="button" className="link-button discover-run-details" onClick={onShowResults}>
          {isBoardRun(run) ? "See results by board" : "See results by source"}
        </button>
      ) : null}
    </section>
  );
}

/** The per-board (or per-source) results of the run started on this visit. */
export function RunResults({ run }: { run: DiscoveryRun }) {
  const captionId = useId();
  const boardRun = isBoardRun(run);
  const sourceColumn = boardRun ? "Board" : "Source";
  if (run.source_results.length === 0) return null;
  return (
    <div className="discover-table-wrap" role="region" aria-labelledby={captionId} tabIndex={0}>
      <table className="discover-table">
        <caption id={captionId}>{boardRun ? "Results by board" : "Results by source"}</caption>
        <thead>
          <tr>
            <th scope="col">{sourceColumn}</th>
            <th scope="col">Found</th>
            <th scope="col">Filtered out</th>
            <th scope="col">Already seen</th>
            <th scope="col">New</th>
            <th scope="col">Over limit</th>
            <th scope="col">Result</th>
          </tr>
        </thead>
        <tbody>
          {run.source_results.map((r, i) => (
            <tr key={r.source_id ?? `${r.provider}-${i}`}>
              <th scope="row">
                {r.company_name}
                <span className="discover-row-meta">{resultSourceMeta(r)}</span>
              </th>
              <td>{r.fetched}</td>
              <td>{r.filtered_out}</td>
              <td>{r.duplicate}</td>
              <td>{r.created}</td>
              <td>{r.over_limit}</td>
              <td>
                {r.error_kind === "needs_browser" ? (
                  errorKindLabel(r.error_kind)
                ) : isErrored(r) ? (
                  <>
                    <StatusBadge variant="failed">{errorKindLabel(r.error_kind)}</StatusBadge>
                    {r.error && r.error !== errorKindLabel(r.error_kind) ? (
                      <span className="discover-row-meta">{r.error}</span>
                    ) : null}
                  </>
                ) : (
                  "Checked"
                )}
                {typeof r.skipped === "number" ? (
                  <span className="discover-row-meta">Skipped (no title): {r.skipped}</span>
                ) : null}
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">Total</th>
            <td>{run.totals.fetched}</td>
            <td>{run.totals.filtered_out}</td>
            <td>{run.totals.duplicate}</td>
            <td>{run.totals.created}</td>
            <td>{run.totals.over_limit}</td>
            <td>
              {run.totals.errors - browserBoards(run) > 0
                ? plural(run.totals.errors - browserBoards(run), "board") + " with errors"
                : "No errors"}
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}
