import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import { useSearchParams } from "react-router-dom";
import { listCaptures, listDiscoveryRuns, listDiscoverySources } from "../api";
import type { DiscoveryRun, DiscoverySource, JobCapture } from "../api";
import {
  discoveredInbox,
  FiltersSection,
  InboxSection,
  RecentRuns,
  RunBar,
  RunResults,
  useDiscoveryRun,
  WatchlistSection,
} from "../components/discover";
import { PageHeader, Tabs } from "../components/ui";
import { InboxShortlist } from "../components/discover/InboxShortlist";
import { ReferralsSection } from "../components/discover/ReferralsSection";
import { IntroductionsSection } from "../components/introductions/IntroductionsSection";
import type { TabItem } from "../components/ui";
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

type DiscoverTab = "review" | "boards" | "referrals" | "introductions" | "filters" | "history";
const TAB_KEYS: DiscoverTab[] = ["review", "boards", "referrals", "introductions", "filters", "history"];

export function DiscoverPage() {
  const sourcesList = useLatestList<DiscoverySource>(listDiscoverySources);
  const capturesList = useLatestList<JobCapture>(listCaptures);
  const runsList = useLatestList<DiscoveryRun>(fetchRecentRuns);
  const { rows: sources, load: loadSources } = sourcesList;
  const { rows: captures, load: loadCaptures } = capturesList;
  const { load: loadRuns } = runsList;

  // The tab lives in the address, so a link or a reload opens the same one.
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab") as DiscoverTab | null;
  const tab: DiscoverTab = asked && TAB_KEYS.includes(asked) ? asked : "review";
  const setTab = useCallback(
    (next: DiscoverTab) =>
      setParams(
        (current) => {
          const out = new URLSearchParams(current);
          if (next === "review") out.delete("tab");
          else out.set("tab", next);
          return out;
        },
        { replace: true },
      ),
    [setParams],
  );

  // After a run: last-checked times and errors on the boards, the new
  // postings in the inbox and the run history.
  const refresh = useCallback(() => {
    void loadSources();
    void loadCaptures();
    void loadRuns();
  }, [loadSources, loadCaptures, loadRuns]);
  const runState = useDiscoveryRun(sources, sourcesList.error, refresh);

  const toReview = useMemo(() => (captures ? discoveredInbox(captures).length : null), [captures]);
  const tabs: TabItem<DiscoverTab>[] = [
    { key: "review", label: "To review", count: toReview },
    { key: "boards", label: "Boards", count: sources ? sources.length : null },
    { key: "referrals", label: "Referrals" },
    { key: "introductions", label: "Introductions" },
    { key: "filters", label: "Filters" },
    { key: "history", label: "Run history" },
  ];

  return (
    <div className="discover-page">
      <PageHeader
        title="Discover"
        description="Watch company job boards and review what they post. Nothing is applied to automatically."
      />
      <RunBar state={runState} onShowResults={() => setTab("history")} />
      <Tabs label="Discover" idPrefix="discover" tabs={tabs} active={tab} onChange={setTab}>
        {tab === "review" ? (
          <>
            {toReview ? (
              <InboxShortlist waiting={toReview} setCaptures={capturesList.change} />
            ) : null}
            <InboxSection
              captures={captures}
              loadError={capturesList.error}
              hasSources={sources === null ? null : sources.length > 0}
              onRetry={() => void loadCaptures()}
              setCaptures={capturesList.change}
            />
          </>
        ) : tab === "boards" ? (
          <WatchlistSection
            sources={sources}
            loadError={sourcesList.error}
            onRetry={() => void loadSources()}
            setSources={sourcesList.change}
          />
        ) : tab === "referrals" ? (
          <ReferralsSection />
        ) : tab === "introductions" ? (
          <IntroductionsSection />
        ) : tab === "filters" ? (
          <FiltersSection />
        ) : (
          <div className="discover-history">
            {runState.run ? <RunResults run={runState.run} /> : null}
            <RecentRuns
              runs={runsList.rows}
              error={runsList.error}
              onRetry={() => void loadRuns()}
            />
          </div>
        )}
      </Tabs>
    </div>
  );
}
