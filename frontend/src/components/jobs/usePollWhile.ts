import { useEffect, useRef } from "react";

interface PollWhileOptions {
  /** Poll only while this is true; going false stops the loop. */
  active: boolean;
  /** Changing the key restarts the loop (for example a different job id). */
  key?: string | null;
  intervalMs: number;
  /** Also run `tick` once when the loop starts, inside the same chain, so the
   *  first read can never overlap the first scheduled one. */
  immediate?: boolean;
  /** One poll. The next one is scheduled only after this one settles. */
  tick: () => Promise<unknown> | void;
}

/**
 * Call `tick` every `intervalMs` while `active`, never overlapping two calls:
 * the next timeout is set after the previous call has settled, so a slow
 * request cannot pile up behind itself. The loop stops on unmount, on a `key`
 * change and when `active` turns false. A failing tick is ignored and the loop
 * carries on; polling is best effort and the page already has its last data.
 *
 * This is how pages follow work the server is doing (a run being tailored, a
 * job being scored): they read the server's state rather than driving it.
 */
export function usePollWhile({
  active,
  key = null,
  intervalMs,
  immediate = false,
  tick,
}: PollWhileOptions): void {
  const tickRef = useRef(tick);
  tickRef.current = tick;

  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const schedule = () => {
      timer = setTimeout(run, intervalMs);
    };
    const run = async () => {
      try {
        await tickRef.current();
      } catch {
        // Best effort: keep the last data and try again next time.
      }
      if (!cancelled) schedule();
    };

    if (immediate) void run();
    else schedule();
    return () => {
      cancelled = true;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [active, key, intervalMs, immediate]);
}
