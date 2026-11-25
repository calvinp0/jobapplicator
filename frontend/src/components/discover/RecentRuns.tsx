import { useId } from "react";
import type { DiscoveryRun } from "../../api";
import { parseTimestamp } from "../../lib/workflow";
import { Button } from "../ui";
import {
  formatWhen,
  plural,
  runSkipped,
  runStatusLabel,
  triggerLabel,
} from "./discoverModel";

export interface RecentRunsState {
  /** The latest runs, newest first; null until they have loaded. */
  runs: DiscoveryRun[] | null;
  /** Why they could not be loaded, when they could not. */
  error: string | null;
  onRetry: () => void;
}

/** The latest runs of every kind, each labelled by what started it. */
export function RecentRuns({ runs, error, onRetry }: RecentRunsState) {
  const headingId = useId();
  return (
    <div className="discover-recent-runs">
      <p id={headingId} className="discover-subheading">
        Recent runs
      </p>
      {error ? (
        <div>
          <p className="muted discover-hint">Could not load recent runs.</p>
          <Button variant="secondary" size="sm" onClick={onRetry}>
            Reload recent runs
          </Button>
        </div>
      ) : runs === null ? (
        <p className="muted discover-hint">Loading recent runs…</p>
      ) : runs.length === 0 ? (
        <p className="muted discover-hint">No runs yet.</p>
      ) : (
        <ul className="discover-run-list" aria-labelledby={headingId}>
          {runs.map((run) => {
            const startedAt = parseTimestamp(run.started_at);
            const skipped = runSkipped(run);
            return (
              <li key={run.id} className="discover-run">
                <strong>{triggerLabel(run.trigger)}</strong>
                {startedAt ? (
                  <>
                    {" · "}
                    <time dateTime={startedAt.toISOString()}>
                      {formatWhen(startedAt)}
                    </time>
                  </>
                ) : null}
                {" · "}
                {runStatusLabel(run.status)}
                {" · "}
                {run.totals.created} new
                {skipped ? ` · ${plural(skipped, "link")} skipped` : null}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
