import { useCallback, useEffect, useId, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, listJobs } from "../api";
import type { Job } from "../api";
import {
  FitBadge,
  NETWORK_ERROR_MESSAGE,
  fitView,
  jobLabel,
  useScoreFit,
} from "../components/jobs";
import {
  Button,
  EmptyState,
  FilterChips,
  PageHeader,
  Toolbar,
  ToolbarGroup,
} from "../components/ui";
import { extractApiDetail } from "../lib/api-errors";

type JobSort = "newest" | "fit";

const SORT_OPTIONS = [
  { id: "newest", label: "Newest" },
  { id: "fit", label: "Best fit" },
] as const;

function loadErrorMessage(err: unknown): string {
  return err instanceof ApiError
    ? extractApiDetail(err)
    : NETWORK_ERROR_MESSAGE;
}

export function JobsPage() {
  const ids = useId();
  const captionId = `${ids}-caption`;
  const hintId = `${ids}-hint`;
  const [params, setParams] = useSearchParams();
  const sort: JobSort = params.get("sort") === "fit" ? "fit" : "newest";
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    listJobs(sort === "fit" ? { sort: "fit" } : undefined)
      .then((rows) => {
        if (!cancelled) setJobs(rows);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(loadErrorMessage(err));
      });
    return () => {
      cancelled = true;
    };
  }, [sort]);

  // A scored row is replaced where it stands, so the row the operator is
  // working on does not jump. The order refreshes on the next load.
  const replaceJob = useCallback((updated: Job) => {
    setJobs((rows) =>
      rows ? rows.map((row) => (row.id === updated.id ? updated : row)) : rows,
    );
  }, []);
  const {
    scoringId,
    error: scoreError,
    status,
    score,
  } = useScoreFit(replaceJob);

  function changeSort(next: JobSort) {
    setParams(
      (prev) => {
        const out = new URLSearchParams(prev);
        if (next === "fit") out.set("sort", "fit");
        else out.delete("sort");
        return out;
      },
      { replace: true },
    );
  }

  const header = (
    <PageHeader
      title="Jobs"
      description="Confirmed jobs ready for tailoring."
    />
  );

  if (error) {
    return (
      <section className="jobs-page">
        {header}
        <p role="alert" className="error">
          {error}
        </p>
      </section>
    );
  }

  if (jobs === null) {
    return (
      <section className="jobs-page">
        {header}
        <p>Loading jobs…</p>
      </section>
    );
  }

  const scoring = scoringId !== null;

  return (
    <section className="jobs-page">
      {header}
      {jobs.length === 0 ? (
        <EmptyState
          title="No confirmed jobs yet."
          description="Confirm a pending capture to promote it into a job."
        />
      ) : (
        <>
          <Toolbar aria-label="Sort jobs">
            <ToolbarGroup>
              <span className="jobs-sort-label">Sort by</span>
              <FilterChips
                value={sort}
                options={SORT_OPTIONS}
                onChange={changeSort}
                ariaLabel="Sort jobs by"
              />
            </ToolbarGroup>
          </Toolbar>

          <div
            className="jobs-table-wrap"
            role="region"
            aria-labelledby={captionId}
            tabIndex={0}
          >
            <table className="jobs-table">
              <caption id={captionId}>Confirmed jobs</caption>
              <thead>
                <tr>
                  <th scope="col">Job</th>
                  <th scope="col">Location</th>
                  <th
                    scope="col"
                    aria-sort={sort === "fit" ? "descending" : undefined}
                  >
                    Fit
                  </th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => {
                  const busy = scoringId === job.id;
                  const blocked = scoring && !busy;
                  const scored = fitView(job).kind !== "unscored";
                  const label = jobLabel(job);
                  return (
                    <tr key={job.id}>
                      <th scope="row">
                        <Link to={`/jobs/${job.id}`}>{job.title}</Link>
                        <span className="jobs-row-meta">{job.company}</span>
                      </th>
                      <td>{job.location ?? "—"}</td>
                      <td>
                        <FitBadge job={job} />
                      </td>
                      <td>
                        <span aria-busy={busy ? "true" : undefined}>
                          <Button
                            size="sm"
                            variant="secondary"
                            aria-label={`${scored ? "Re-score fit" : "Score fit"} for ${label}`}
                            aria-disabled={scoring ? "true" : undefined}
                            aria-describedby={blocked ? hintId : undefined}
                            onClick={() => void score(job)}
                          >
                            {busy
                              ? "Scoring…"
                              : scored
                                ? "Re-score"
                                : "Score fit"}
                          </Button>
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {scoring ? (
            <p id={hintId} className="muted jobs-hint">
              Another job is being scored.
            </p>
          ) : null}
        </>
      )}
      <p role="status" className="jobs-status">
        {status}
      </p>
      {scoreError ? (
        <p role="alert" className="error">
          <strong>Could not score {scoreError.label}.</strong>{" "}
          <span>{scoreError.message}</span>
        </p>
      ) : null}
    </section>
  );
}
