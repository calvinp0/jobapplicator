import { useEffect, useRef, useState } from "react";
import { listDiscoveryRuns } from "../../api";
import type { DiscoveryRun } from "../../api";
import { isBoardRun } from "./discoverModel";

const POLL_MS = 1500;
/** The server gives a run up after this long, so an older one is not live. */
const LIVE_MS = 60 * 60 * 1000;

/**
 * - `server`: the boards the server reads, all in one run.
 * - `browser`: the boards the extension reads, one short run each, after the
 *   run `after`.
 */
export type RunStage = { kind: "server" } | { kind: "browser"; after: string };

export interface RunProgress {
  stage: RunStage["kind"];
  done: number;
  total: number;
  /** The board read last. */
  last: string | null;
  /** Postings read so far. */
  postings: number;
}

export function isLive(run: DiscoveryRun, now = Date.now()): boolean {
  return isBoardRun(run) && run.status === "running" && isRecent(run, now);
}

/** Whether a run that says "running" can still be. */
export function isRecent(run: DiscoveryRun, now = Date.now()): boolean {
  return now - Date.parse(run.started_at) < LIVE_MS;
}

/** How far a stage is, from the newest runs; null while that is not known. */
export function progressFrom(runs: DiscoveryRun[], stage: RunStage, total: number): RunProgress | null {
  let results;
  if (stage.kind === "server") {
    const run = runs.find((r) => isLive(r));
    if (!run) return null;
    // Boards only a browser can read are passed over here and read later.
    results = run.source_results.filter((r) => r.error_kind !== "needs_browser");
  } else {
    const start = runs.findIndex((r) => r.id === stage.after);
    // Newest first, so the last board read comes last once turned around.
    results = (start === -1 ? runs : runs.slice(0, start))
      .filter((r) => isBoardRun(r) && r.status !== "running")
      .reverse()
      .flatMap((r) => r.source_results);
  }
  return {
    stage: stage.kind,
    done: Math.min(results.length, total),
    total,
    last: results[results.length - 1]?.company_name ?? null,
    postings: results.reduce((sum, r) => sum + r.fetched, 0),
  };
}

/** Follows a stage while it is set, asking the server every second or two. */
export function useRunProgress(
  stage: RunStage | null,
  total: number,
  onRuns?: (runs: DiscoveryRun[]) => void,
): RunProgress | null {
  const [progress, setProgress] = useState<RunProgress | null>(null);
  const told = useRef(onRuns);
  told.current = onRuns;
  const kind = stage?.kind;
  const after = stage?.kind === "browser" ? stage.after : "";

  useEffect(() => {
    setProgress(null);
    if (!kind) return;
    const now: RunStage = kind === "browser" ? { kind, after } : { kind };
    let stopped = false;
    let asking = false;
    const timer = window.setInterval(() => {
      if (asking) return;
      asking = true;
      listDiscoveryRuns(kind === "browser" ? total + 2 : 2)
        .then((runs) => {
          if (stopped) return;
          const next = progressFrom(runs, now, total);
          if (next) setProgress(next);
          told.current?.(runs);
        })
        .catch(() => {
          // Only the bar misses this one; the next asks again.
        })
        .finally(() => {
          asking = false;
        });
    }, POLL_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [kind, after, total]);

  return progress;
}
