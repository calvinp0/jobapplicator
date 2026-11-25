import { useCallback, useEffect, useRef, useState } from "react";
import { scoreJobFit } from "../../api";
import type { Job } from "../../api";
import {
  fitErrorMessage,
  jobLabel,
  scoredStatusText,
  scoringStatusText,
} from "./fitModel";

export interface ScoreFitError {
  jobId: string;
  label: string;
  message: string;
}

/**
 * Drives the slow "score fit" call. One call runs at a time. A failure keeps
 * whatever score the job already had: `onScored` only runs on success.
 */
export function useScoreFit(onScored: (job: Job) => void) {
  const [scoringId, setScoringId] = useState<string | null>(null);
  const [error, setError] = useState<ScoreFitError | null>(null);
  const [status, setStatus] = useState("");
  const mounted = useRef(true);
  const running = useRef(false);
  const onScoredRef = useRef(onScored);
  onScoredRef.current = onScored;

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
      setError({
        jobId: job.id,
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
