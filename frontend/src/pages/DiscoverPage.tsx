import { useCallback, useEffect, useRef, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import { listCaptures, listDiscoverySources } from "../api";
import type { DiscoverySource, JobCapture } from "../api";
import {
  FiltersSection,
  InboxSection,
  RunSection,
  WatchlistSection,
} from "../components/discover";
import { PageHeader } from "../components/ui";
import { extractApiDetail } from "../lib/api-errors";

export function DiscoverPage() {
  const [sources, setSources] = useState<DiscoverySource[] | null>(null);
  const [sourcesError, setSourcesError] = useState<string | null>(null);
  const [captures, setCaptures] = useState<JobCapture[] | null>(null);
  const [capturesError, setCapturesError] = useState<string | null>(null);
  const mounted = useRef(true);
  // Each list only takes the answer of its latest request, and a request that
  // is still out when a row is changed locally is replaced by a new one, so a
  // late answer cannot bring back a row the user just removed.
  const sourcesRequest = useRef(0);
  const capturesRequest = useRef(0);
  const sourcesInFlight = useRef(false);
  const capturesInFlight = useRef(false);

  const loadSources = useCallback(() => {
    const mine = ++sourcesRequest.current;
    sourcesInFlight.current = true;
    setSourcesError(null);
    return listDiscoverySources()
      .then((rows) => {
        if (mounted.current && mine === sourcesRequest.current) setSources(rows);
      })
      .catch((err: unknown) => {
        if (mounted.current && mine === sourcesRequest.current) {
          setSourcesError(extractApiDetail(err));
        }
      })
      .finally(() => {
        if (mine === sourcesRequest.current) sourcesInFlight.current = false;
      });
  }, []);

  const loadCaptures = useCallback(() => {
    const mine = ++capturesRequest.current;
    capturesInFlight.current = true;
    setCapturesError(null);
    return listCaptures()
      .then((rows) => {
        if (mounted.current && mine === capturesRequest.current) setCaptures(rows);
      })
      .catch((err: unknown) => {
        if (mounted.current && mine === capturesRequest.current) {
          setCapturesError(extractApiDetail(err));
        }
      })
      .finally(() => {
        if (mine === capturesRequest.current) capturesInFlight.current = false;
      });
  }, []);

  const changeSources: Dispatch<SetStateAction<DiscoverySource[] | null>> =
    useCallback(
      (action) => {
        setSources(action);
        if (sourcesInFlight.current) void loadSources();
      },
      [loadSources],
    );

  const changeCaptures: Dispatch<SetStateAction<JobCapture[] | null>> =
    useCallback(
      (action) => {
        setCaptures(action);
        if (capturesInFlight.current) void loadCaptures();
      },
      [loadCaptures],
    );

  useEffect(() => {
    mounted.current = true;
    void loadSources();
    void loadCaptures();
    return () => {
      mounted.current = false;
    };
  }, [loadSources, loadCaptures]);

  // After a run: last-checked times and errors on the boards, and the new
  // postings in the inbox.
  const refresh = useCallback(() => {
    void loadSources();
    void loadCaptures();
  }, [loadSources, loadCaptures]);

  return (
    <div className="discover-page">
      <PageHeader
        title="Discover"
        description="Watch company job boards and review what they post. Nothing is applied to automatically."
      />
      <WatchlistSection
        sources={sources}
        loadError={sourcesError}
        onRetry={() => void loadSources()}
        setSources={changeSources}
      />
      <FiltersSection />
      <RunSection
        sources={sources}
        sourcesError={sourcesError}
        onCompleted={refresh}
      />
      <InboxSection
        captures={captures}
        loadError={capturesError}
        hasSources={sources === null ? null : sources.length > 0}
        onRetry={() => void loadCaptures()}
        setCaptures={changeCaptures}
      />
    </div>
  );
}
