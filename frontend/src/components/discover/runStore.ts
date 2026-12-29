import { useSyncExternalStore } from "react";
import type { DiscoveryRun } from "../../api";
import type { DiscoveryAction, DiscoveryActionError } from "./discoverModel";
import type { RunStage } from "./runFollow";

/**
 * The search this tab is running. It lives outside the page, so a search goes
 * on, and can be seen again, when the user looks at another page meanwhile.
 */
export interface RunState {
  busy: DiscoveryAction | null;
  run: DiscoveryRun | null;
  error: DiscoveryActionError | null;
  status: string;
  stage: RunStage | null;
  /** Boards per stage, counted at the start: a board read since then rests. */
  totals: { server: number; browser: number } | null;
  /** Reading the boards read in the last day too. */
  again: boolean;
  /** Whether this tab started it, rather than follows one the server has. */
  own: boolean;
  /** Counts the finished ones, so the page knows to load its lists again. */
  finished: number;
}

const IDLE: RunState = {
  busy: null, run: null, error: null, status: "", stage: null, totals: null, again: false, own: false, finished: 0,
};

let state = IDLE;
const listeners = new Set<() => void>();

export const runState = () => state;

export function setRunState(change: Partial<RunState>) {
  state = { ...state, ...change };
  listeners.forEach((tell) => tell());
}

export function resetRunState() {
  setRunState({ ...IDLE, finished: state.finished });
}

function subscribe(tell: () => void) {
  listeners.add(tell);
  return () => {
    listeners.delete(tell);
  };
}

export const useRunState = () => useSyncExternalStore(subscribe, runState);
