import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, scoreJobFit } from "../../api";
import type { Job } from "../../api";
import {
  fitErrorMessage,
  jobLabel,
  scoredStatusText,
  scoringStatusText,
} from "./fitModel";

interface ScoreFitError {
  label: string;
  message: string;
}

/**
 * Drives the slow "score fit" call. One call runs at a time. A failure keeps
 * whatever score the job already had: `onScored` only runs on success.
 *
 * The server finishes a scoring call even when this page is gone, and marks
 * the job as being scored (`fit_scoring`); pages follow that flag, so this
 * hook does not need to outlive its page. When the server says the job is
 * already being scored (409), `onBusy` lets the page show that state.
 */
export function useScoreFit(
  onScored: (job: Job) => void,
  onBusy?: (job: Job) => void,
) {
  const [scoringId, setScoringId] = useState<string | null>(null);
  const [error, setError] = useState<ScoreFitError | null>(null);
  const [status, setStatus] = useState("");
  const mounted = useRef(true);
  const running = useRef(false);
  const onScoredRef = useRef(onScored);
  onScoredRef.current = onScored;
  const onBusyRef = useRef(onBusy);
  onBusyRef.current = onBusy;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const score = useCallback(async (job: Job) => {
    if (running.current) return;
    running.current = true;
    setScoringId(job.id);
    setError(null);
    setStatus(scoringStatusText(job));
    try {
      const updated = await scoreJobFit(job.id);
      if (!mounted.current) return;
      onScoredRef.current(updated);
      setStatus(scoredStatusText(updated));
    } catch (err: unknown) {
      if (!mounted.current) return;
      if (err instanceof ApiError && err.status === 409) {
        onBusyRef.current?.(job);
        setStatus(`${jobLabel(job)} is already being scored.`);
        return;
      }
      setError({
        label: jobLabel(job),
        message: fitErrorMessage(err),
      });
      setStatus("");
    } finally {
      running.current = false;
      if (mounted.current) setScoringId(null);
    }
  }, []);

  return { scoringId, error, status, score };
}
