import { useEffect, useId, useRef, useState } from "react";
import { runDiscovery } from "../../api";
import type { DiscoveryRun, DiscoverySource } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { Button, StatusBadge } from "../ui";
import { DiscoverSection } from "./DiscoverSection";
import {
  enabledSources,
  errorKindLabel,
  isErrored,
  plural,
  providerLabel,
  runSummaryText,
} from "./discoverModel";

interface RunSectionProps {
  sources: DiscoverySource[] | null;
  /** Why the boards could not be loaded, when they could not. */
  sourcesError: string | null;
  /** Called after a run so the page can reload boards and the inbox. */
  onCompleted: () => void;
}

export function RunSection({ sources, sourcesError, onCompleted }: RunSectionProps) {
  const ids = useId();
  const hintId = `${ids}-hint`;
  const captionId = `${ids}-caption`;
  const [busy, setBusy] = useState(false);
  const [run, setRun] = useState<DiscoveryRun | null>(null);
  const [error, setError] = useState<string | null>(null);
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
  const canRun = unavailableReason === null && !busy;

  async function handleRun() {
    if (!canRun) return;
    setBusy(true);
    setError(null);
    setRun(null);
    setStatus(`Checking ${plural(enabledCount, "board")}. This can take a minute.`);
    try {
      // The server finishes the whole run before it answers. Leaving the page
      // does not stop it; the postings are in the inbox on the next visit.
      const result = await runDiscovery();
      if (!mounted.current) return;
      if (result.status === "failed") {
        setError(
          "The run stopped early. Some boards may not have been checked. Try again in a moment.",
        );
        setStatus("");
        if (result.source_results.length > 0) setRun(result);
      } else {
        setRun(result);
        setStatus(runSummaryText(result.totals));
      }
      onCompleted();
    } catch (err: unknown) {
      if (!mounted.current) return;
      setError(extractApiDetail(err));
      setStatus("");
    } finally {
      if (mounted.current) setBusy(false);
    }
  }

  return (
    <DiscoverSection
      title="Find new jobs"
      description="Check every board that is switched on and file what passes your filters for review."
    >
      <div className="discover-form-actions" aria-busy={busy ? "true" : undefined}>
        <Button
          aria-disabled={canRun ? undefined : "true"}
          aria-describedby={unavailableReason ? hintId : undefined}
          onClick={() => void handleRun()}
        >
          {busy ? "Finding new jobs…" : "Find new jobs"}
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
          {error}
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
            <caption id={captionId}>Results by board</caption>
            <thead>
              <tr>
                <th scope="col">Board</th>
                <th scope="col">Found</th>
                <th scope="col">Filtered out</th>
                <th scope="col">Already seen</th>
                <th scope="col">New</th>
                <th scope="col">Over limit</th>
                <th scope="col">Result</th>
              </tr>
            </thead>
            <tbody>
              {run.source_results.map((r) => (
                <tr key={r.source_id}>
                  <th scope="row">
                    {r.company_name}
                    <span className="discover-row-meta">
                      {providerLabel(r.provider)} · {r.board_token}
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
    </DiscoverSection>
  );
}
