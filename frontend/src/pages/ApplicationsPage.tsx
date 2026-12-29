import { extractApiDetail } from "../lib/api-errors";
import { PastApplicationsFinder } from "../components/PastApplicationsFinder";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  isStageBucketId,
  stageBucket,
  stageBucketLabel,
} from "../lib/applicationStages";
import {
  ApiError,
  getGmailStatus,
  listApplications,
  listJobs,
  markApplicationInterview,
  markApplicationRejected,
  submitApplication,
  syncApplicationsGmail,
} from "../api";
import type {
  Application,
  GmailStatusResponse,
  GmailSyncApplicationResult,
  GmailSyncApplicationsResponse,
  Job,
} from "../api";
import {
  applicationUpdatedLabel,
  emailStatusLabel,
  lastEmailSummary,
  parseTimestamp,
  submissionStatusLabel,
} from "../lib/workflow";
import {
  buildApplicationRowActions,
  pipelineStatusLabel,
  pipelineStatusVariant,
} from "../lib/applicationActions";
import type { ApplicationMutationKey } from "../lib/applicationActions";
import { ApplicationPipelineStatus } from "../components/applications/ApplicationPipelineStatus";
import { ApplicationsRowActions } from "../components/applications/ApplicationsRowActions";
import { ApplicationBoard } from "../components/applications/ApplicationBoard";
import type { BoardMove } from "../lib/boardMoves";
import { usePhone } from "../lib/phone";
import {
  Button,
  EmptyState,
  FilterChips,
  PageHeader,
  Toolbar,
  ToolbarGroup,
} from "../components/ui";

function formatChecked(value: string | null | undefined): string | null {
  const then = parseTimestamp(value ?? null);
  if (!then) return null;
  const diff = Date.now() - then.getTime();
  const minutes = Math.round(diff / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? "" : "s"} ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} hour${hours === 1 ? "" : "s"} ago`;
  const days = Math.round(hours / 24);
  return `${days} day${days === 1 ? "" : "s"} ago`;
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleDateString();
}

type FilterId =
  | "all"
  | "drafts"
  | "ready"
  | "submitted"
  | "needs_review"
  | "interviews"
  | "rejected";

const FILTERS: ReadonlyArray<{ id: FilterId; label: string }> = [
  { id: "all", label: "All" },
  { id: "drafts", label: "Drafts" },
  { id: "ready", label: "Ready" },
  { id: "submitted", label: "Submitted" },
  { id: "needs_review", label: "Needs review" },
  { id: "interviews", label: "Interviews" },
  { id: "rejected", label: "Rejected" },
];

// Sort priority for the table: needs-attention rows surface first so the
// user sees rejections / review queues / drafts before quiet
// "waiting for email" rows. Lower numbers sort earlier.
const ATTENTION_ORDER: Record<string, number> = {
  needs_review: 0,
  email_received: 1,
  classified_rejection: 2,
  classified_interview: 3,
  classified_positive: 4,
  classified_offer: 5,
  classified_neutral: 6,
  confirmation_found: 7,
  watching: 8,
  no_match: 9,
  not_watching: 10,
  error: 11,
};

const STAGE_ORDER: Record<string, number> = {
  draft: 0,
  rejected: 1,
  interview: 2,
  offer: 3,
  response_received: 4,
  confirmation_received: 5,
  sent: 6,
  withdrawn: 7,
};

function attentionScore(app: Application): number {
  const stage = STAGE_ORDER[app.timeline_stage] ?? 99;
  const email = ATTENTION_ORDER[app.email_status] ?? 99;
  return stage * 100 + email;
}

function matchesFilter(app: Application, filter: FilterId): boolean {
  switch (filter) {
    case "all":
      return true;
    case "drafts":
      return app.timeline_stage === "draft";
    case "ready":
      return (
        app.timeline_stage === "draft" &&
        app.submission_status === "not_submitted" &&
        app.next_action.toLowerCase().includes("ready")
      );
    case "submitted":
      return app.submission_status === "submitted";
    case "needs_review":
      return app.email_status === "needs_review";
    case "interviews":
      return app.timeline_stage === "interview";
    case "rejected":
      return app.timeline_stage === "rejected";
    default:
      return true;
  }
}

function formatSourceLabel(source: string | null | undefined): string | null {
  if (!source) return null;
  const trimmed = source.trim();
  if (!trimmed) return null;
  return trimmed.replace(/_/g, " ");
}

function syncResultText(res: GmailSyncApplicationResult): string {
  const label = `${res.job_title ?? "—"} — ${res.company ?? "—"}`;
  if (res.skipped_reason) return `${label}: Skipped (${res.skipped_reason})`;
  if (!res.classification) return `${label}: ${res.new_email_status.replace(/_/g, " ")}`;
  const what = res.application_status_changed
    ? `${res.new_application_status} (was ${res.previous_application_status})`
    : res.classification.replace(/_/g, " ");
  const top = res.evidence[0];
  return `${label}: ${what}${top ? ` — Evidence: "${top.text}"` : ""}`;
}

/** What a sync found: only the news, with every application a click away. */
function SyncResults({ results }: { results: GmailSyncApplicationResult[] }) {
  if (results.length === 0) return null;
  const news = results.filter((r) => r.changed || r.new_email_status === "needs_review");
  const rest = results.filter((r) => !news.includes(r));
  const list = (rows: GmailSyncApplicationResult[]) => (
    <ul className="applications-sync-results">
      {rows.map((r) => (
        <li key={r.application_id}>{syncResultText(r)}</li>
      ))}
    </ul>
  );
  return (
    <>
      {news.length ? list(news) : <p className="applications-toolbar-summary">Nothing new since the last sync.</p>}
      {rest.length ? (
        <details className="applications-sync-rest">
          <summary>
            {rest.length} {rest.length === 1 ? "application" : "applications"} with nothing new
          </summary>
          {list(rest)}
        </details>
      ) : null}
    </>
  );
}

export function ApplicationsPage() {
  const phone = usePhone();
  const [applications, setApplications] = useState<Application[] | null>(null);
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pendingActionId, setPendingActionId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [lastMove, setLastMove] = useState<{
    before: Application;
    move: BoardMove;
  } | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [syncError, setSyncError] = useState<string | null>(null);
  const [syncResult, setSyncResult] =
    useState<GmailSyncApplicationsResponse | null>(null);
  const [gmailStatus, setGmailStatus] = useState<GmailStatusResponse | null>(
    null,
  );
  const [filter, setFilter] = useState<FilterId>("all");
  // The sidebar's stage counts link here with ?stage=<bucket>; the list then
  // shows exactly the rows that count was made from.
  const [searchParams, setSearchParams] = useSearchParams();
  const stageParam = searchParams.get("stage");
  const stage = isStageBucketId(stageParam) ? stageParam : null;
  const view = searchParams.get("view") === "board" ? "board" : "list";

  function setView(next: "list" | "board") {
    const params = new URLSearchParams(searchParams);
    if (next === "board") {
      params.set("view", "board");
      // The board shows every stage at once.
      params.delete("stage");
    } else {
      params.delete("view");
    }
    setSearchParams(params);
  }

  async function onBoardMove(app: Application, move: BoardMove) {
    const ok = await runAction(app.id, move.run);
    // Every move can be taken back from the bar this shows, so a slip of
    // the mouse never needs a trip to the application's page.
    setLastMove(ok ? { before: app, move } : null);
  }

  async function undoLastMove() {
    if (!lastMove) return;
    const { before, move } = lastMove;
    setPendingActionId(before.id);
    setActionError(null);
    try {
      await move.undo(before);
      setApplications(await listApplications());
      setLastMove(null);
    } catch (err: unknown) {
      setActionError(
        err instanceof ApiError ? err.message : "Could not undo that move",
      );
    } finally {
      setPendingActionId(null);
    }
  }

  // A stage link narrows the list on its own: drop any chip filter so the
  // rows always match the sidebar count the user clicked.
  useEffect(() => {
    if (stage) setFilter("all");
  }, [stage]);

  function clearStage() {
    const next = new URLSearchParams(searchParams);
    next.delete("stage");
    setSearchParams(next);
  }

  useEffect(() => {
    let cancelled = false;
    Promise.all([listApplications(), listJobs()])
      .then(([apps, js]) => {
        if (cancelled) return;
        setApplications(apps);
        setJobs(js);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const message =
          err instanceof ApiError ? err.message : "Failed to load applications";
        setError(message);
      });
    getGmailStatus()
      .then((s) => {
        if (!cancelled) setGmailStatus(s);
      })
      .catch(() => {
        // Non-fatal; treat as unknown status.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function runAction(
    appId: string,
    action: (id: string) => Promise<Application>,
  ): Promise<boolean> {
    setPendingActionId(appId);
    setActionError(null);
    try {
      const updated = await action(appId);
      setApplications((prev) =>
        prev ? prev.map((a) => (a.id === updated.id ? updated : a)) : prev,
      );
      return true;
    } catch (err: unknown) {
      const message =
        err instanceof ApiError ? err.message : "Failed to update application";
      setActionError(message);
      return false;
    } finally {
      setPendingActionId(null);
    }
  }

  async function handleSyncGmail() {
    setSyncing(true);
    setSyncError(null);
    setSyncResult(null);
    try {
      const response = await syncApplicationsGmail();
      setSyncResult(response);
      if (response.gmail_connected) {
        try {
          const refreshed = await listApplications();
          setApplications(refreshed);
        } catch {
          // Source of truth is the sync response; ignore refresh failure.
        }
      }
    } catch (err: unknown) {
      // The backend's own words say what to fix (a missing library, an
      // expired login); the bare status code does not.
      setSyncError(extractApiDetail(err));
    } finally {
      setSyncing(false);
    }
  }

  const visibleApplications = useMemo(() => {
    if (!applications) return [];
    const filtered = applications.filter(
      (a) =>
        matchesFilter(a, filter) && (stage === null || stageBucket(a) === stage),
    );
    return [...filtered].sort((a, b) => {
      const scoreA = attentionScore(a);
      const scoreB = attentionScore(b);
      if (scoreA !== scoreB) return scoreA - scoreB;
      const tA = parseTimestamp(a.updated_at)?.getTime() ?? 0;
      const tB = parseTimestamp(b.updated_at)?.getTime() ?? 0;
      return tB - tA;
    });
  }, [applications, filter, stage]);

  const filterCounts = useMemo(() => {
    const counts: Record<FilterId, number> = {
      all: 0,
      drafts: 0,
      ready: 0,
      submitted: 0,
      needs_review: 0,
      interviews: 0,
      rejected: 0,
    };
    if (!applications) return counts;
    counts.all = applications.length;
    for (const filterDef of FILTERS) {
      if (filterDef.id === "all") continue;
      counts[filterDef.id] = applications.filter((a) =>
        matchesFilter(a, filterDef.id),
      ).length;
    }
    return counts;
  }, [applications]);

  if (error) {
    return (
      <section className="applications-page">
        <PageHeader
          title="Applications"
          description="Track drafts, submissions, email evidence, and outcomes."
        />
        <p role="alert" className="error">
          {error}
        </p>
      </section>
    );
  }

  if (applications === null || jobs === null) {
    return (
      <section className="applications-page">
        <PageHeader
          title="Applications"
          description="Track drafts, submissions, email evidence, and outcomes."
        />
        <p>Loading applications…</p>
      </section>
    );
  }

  const jobsById = new Map(jobs.map((j) => [j.id, j]));

  const gmailDisconnected =
    gmailStatus && gmailStatus.configured && !gmailStatus.connected;
  const gmailNotConfigured = gmailStatus && !gmailStatus.configured;

  const filterOptions = FILTERS.map((f) => ({
    id: f.id,
    label: f.label,
    count: filterCounts[f.id],
  }));

  return (
    <section className="applications-page">
      <PageHeader
        title="Applications"
        description="Track drafts, submissions, email evidence, and outcomes."
        actions={
          <div className="view-switch" role="group" aria-label="View">
            <button
              type="button"
              className="view-switch-option"
              aria-pressed={view === "list"}
              onClick={() => setView("list")}
            >
              List
            </button>
            <button
              type="button"
              className="view-switch-option"
              aria-pressed={view === "board"}
              onClick={() => setView("board")}
            >
              Board
            </button>
          </div>
        }
      />

      {stage && view === "list" ? (
        <p className="applications-stage-note" role="status">
          Showing{" "}
          <span className={`stage-dot stage-dot-${stage}`} aria-hidden="true" />{" "}
          <strong>{stageBucketLabel(stage)}</strong> applications.{" "}
          <button type="button" className="link-button" onClick={clearStage}>
            Show every stage
          </button>
        </p>
      ) : null}

      <Toolbar aria-label="Applications toolbar">
        {view === "list" ? (
          <FilterChips
            ariaLabel="Filter applications"
            value={filter}
            options={filterOptions}
            onChange={(next) => {
              setFilter(next);
              if (stage) clearStage();
            }}
          />
        ) : (
          <p className="applications-toolbar-hint">
            {phone
              ? "Use a card's Move to menu when it reaches a new stage."
              : "Drag a card to the stage it reached, or use its Move to menu."}
          </p>
        )}
        <ToolbarGroup align="end">
          {gmailNotConfigured ? (
            <p
              className="applications-toolbar-hint"
              data-testid="sync-gmail-hint"
            >
              Gmail OAuth is not configured.{" "}
              <Link to="/settings">Open Settings</Link> for setup details.
            </p>
          ) : gmailDisconnected ? (
            <p
              className="applications-toolbar-hint"
              data-testid="sync-gmail-hint"
            >
              <Link to="/settings">Connect Gmail in Settings</Link> before
              syncing.
            </p>
          ) : null}
          <Button
            variant="primary"
            onClick={handleSyncGmail}
            disabled={syncing}
            data-testid="sync-gmail-button"
          >
            {syncing ? "Syncing Gmail…" : "Sync Gmail"}
          </Button>
        </ToolbarGroup>
      </Toolbar>

      {syncResult && syncResult.gmail_connected ? (
        <p className="applications-toolbar-summary" role="status">
          Last sync: checked {syncResult.checked_count} application
          {syncResult.checked_count === 1 ? "" : "s"} · Updated{" "}
          {syncResult.updated_count} · No match {syncResult.no_match_count} ·
          Needs review {syncResult.needs_review_count}
        </p>
      ) : null}

      {syncError ? (
        <p role="alert" className="error">
          {syncError}
        </p>
      ) : null}
      {syncResult && !syncResult.gmail_connected ? (
        <p className="applications-toolbar-summary" role="status">
          {syncResult.message ?? "Connect Gmail before syncing applications."}
        </p>
      ) : null}
      {syncResult && syncResult.gmail_connected ? <SyncResults results={syncResult.results} /> : null}
      {gmailStatus && gmailStatus.connected ? (
        <PastApplicationsFinder
          onRecorded={() => {
            Promise.all([listApplications(), listJobs()])
              .then(([apps, js]) => {
                setApplications(apps);
                setJobs(js);
              })
              .catch(() => {
                // The record went through; the list catches up on reload.
              });
          }}
        />
      ) : null}
      {actionError ? (
        <p role="alert" className="error">
          {actionError}
        </p>
      ) : null}

      {view === "board" && lastMove ? (
        <div className="board-undo" role="status">
          <span>
            Moved{" "}
            <strong>
              {jobsById.get(lastMove.before.job_id)?.title ?? "the application"}
            </strong>{" "}
            to {lastMove.move.label}.
          </span>
          <button
            type="button"
            className="link-button"
            onClick={() => void undoLastMove()}
            disabled={pendingActionId !== null}
          >
            Undo
          </button>
          <button
            type="button"
            className="board-undo-dismiss"
            aria-label="Dismiss"
            onClick={() => setLastMove(null)}
          >
            ×
          </button>
        </div>
      ) : null}

      {view === "board" ? (
        <ApplicationBoard
          applications={applications}
          jobsById={jobsById}
          pendingId={pendingActionId}
          onMove={onBoardMove}
          preparingCount={
            jobs.filter(
              (j) =>
                !applications.some(
                  (a) => a.job_id === j.id && a.submitted_at !== null,
                ),
            ).length
          }
        />
      ) : applications.length === 0 ? (
        <EmptyState
          title="No applications yet."
          description="Create or generate a draft from a job to start tracking applications."
        />
      ) : visibleApplications.length === 0 ? (
        <p className="applications-empty-filter">
          No applications match this filter.
        </p>
      ) : (
        <div
          className="applications-table-wrapper"
          data-testid="applications-table"
        >
          <table className="applications-table">
            <thead>
              <tr>
                <th scope="col">Application</th>
                <th scope="col">Pipeline</th>
                <th scope="col">Email</th>
                <th scope="col">Activity</th>
                <th scope="col">Next action</th>
              </tr>
            </thead>
            <tbody>
              {visibleApplications.map((app) => {
                const job = jobsById.get(app.job_id);
                const title = job ? job.title : `Job ${app.job_id}`;
                const company = job ? job.company : null;
                const sourceLabel = formatSourceLabel(job?.source_platform);
                const label = company ? `${title} — ${company}` : title;
                const stageLabel = pipelineStatusLabel(app.timeline_stage);
                const stageVariant = pipelineStatusVariant(app.timeline_stage);
                const submissionLabel = submissionStatusLabel(
                  app.submission_status,
                );
                let submissionCell: string | null;
                if (
                  app.submission_status === "submitted" &&
                  app.submitted_at
                ) {
                  submissionCell = `Submitted ${formatDate(app.submitted_at)}`;
                } else if (app.submission_status === "not_submitted") {
                  submissionCell = "Not submitted yet";
                } else {
                  submissionCell = submissionLabel;
                }
                const emailSummary = lastEmailSummary(app);
                const emailExtra =
                  emailSummary && app.email_link_count > 1
                    ? ` · ${app.email_link_count} emails`
                    : "";
                const gmailCheckedAgo = formatChecked(
                  app.last_gmail_check_at,
                );
                const updatedCell = applicationUpdatedLabel(app);
                const latestRunLabel = app.latest_run_status
                  ? app.latest_run_status.replace(/_/g, " ")
                  : null;
                const isPending = pendingActionId === app.id;
                const rowActions = buildApplicationRowActions(app);
                const onMutate = (key: ApplicationMutationKey) => {
                  const action =
                    key === "submit"
                      ? submitApplication
                      : key === "interview"
                        ? markApplicationInterview
                        : markApplicationRejected;
                  runAction(app.id, action);
                };
                return (
                  <tr
                    key={app.id}
                    className="applications-row"
                    data-application-id={app.id}
                  >
                    <td
                      className="applications-cell-job"
                      data-label="Application"
                    >
                      <div className="applications-row-application">
                        <Link
                          to={`/applications/${app.id}`}
                          className="applications-job-link"
                        >
                          {title}
                        </Link>
                        {company ? (
                          <span className="applications-row-application-company">
                            {company}
                          </span>
                        ) : null}
                        {sourceLabel ? (
                          <span className="applications-row-application-source">
                            {sourceLabel}
                          </span>
                        ) : null}
                      </div>
                    </td>
                    <td
                      data-label="Pipeline"
                      className="applications-cell-pipeline"
                    >
                      <div className="applications-cell-stack applications-cell-status">
                        <ApplicationPipelineStatus
                          variant={stageVariant}
                          label={stageLabel}
                          data-testid={`pipeline-status-${app.id}`}
                        />
                        {submissionCell ? (
                          <span
                            className="applications-cell-subtle"
                            data-testid={`submission-${app.id}`}
                          >
                            {submissionCell}
                          </span>
                        ) : null}
                      </div>
                    </td>
                    <td
                      data-label="Email"
                      className="applications-cell-email"
                    >
                      <div className="applications-cell-stack">
                        <span
                          className="applications-cell-text"
                          data-testid={`email-status-${app.id}`}
                        >
                          {emailStatusLabel(app.email_status)}
                        </span>
                        {emailSummary ? (
                          <span className="applications-cell-email-summary">
                            {emailSummary}
                            {emailExtra}
                          </span>
                        ) : null}
                        {gmailCheckedAgo ? (
                          <span className="applications-cell-subtle">
                            Gmail checked: {gmailCheckedAgo}
                          </span>
                        ) : null}
                      </div>
                    </td>
                    <td
                      data-label="Activity"
                      className="applications-cell-activity"
                    >
                      <div className="applications-cell-stack">
                        <span data-testid={`updated-${app.id}`}>
                          Updated <strong>{updatedCell}</strong>
                        </span>
                        {latestRunLabel ? (
                          <span className="applications-cell-subtle">
                            Latest run: {latestRunLabel}
                          </span>
                        ) : null}
                      </div>
                    </td>
                    <td
                      data-label="Next action"
                      className="applications-cell-next"
                    >
                      <div className="applications-next-action">
                        <span
                          className="applications-cell-next-action"
                          data-testid={`next-action-${app.id}`}
                        >
                          {app.next_action}
                        </span>
                        <ApplicationsRowActions
                          actions={rowActions}
                          label={label}
                          pending={isPending}
                          onMutate={onMutate}
                        />
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
