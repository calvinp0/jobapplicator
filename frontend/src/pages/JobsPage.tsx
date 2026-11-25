import { useCallback, useEffect, useId, useRef, useState } from "react";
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
  // The order the rows on screen were loaded with. It trails `sort` while a
  // reload is pending or after one failed.
  const [loadedSort, setLoadedSort] = useState<JobSort>(sort);
  const [error, setError] = useState<string | null>(null);
  const [sortNotice, setSortNotice] = useState("");
  const hasLoaded = useRef(false);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    listJobs(sort === "fit" ? { sort: "fit" } : undefined)
      .then((rows) => {
        if (cancelled) return;
        setJobs(rows);
        setLoadedSort(sort);
        if (hasLoaded.current) {
          setSortNotice(
            sort === "fit" ? "Sorted by best fit." : "Sorted by newest.",
          );
        }
        hasLoaded.current = true;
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
    setSortNotice("");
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

  function scoreRow(job: Job) {
    setSortNotice("");
    void score(job);
  }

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

  const loadAlert = error ? (
    <p role="alert" className="error">
      {error}
    </p>
  ) : null;

  if (jobs === null) {
    return (
      <section className="jobs-page">
        {header}
        {loadAlert ?? <p>Loading jobs…</p>}
      </section>
    );
  }

  const scoring = scoringId !== null;
  const reloading = loadedSort !== sort && !error;

  return (
    <section className="jobs-page">
      {header}
      {loadAlert}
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
            aria-busy={reloading ? "true" : undefined}
          >
            <table className="jobs-table">
              <caption id={captionId}>Confirmed jobs</caption>
              <thead>
                <tr>
                  <th scope="col">Job</th>
                  <th scope="col">Location</th>
                  <th
                    scope="col"
                    aria-sort={loadedSort === "fit" ? "descending" : undefined}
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
                            aria-label={`${busy ? "Scoring fit" : scored ? "Re-score fit" : "Score fit"} for ${label}`}
                            aria-disabled={scoring ? "true" : undefined}
                            aria-describedby={blocked ? hintId : undefined}
                            onClick={() => scoreRow(job)}
                          >
                            {busy
                              ? "Scoring…"
                              : scored
                                ? "Re-score fit"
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
        {scoring ? status : sortNotice || status}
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
