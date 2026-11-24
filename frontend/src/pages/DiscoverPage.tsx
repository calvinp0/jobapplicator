import { useCallback, useEffect, useRef, useState } from "react";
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

  const loadSources = useCallback(() => {
    setSourcesError(null);
    return listDiscoverySources()
      .then((rows) => {
        if (mounted.current) setSources(rows);
      })
      .catch((err: unknown) => {
        if (mounted.current) setSourcesError(extractApiDetail(err));
      });
  }, []);

  const loadCaptures = useCallback(() => {
    setCapturesError(null);
    return listCaptures()
      .then((rows) => {
        if (mounted.current) setCaptures(rows);
      })
      .catch((err: unknown) => {
        if (mounted.current) setCapturesError(extractApiDetail(err));
      });
  }, []);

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
        setSources={setSources}
      />
      <FiltersSection />
      <RunSection sources={sources} onCompleted={refresh} />
      <InboxSection
        captures={captures}
        loadError={capturesError}
        hasSources={sources === null ? null : sources.length > 0}
        onRetry={() => void loadCaptures()}
        setCaptures={setCaptures}
      />
    </div>
  );
}
