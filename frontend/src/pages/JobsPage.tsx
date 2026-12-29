import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, checkAllJobPostings, listApplicationFills, listJobs } from "../api";
import { AddJobForm } from "../components/jobs/AddJobForm";
import { ListFilterBar } from "../components/jobs/ListFilterBar";
import { FitBatchBar } from "../components/jobs/FitBatchBar";
import type { ApplicationFill, Job } from "../api";
import {
  fillStateLabel,
  jobIsDone,
  jobStandingLabel,
} from "../lib/applicationFill";
import {
  FitBadge,
  NETWORK_ERROR_MESSAGE,
  fitView,
  WORK_POLL_INTERVAL_MS,
  jobLabel,
  usePollWhile,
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
import { checkWorkdayPostings, extensionIsThere } from "../lib/extensionBridge";
import { distanceNote, kmBetween, useHomeTown } from "../lib/distance";
import { sortByScore, useListFilters } from "../lib/listFilters";
import type { ListSort } from "../lib/listFilters";
import { usePhone } from "../lib/phone";
import { summarizePostingCheck, workdayToAsk } from "../lib/postingCheck";

const SORTED: Record<ListSort, string> = {
  newest: "Sorted by newest.",
  fit: "Sorted by best fit.",
  "fit-asc": "Sorted by lowest fit.",
  near: "Sorted by nearest.",
};

/** The server sorts best first; lowest first turns the scored ones around. */
async function loadJobs(sort: ListSort): Promise<Job[]> {
  // Nearest is worked out on the page, where the user's town is known.
  if (sort === "newest" || sort === "near") return listJobs();
  const rows = await listJobs({ sort: "fit" });
  if (sort === "fit") return rows;
  return sortByScore(
    rows,
    (job) => {
      const view = fitView(job);
      return view.kind === "scored" ? view.score : null;
    },
    sort,
  );
}

function loadErrorMessage(err: unknown): string {
  return err instanceof ApiError
    ? extractApiDetail(err)
    : NETWORK_ERROR_MESSAGE;
}

export function JobsPage() {
  const phone = usePhone();
  const ids = useId();
  const captionId = `${ids}-caption`;
  const hintId = `${ids}-hint`;
  const [params, setParams] = useSearchParams();
  const [jobs, setJobs] = useState<Job[] | null>(null);
  // Jobs applied to, and jobs whose posting is gone, are out of the way
  // unless asked for. "Closed" is only known after a check of the sites.
  const [showDone, setShowDone] = useState(false);
  const currentJobs = useMemo(
    () => (jobs ?? []).filter((job) => showDone || !jobIsDone(job)),
    [jobs, showDone],
  );
  const filters = useListFilters(currentJobs);
  const { sort } = filters;
  const home = useHomeTown();
  // The order the rows on screen were loaded with. It trails `sort` while a
  // reload is pending or after one failed.
  const [loadedSort, setLoadedSort] = useState<ListSort>(sort);
  const [error, setError] = useState<string | null>(null);
  const [sortNotice, setSortNotice] = useState("");
  const hasLoaded = useRef(false);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    loadJobs(sort)
      .then((rows) => {
        if (cancelled) return;
        setJobs(rows);
        setLoadedSort(sort);
        if (hasLoaded.current) {
          setSortNotice(SORTED[sort]);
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

  // How far each job's application form has been filled, by job. Extra to
  // the list: when it cannot be read the rows simply show no state.
  const [fills, setFills] = useState<Map<string, ApplicationFill>>(new Map());
  useEffect(() => {
    let cancelled = false;
    listApplicationFills()
      .then((rows) => {
        if (cancelled || !Array.isArray(rows)) return;
        const byJob = new Map<string, ApplicationFill>();
        // Newest first: keep the first seen for each job.
        for (const row of rows) if (row.job_id && !byJob.has(row.job_id)) byJob.set(row.job_id, row);
        setFills(byJob);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  const [checking, setChecking] = useState(false);
  const [checkNotice, setCheckNotice] = useState("");
  const checkPostings = async () => {
    if (checking) return;
    setChecking(true);
    setCheckNotice("Asking each site whether its posting is still up…");
    // Swapped in place: the order on screen stays.
    const show = (rows: Job[]) => {
      const byId = new Map(rows.map((row) => [row.id, row]));
      setJobs((shown) => (shown ? shown.map((row) => byId.get(row.id) ?? row) : shown));
    };
    try {
      let rows = await checkAllJobPostings();
      show(rows);
      let workdayHint: string | undefined;
      const workday = workdayToAsk(rows).length;
      // Workday answers only a browser, so the extension asks it from here.
      if (workday > 0 && (await extensionIsThere())) {
        setCheckNotice(
          `Asking Workday about ${workday} job${workday === 1 ? "" : "s"} through the browser extension, one every couple of seconds…`,
        );
        try {
          const result = await checkWorkdayPostings();
          workdayHint = result.stopped
            ? `The company's site is turning your browser away for now (${result.asked} of ${result.total} answered). Their last known state is kept. Try again tomorrow, or open one of the postings to see.`
            : "The extension could not reach Workday for these: check again later.";
        } catch (err: unknown) {
          workdayHint = `The extension could not ask Workday: ${err instanceof Error ? err.message : String(err)}`;
        }
        rows = await loadJobs(sort);
        show(rows);
      }
      setCheckNotice(summarizePostingCheck(rows, { workdayHint }));
    } catch {
      setCheckNotice("The postings could not be checked.");
    } finally {
      setChecking(false);
    }
  };

  // A scored row is replaced where it stands, so the row the operator is
  // working on does not jump. The order refreshes on the next load.
  const replaceJob = useCallback((updated: Job) => {
    setSortNotice("");
    setJobs((rows) =>
      rows ? rows.map((row) => (row.id === updated.id ? updated : row)) : rows,
    );
  }, []);
  // The server says the job is already being scored (for example from another
  // page): show it as scoring so the poll below follows it.
  const markScoring = useCallback((job: Job) => {
    setJobs((rows) =>
      rows
        ? rows.map((row) =>
            row.id === job.id ? { ...row, fit_scoring: true } : row,
          )
        : rows,
    );
  }, []);
  const {
    scoringId,
    error: scoreError,
    status,
    score,
  } = useScoreFit(replaceJob, markScoring);

  // Scoring runs on the server and outlives any page. While a row is being
  // scored, reload the list and swap each row in place (the order stays, so
  // nothing jumps) until the flag clears and the score shows.
  const anyScoringOnServer = jobs?.some((job) => job.fit_scoring === true);
  usePollWhile({
    active: anyScoringOnServer === true,
    key: sort,
    intervalMs: WORK_POLL_INTERVAL_MS,
    tick: async () => {
      const rows = await loadJobs(sort);
      const byId = new Map(rows.map((row) => [row.id, row]));
      setJobs((current) =>
        current ? current.map((row) => byId.get(row.id) ?? row) : current,
      );
    },
  });

  function scoreRow(job: Job) {
    if (job.fit_scoring === true) return;
    setSortNotice("");
    void score(job);
  }

  // In the address, so that "Add job" on the dashboard opens the form.
  const adding = params.get("add") === "1";
  function setAdding(open: boolean) {
    setParams(
      (prev) => {
        const out = new URLSearchParams(prev);
        if (open) out.set("add", "1");
        else out.delete("add");
        return out;
      },
      { replace: true },
    );
  }

  const header = (
    <>
      <PageHeader
        title="Jobs"
        description="Confirmed jobs ready for tailoring."
        actions={
          adding ? null : (
            <Button size="sm" onClick={() => setAdding(true)}>
              Add a job
            </Button>
          )
        }
      />
      {adding ? <AddJobForm onClose={() => setAdding(false)} /> : null}
    </>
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

  const doneCount = jobs.filter(jobIsDone).length;
  const kept = currentJobs.filter(filters.keep);
  const visibleJobs = sort === "near" ? sortByScore(kept, (job) => kmBetween(home, job.location), sort) : kept;
  const scoring = scoringId !== null;
  const reloading = loadedSort !== sort && !error;

  const checkTools = (
    <ToolbarGroup>
      <Button
        size="sm"
        variant="secondary"
        aria-disabled={checking ? "true" : undefined}
        onClick={checkPostings}
      >
        {checking ? "Checking…" : "Check which postings are still open"}
      </Button>
      <label className="jobs-show-done">
        <input
          type="checkbox"
          checked={showDone}
          onChange={(event) => setShowDone(event.target.checked)}
        />
        {` Show applied and closed (${doneCount})`}
      </label>
    </ToolbarGroup>
  );
  const fitBatch = (
    <FitBatchBar
      onProgress={() => {
        // Swap rows in place, as the single-job poll does, so nothing jumps.
        loadJobs(sort)
          .then((rows) => {
            const byId = new Map(rows.map((row) => [row.id, row]));
            setJobs((current) =>
              current ? current.map((row) => byId.get(row.id) ?? row) : current,
            );
          })
          .catch(() => {
            // The next score to land tries again.
          });
      }}
    />
  );

  return (
    <section className="jobs-page">
      {header}
      {loadAlert}
      {jobs.length === 0 ? (
        <EmptyState
          title="No confirmed jobs yet."
          description="Add one here, or confirm one waiting under To review."
        />
      ) : (
        <>
          <Toolbar aria-label="Sort jobs">
            <ToolbarGroup>
              <span className="jobs-sort-label">Sort by</span>
              <FilterChips
                value={sort}
                options={filters.sorts}
                onChange={filters.setSort}
                ariaLabel="Sort jobs by"
              />
            </ToolbarGroup>
            {phone ? null : checkTools}
          </Toolbar>
          <ListFilterBar
            filters={filters}
            shown={visibleJobs.length}
            total={currentJobs.length}
          />

          {phone ? (
            <details className="jobs-tools">
              <summary>Check postings and score</summary>
              {checkTools}
              {fitBatch}
            </details>
          ) : (
            fitBatch
          )}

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
                    aria-sort={
                      loadedSort === "newest" || loadedSort === "near"
                        ? undefined
                        : loadedSort === "fit"
                          ? "descending"
                          : "ascending"
                    }
                  >
                    Fit
                  </th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {visibleJobs.map((job) => {
                  const busy = scoringId === job.id || job.fit_scoring === true;
                  const blocked = scoring && !busy;
                  const scored = fitView(job).kind !== "unscored";
                  const label = jobLabel(job);
                  return (
                    <tr key={job.id}>
                      <th scope="row">
                        <Link to={`/jobs/${job.id}`}>{job.title}</Link>
                        <span className="jobs-row-meta">{job.company}</span>
                        {jobStandingLabel(job) ? (
                          <span className="jobs-row-meta jobs-row-standing">
                            {jobStandingLabel(job)}
                          </span>
                        ) : null}
                        {fills.get(job.id) && !jobIsDone(job) ? (
                          <span className="jobs-row-meta" data-testid="job-fill-state">
                            {`Application: ${fillStateLabel(fills.get(job.id) as ApplicationFill)}`}
                          </span>
                        ) : null}
                      </th>
                      <td>{`${job.location ?? "—"}${distanceNote(home, job.location)}`}</td>
                      <td>
                        <FitBadge job={job} />
                        {job.fit_scoring_error && !busy ? (
                          <span className="jobs-row-meta error">
                            {`Scoring failed: ${job.fit_scoring_error}`}
                          </span>
                        ) : null}
                      </td>
                      <td className={scored && !busy ? "jobs-cell-rescore" : undefined}>
                        <span aria-busy={busy ? "true" : undefined}>
                          <Button
                            size="sm"
                            variant="secondary"
                            aria-label={`${busy ? "Scoring fit" : scored ? "Re-score fit" : "Score fit"} for ${label}`}
                            aria-disabled={scoring || busy ? "true" : undefined}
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
          {visibleJobs.length === 0 && filters.active ? (
            <p className="muted">No jobs match these filters.</p>
          ) : null}
          {scoring ? (
            <p id={hintId} className="muted jobs-hint">
              Another job is being scored.
            </p>
          ) : null}
        </>
      )}
      {checkNotice ? (
        <p role="status" className="jobs-status">
          {checkNotice}
        </p>
      ) : null}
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
