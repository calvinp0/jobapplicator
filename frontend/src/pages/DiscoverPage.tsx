import { useCallback, useEffect, useRef, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import { listCaptures, listDiscoveryRuns, listDiscoverySources } from "../api";
import type { DiscoveryRun, DiscoverySource, JobCapture } from "../api";
import {
  FiltersSection,
  InboxSection,
  RunSection,
  WatchlistSection,
} from "../components/discover";
import { PageHeader } from "../components/ui";
import { extractApiDetail } from "../lib/api-errors";

// Holds one list fetched from the API. Each list only takes the answer of its
// latest request, and a request that is still out when a row is changed
// locally is replaced by a new one, so a late answer cannot bring back a row
// the user just removed.
function useLatestList<T>(fetchRows: () => Promise<T[]>) {
  const [rows, setRows] = useState<T[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);
  const request = useRef(0);
  const inFlight = useRef(false);

  const load = useCallback(() => {
    const mine = ++request.current;
    inFlight.current = true;
    setError(null);
    return fetchRows()
      .then((next) => {
        if (mounted.current && mine === request.current) setRows(next);
      })
      .catch((err: unknown) => {
        if (mounted.current && mine === request.current) {
          setError(extractApiDetail(err));
        }
      })
      .finally(() => {
        if (mine === request.current) inFlight.current = false;
      });
  }, [fetchRows]);

  const change: Dispatch<SetStateAction<T[] | null>> = useCallback(
    (action) => {
      setRows(action);
      if (inFlight.current) void load();
    },
    [load],
  );

  useEffect(() => {
    mounted.current = true;
    void load();
    return () => {
      mounted.current = false;
    };
  }, [load]);

  return { rows, error, load, change };
}

const fetchRecentRuns = () => listDiscoveryRuns();

export function DiscoverPage() {
  const sourcesList = useLatestList<DiscoverySource>(listDiscoverySources);
  const capturesList = useLatestList<JobCapture>(listCaptures);
  const runsList = useLatestList<DiscoveryRun>(fetchRecentRuns);
  const { rows: sources, load: loadSources } = sourcesList;
  const { load: loadCaptures } = capturesList;
  const { load: loadRuns } = runsList;

  // After a run: last-checked times and errors on the boards, the new
  // postings in the inbox and the run history.
  const refresh = useCallback(() => {
    void loadSources();
    void loadCaptures();
    void loadRuns();
  }, [loadSources, loadCaptures, loadRuns]);

  return (
    <div className="discover-page">
      <PageHeader
        title="Discover"
        description="Watch company job boards and review what they post. Nothing is applied to automatically."
      />
      <WatchlistSection
        sources={sources}
        loadError={sourcesList.error}
        onRetry={() => void loadSources()}
        setSources={sourcesList.change}
      />
      <FiltersSection />
      <RunSection
        sources={sources}
        sourcesError={sourcesList.error}
        recentRuns={{
          runs: runsList.rows,
          error: runsList.error,
          onRetry: () => void loadRuns(),
        }}
        onCompleted={refresh}
      />
      <InboxSection
        captures={capturesList.rows}
        loadError={capturesList.error}
        hasSources={sources === null ? null : sources.length > 0}
        onRetry={() => void loadCaptures()}
        setCaptures={capturesList.change}
      />
    </div>
  );
}
