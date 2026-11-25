import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { checkJobAlerts, runDiscovery } from "../../api";
import type { DiscoveryRun, DiscoverySource } from "../../api";
import { Button, StatusBadge } from "../ui";
import { DiscoverSection } from "./DiscoverSection";
import { RecentRuns } from "./RecentRuns";
import type { RecentRunsState } from "./RecentRuns";
import {
  discoveryActionError,
  enabledSources,
  errorKindLabel,
  isBoardRun,
  isErrored,
  plural,
  resultSourceMeta,
  runSummaryText,
  alertCheckSummaryText,
} from "./discoverModel";
import type { DiscoveryAction, DiscoveryActionError } from "./discoverModel";

interface RunSectionProps {
  sources: DiscoverySource[] | null;
  /** Why the boards could not be loaded, when they could not. */
  sourcesError: string | null;
  /** The latest runs of every kind, for the history under the actions. */
  recentRuns: RecentRunsState;
  /** Called after a run so the page can reload boards, the inbox and the history. */
  onCompleted: () => void;
}

export function RunSection({
  sources,
  sourcesError,
  recentRuns,
  onCompleted,
}: RunSectionProps) {
  const ids = useId();
  const hintId = `${ids}-hint`;
  const captionId = `${ids}-caption`;
  // Only one action runs at a time: the server allows one run, and both
  // buttons wait for it.
  const [busy, setBusy] = useState<DiscoveryAction | null>(null);
  const [run, setRun] = useState<DiscoveryRun | null>(null);
  const [error, setError] = useState<DiscoveryActionError | null>(null);
  const [status, setStatus] = useState("");
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const enabledCount = sources ? enabledSources(sources).length : 0;
  const unavailableReason =
    sources === null
      ? sourcesError
        ? "Could not load your boards. Use Reload boards above."
        : "Loading boards…"
      : sources.length === 0
        ? "Add a company board first."
        : enabledCount === 0
          ? "All boards are paused. Turn one on to find new jobs."
          : null;
  const canRun = unavailableReason === null && busy === null;
  const canCheckAlerts = busy === null;

  async function start(
    action: DiscoveryAction,
    waiting: string,
    send: () => Promise<DiscoveryRun>,
    summarize: (result: DiscoveryRun) => string,
    failedText: string,
  ) {
    setBusy(action);
    setError(null);
    setRun(null);
    setStatus(waiting);
    try {
      // The server finishes the whole run before it answers. Leaving the page
      // does not stop it; the postings are in the inbox on the next visit.
      const result = await send();
      if (!mounted.current) return;
      if (result.status === "failed") {
        setError({ text: failedText });
        setStatus("");
        if (result.source_results.length > 0) setRun(result);
      } else {
        setRun(result);
        setStatus(summarize(result));
      }
      onCompleted();
    } catch (err: unknown) {
      if (!mounted.current) return;
      setError(discoveryActionError(err, action));
      setStatus("");
    } finally {
      if (mounted.current) setBusy(null);
    }
  }

  function handleRun() {
    if (!canRun) return;
    void start(
      "boards",
      `Checking ${plural(enabledCount, "board")}. This can take a minute.`,
      () => runDiscovery(),
      (result) => runSummaryText(result.totals),
      "The run stopped early. Some boards may not have been checked. Try again in a moment.",
    );
  }

  function handleCheckAlerts() {
    if (!canCheckAlerts) return;
    void start(
      "alerts",
      "Reading job-alert emails in Gmail. This can take a minute.",
      () => checkJobAlerts(),
      alertCheckSummaryText,
      "The check stopped early. Gmail could not be read, so nothing was filed. Try again in a moment.",
    );
  }

  const boardRun = run ? isBoardRun(run) : true;
  const sourceColumn = boardRun ? "Board" : "Source";

  return (
    <DiscoverSection
      title="Find new jobs"
      description="Check every board that is switched on, or read your job-alert emails, and file what passes for review."
    >
      <div className="discover-form-actions" aria-busy={busy ? "true" : undefined}>
        <Button
          aria-disabled={canRun ? undefined : "true"}
          aria-describedby={unavailableReason ? hintId : undefined}
          onClick={handleRun}
        >
          {busy === "boards" ? "Finding new jobs…" : "Find new jobs"}
        </Button>
        <Button
          variant="secondary"
          aria-disabled={canCheckAlerts ? undefined : "true"}
          onClick={handleCheckAlerts}
        >
          {busy === "alerts" ? "Checking job-alert emails…" : "Check job-alert emails"}
        </Button>
      </div>
      {unavailableReason ? (
        <p id={hintId} className="muted discover-hint">
          {unavailableReason}
        </p>
      ) : null}
      <p role="status" className="discover-status">
        {status}
      </p>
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

      {run && run.source_results.length > 0 ? (
        <div
          className="discover-table-wrap"
          role="region"
          aria-labelledby={captionId}
          tabIndex={0}
        >
          <table className="discover-table">
            <caption id={captionId}>
              {boardRun ? "Results by board" : "Results by source"}
            </caption>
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
                    <span className="discover-row-meta">
                      {resultSourceMeta(r)}
                    </span>
                  </th>
                  <td>{r.fetched}</td>
                  <td>{r.filtered_out}</td>
                  <td>{r.duplicate}</td>
                  <td>{r.created}</td>
                  <td>{r.over_limit}</td>
                  <td>
                    {isErrored(r) ? (
                      <>
                        <StatusBadge variant="failed">
                          {errorKindLabel(r.error_kind)}
                        </StatusBadge>
                        {r.error && r.error !== errorKindLabel(r.error_kind) ? (
                          <span className="discover-row-meta">{r.error}</span>
                        ) : null}
                      </>
                    ) : (
                      "Checked"
                    )}
                    {typeof r.skipped === "number" ? (
                      <span className="discover-row-meta">
                        Skipped (no title): {r.skipped}
                      </span>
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
                  {run.totals.errors > 0
                    ? plural(run.totals.errors, "board") + " with errors"
                    : "No errors"}
                </td>
              </tr>
            </tfoot>
          </table>
        </div>
      ) : null}
      <RecentRuns {...recentRuns} />
    </DiscoverSection>
  );
}
