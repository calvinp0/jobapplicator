import { useCallback, useEffect, useRef, useState } from "react";
import { clearActivity, getActivity } from "../../api";
import type { CSSProperties } from "react";
import type { ActivityResponse, ActivitySummary } from "../../api";
import { usePollWhile } from "../jobs/usePollWhile";
import { ActivityPopover } from "./ActivityPopover";

// Poll cadence for the activity feed while the app is open. While work is
// running (a tailoring run or a job being scored) it is checked every 5s so
// the sidebar shows the work finish; otherwise every 15s keeps a local
// backend quiet.
const IDLE_POLL_INTERVAL_MS = 15_000;
const RUNNING_POLL_INTERVAL_MS = 5_000;

const EMPTY_SUMMARY: ActivitySummary = {
  running_count: 0,
  attention_count: 0,
  pending_capture_count: 0,
};

type Tone = "running" | "attention" | "idle";

// Collapsed-state priority: a running job is the most useful thing to
// surface, then anything needing attention, then the calm "all clear".
function statusTone(summary: ActivitySummary): Tone {
  if (summary.running_count > 0) return "running";
  if (summary.attention_count > 0) return "attention";
  return "idle";
}

function summaryLabel(summary: ActivitySummary): string {
  if (summary.running_count > 0) {
    return `${summary.running_count} running`;
  }
  if (summary.attention_count > 0) {
    return `${summary.attention_count} need attention`;
  }
  return "All clear";
}

export function SidebarActivityCenter() {
  const [activity, setActivity] = useState<ActivityResponse | null>(null);
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  // Activity is best-effort: a failed fetch keeps the last known state
  // (or the empty summary on first load) instead of surfacing an error in
  // the nav rail.
  // A read that is still pending is shared with later callers, so the mount
  // read and the poll never put two requests in flight.
  const pending = useRef<Promise<void> | null>(null);
  const load = useCallback((): Promise<void> => {
    if (pending.current) return pending.current;
    const read = getActivity()
      .then((data) => setActivity(data))
      .catch(() => {
        /* keep previous state — the activity center never blocks the app */
      })
      .finally(() => {
        pending.current = null;
      });
    pending.current = read;
    return read;
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const running = (activity?.summary.running_count ?? 0) > 0;
  usePollWhile({
    active: true,
    key: running ? "running" : "idle",
    intervalMs: running ? RUNNING_POLL_INTERVAL_MS : IDLE_POLL_INTERVAL_MS,
    tick: load,
  });

  // Dismiss on outside click and Escape, matching common popover semantics.
  useEffect(() => {
    if (!open) return;
    function onPointerDown(event: MouseEvent) {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const summary = activity?.summary ?? EMPTY_SUMMARY;
  const tone = statusTone(summary);
  const label = summaryLabel(summary);

  const [clearError, setClearError] = useState(false);
  async function clear() {
    setClearError(false);
    try {
      // A read already on its way would bring the old list back.
      await pending.current;
      setActivity(await clearActivity());
    } catch {
      setClearError(true);
    }
  }

  const [place, setPlace] = useState<CSSProperties>();
  function toggle() {
    const box = containerRef.current?.getBoundingClientRect();
    if (box) {
      setPlace({
        "--activity-left": `${Math.round(box.left)}px`,
        "--activity-bottom": `${Math.round(window.innerHeight - box.top + 8)}px`,
      } as CSSProperties);
    }
    setClearError(false);
    setOpen((prev) => {
      const next = !prev;
      // Refetch on open so the popover reflects the latest state without
      // waiting for the next poll tick.
      if (next) load();
      return next;
    });
  }

  return (
    <div className="sidebar-activity" ref={containerRef}>
      <button
        type="button"
        className="sidebar-activity-trigger"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`Activity: ${label}`}
        title={`Activity: ${label}`}
        onClick={toggle}
      >
        <span
          className={`sidebar-activity-dot sidebar-activity-dot-${tone}`}
          aria-hidden="true"
        />
        <span className="sidebar-activity-text">
          <span className="sidebar-activity-label">Activity</span>
          <span className="sidebar-activity-detail">{label}</span>
        </span>
      </button>
      {open ? (
        <ActivityPopover
          activity={activity}
          onNavigate={() => setOpen(false)}
          onClear={() => void clear()}
          clearError={clearError}
          style={place}
        />
      ) : null}
    </div>
  );
}
