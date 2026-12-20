import { useEffect, useRef, useState } from "react";
import { getFitBatch, scoreJobsInBatch, stopFitBatch } from "../../api/companyRoles";
import type { FitBatchStatus, JobBatchScope } from "../../api/companyRoles";
import { extractApiDetail } from "../../lib/api-errors";
import { Button } from "../ui";

const POLL_MS = 3000;

function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

interface FitBatchBarProps {
  /** Called as scores land, so the table can reload. */
  onProgress: () => void;
}

/**
 * Scores every open job without a score, or every score older than your
 * profile, skills, evidence bank or resume files, one job at a time in the background.
 */
export function FitBatchBar({ onProgress }: FitBatchBarProps) {
  const [batch, setBatch] = useState<FitBatchStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const settled = useRef<number | null>(null);
  const progress = useRef(onProgress);
  progress.current = onProgress;

  useEffect(() => {
    let cancelled = false;
    getFitBatch()
      .then((b) => {
        if (!cancelled) setBatch(b);
      })
      .catch(() => {
        // The bar stays hidden; scoring one job at a time still works.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!batch?.running) return;
    const timer = window.setInterval(() => {
      getFitBatch()
        .then((next) => {
          if (!next?.jobs) return;
          setBatch(next);
          const now = next.done + next.failed.length;
          if (settled.current !== now) {
            settled.current = now;
            progress.current();
          }
        })
        .catch(() => {
          // The next tick tries again.
        });
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [batch?.running]);

  async function start(scope: JobBatchScope) {
    if (asking || batch?.running) return;
    setAsking(true);
    setError(null);
    try {
      const next = await scoreJobsInBatch(scope);
      settled.current = next.done + next.failed.length;
      setBatch(next);
      progress.current();
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setAsking(false);
    }
  }

  async function stop() {
    try {
      setBatch(await stopFitBatch());
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    }
  }

  // Hidden until the server answers with its counts; scoring one job at a
  // time still works without it.
  if (batch === null || !batch.jobs) return null;
  const { unscored, stale } = batch.jobs;
  const running = batch.running;
  if (!running && !unscored && !stale && !batch.failed.length && !error) return null;

  return (
    <div className="fit-batch-bar" data-testid="fit-batch-bar">
      <p role="status" className="fit-batch-status">
        {running
          ? `Scoring ${Math.min(batch.done + batch.failed.length + 1, batch.total)} of ${batch.total}${
              batch.current ? `: ${batch.current.title}` : ""
            }… One at a time; you can leave this page.`
          : [
              unscored ? `${plural(unscored, "open job")} ${unscored === 1 ? "has" : "have"} no fit score.` : "",
              stale
                ? `${plural(stale, "score")} ${stale === 1 ? "is" : "are"} older than your last change to your profile, skills, evidence bank or resume.`
                : "",
            ]
              .filter(Boolean)
              .join(" ")}
      </p>
      <div className="fit-batch-actions">
        {running ? (
          <Button size="sm" variant="secondary" onClick={() => void stop()}>
            Stop after this one
          </Button>
        ) : (
          <>
            {unscored ? (
              <Button size="sm" onClick={() => void start("unscored")} aria-disabled={asking ? "true" : undefined}>
                {`Score ${plural(unscored, "job")}`}
              </Button>
            ) : null}
            {stale ? (
              <Button
                size="sm"
                variant="secondary"
                onClick={() => void start("stale")}
                aria-disabled={asking ? "true" : undefined}
              >
                {`Re-score ${stale}`}
              </Button>
            ) : null}
          </>
        )}
      </div>
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}
      {!running && batch.failed.length ? (
        <details className="fit-batch-failed">
          <summary>{plural(batch.failed.length, "posting")} could not be scored</summary>
          <ul>
            {batch.failed.map((f) => (
              <li key={`${f.kind}-${f.id}`}>
                {f.title}: {f.error}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}
