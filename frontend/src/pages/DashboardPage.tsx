import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  ApiError,
  listApplications,
  listJobs,
  listResumeVersions,
  listRuns,
} from "../api";
import type {
  Application,
  ClaudeRun,
  Job,
  ResumeVersion,
} from "../api";
import {
  parseTimestamp,
  runIsActive,
  runNeedsImport,
  runStatusLabel,
  type JobStage,
} from "../lib/workflow";
import { buildJobView, type JobView } from "../lib/dashboardJobs";
import {
  DashboardActiveJobs,
  DashboardComingUp,
  DashboardFinishOnPc,
  DashboardInsights,
} from "../components/dashboard";
import { QUIET_AFTER_DAYS, stageBucket } from "../lib/applicationStages";
import { summarizeStanding } from "../lib/dashboardSummary";

const DAY_MS = 24 * 60 * 60 * 1000;

/** Today's date as the page title, like the head of a ledger page. */
function todayTitle(now: Date = new Date()): string {
  return now.toLocaleDateString(undefined, {
    weekday: "long",
    day: "numeric",
    month: "long",
  });
}

function formatTimestamp(value: string | null): string {
  const d = parseTimestamp(value);
  if (!d) return "—";
  return d.toLocaleString();
}

function formatRelative(value: string | null): string {
  const d = parseTimestamp(value);
  if (!d) return "—";
  const diffMs = Date.now() - d.getTime();
  const minutes = Math.round(diffMs / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  if (days < 14) return `${days}d ago`;
  return d.toLocaleDateString();
}

interface NextAction {
  title: string;
  description: string;
  href: string;
  cta: string;
}

function computeNextAction(views: JobView[]): NextAction | null {
  const priority: JobStage[] = [
    "approved",
    "draft_ready",
    "tailoring",
    "captured",
  ];
  for (const stage of priority) {
    const view = views.find((v) => v.stage === stage);
    if (!view) continue;
    const company = view.job.company;
    const title = view.job.title;
    if (stage === "approved" && view.approvedVersion) {
      const target = view.openApp
        ? `/applications/${view.openApp.id}`
        : `/jobs/${view.job.id}`;
      return {
        title: `Submit application to ${company}`,
        description: `${title} — your tailored resume is approved and ready to send.`,
        href: target,
        cta: view.openApp ? "Continue application" : "Open job",
      };
    }
    if (stage === "draft_ready" && view.pendingVersion) {
      return {
        title: `Review tailored resume for ${company}`,
        description: `${title} — a new draft is waiting on your approval.`,
        href: `/resume-versions/${view.pendingVersion.id}`,
        cta: "Review resume",
      };
    }
    if (stage === "tailoring" && view.inFlightRun) {
      return {
        title: `Tailoring resume for ${company}`,
        description: `${title} — a tailoring run is in progress. Check on it when it finishes.`,
        href: `/runs/${view.inFlightRun.id}`,
        cta: "View run",
      };
    }
    if (stage === "captured") {
      return {
        title: `Tailor a resume for ${company}`,
        description: `${title} — pick a master resume and start a tailoring run.`,
        href: `/jobs/${view.job.id}`,
        cta: "Open job",
      };
    }
  }
  return null;
}

interface ActivityItem {
  id: string;
  time: string;
  label: string;
  href: string;
  sub: string;
}

function buildActivity(
  jobs: Job[],
  applications: Application[],
  versions: ResumeVersion[],
  runs: ClaudeRun[],
): ActivityItem[] {
  const jobsById = new Map(jobs.map((j) => [j.id, j]));
  const items: ActivityItem[] = [];

  for (const app of applications) {
    const job = jobsById.get(app.job_id);
    const label = job ? `${job.title} — ${job.company}` : "Application";
    if (app.submitted_at) {
      items.push({
        id: `app-sub-${app.id}`,
        time: app.submitted_at,
        label: `Application submitted · ${label}`,
        href: `/applications/${app.id}`,
        sub: formatRelative(app.submitted_at),
      });
    } else {
      items.push({
        id: `app-${app.id}`,
        time: app.created_at,
        label: `Application started · ${label}`,
        href: `/applications/${app.id}`,
        sub: formatRelative(app.created_at),
      });
    }
  }

  for (const v of versions) {
    const job = jobsById.get(v.job_id);
    const label = job ? `${job.title} — ${job.company}` : "Resume version";
    if (v.approved_at) {
      items.push({
        id: `v-app-${v.id}`,
        time: v.approved_at,
        label: `Resume approved · ${label}`,
        href: `/resume-versions/${v.id}`,
        sub: formatRelative(v.approved_at),
      });
    }
    items.push({
      id: `v-${v.id}`,
      time: v.created_at,
      label: `Resume draft ${v.version_number} · ${label}`,
      href: `/resume-versions/${v.id}`,
      sub: formatRelative(v.created_at),
    });
  }

  for (const r of runs) {
    const job = jobsById.get(r.job_id);
    const label = job ? `${job.title} — ${job.company}` : "Tailoring run";
    items.push({
      id: `r-${r.id}`,
      time: r.created_at,
      label: `Tailoring run · ${label}`,
      href: `/runs/${r.id}`,
      sub: formatRelative(r.created_at),
    });
  }

  return items
    .sort((a, b) => b.time.localeCompare(a.time))
    .slice(0, 6);
}

export function DashboardPage() {
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [applications, setApplications] = useState<Application[] | null>(null);
  const [runs, setRuns] = useState<ClaudeRun[] | null>(null);
  const [resumeVersions, setResumeVersions] = useState<ResumeVersion[] | null>(
    null,
  );
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      listJobs(),
      listApplications(),
      listRuns(),
      listResumeVersions(),
    ])
      .then(([js, apps, rs, vs]) => {
        if (cancelled) return;
        setJobs(js);
        setApplications(apps);
        setRuns(rs);
        setResumeVersions(vs);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        const message =
          err instanceof ApiError ? err.message : "Failed to load dashboard";
        setError(message);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (error) {
    return (
      <section className="dashboard">
        <header className="page-header dashboard-header">
          <p className="dashboard-eyebrow">Application cockpit</p>
          <h2>{todayTitle()}</h2>
        </header>
        <p role="alert" className="error">
          {error}
        </p>
      </section>
    );
  }

  if (
    jobs === null ||
    applications === null ||
    runs === null ||
    resumeVersions === null
  ) {
    return (
      <section className="dashboard">
        <header className="page-header dashboard-header">
          <p className="dashboard-eyebrow">Application cockpit</p>
          <h2>{todayTitle()}</h2>
        </header>
        <p>Loading dashboard…</p>
      </section>
    );
  }

  const submittedJobIds = new Set(
    applications.filter((a) => a.submitted_at !== null).map((a) => a.job_id),
  );
  const activeJobs = jobs.filter((j) => !submittedJobIds.has(j.id));
  const inFlightRuns = runs.filter(
    (run) => runIsActive(run.status) || runNeedsImport(run, resumeVersions),
  );
  const submittedApplications = applications.filter(
    (a) => a.submitted_at !== null,
  );
  const draftsApproved = resumeVersions.filter((v) => v.approved_at !== null);

  const activeJobViews = activeJobs.map((j) =>
    buildJobView(j, resumeVersions, applications, runs),
  );

  const nextAction = computeNextAction(activeJobViews);
  const waitingApps = applications.filter((a) => stageBucket(a) === "sent");
  const nowMs = Date.now();
  const standing = summarizeStanding({
    draftsToReview: activeJobViews.filter((v) => v.stage === "draft_ready")
      .length,
    readyToSend: activeJobViews.filter((v) => v.stage === "approved").length,
    waiting: waitingApps.length,
    quiet: waitingApps.filter((a) => {
      const last =
        parseTimestamp(a.last_email_at) ?? parseTimestamp(a.submitted_at);
      // Whole days, the same rule the board uses for "No news for N days".
      return (
        last !== null &&
        Math.floor((nowMs - last.getTime()) / DAY_MS) > QUIET_AFTER_DAYS
      );
    }).length,
    interviews: applications.filter((a) => a.timeline_stage === "interview")
      .length,
    hasData:
      jobs.length > 0 ||
      applications.length > 0 ||
      runs.length > 0 ||
      resumeVersions.length > 0,
  });
  const activity = buildActivity(jobs, applications, resumeVersions, runs);
  const hasData =
    jobs.length > 0 ||
    applications.length > 0 ||
    runs.length > 0 ||
    resumeVersions.length > 0;

  return (
    <section className="dashboard">
      <header className="page-header dashboard-header">
        <p className="dashboard-eyebrow">Application cockpit</p>
        <h2>{todayTitle()}</h2>
        <p className="dashboard-standing">
          {standing.map((part, i) =>
            part.mark ? (
              <span key={i} className="mark">
                {part.text}
              </span>
            ) : (
              <span key={i}>{part.text}</span>
            ),
          )}
        </p>
        <p className="dashboard-summary-sr">
          {activeJobs.length} active jobs · {inFlightRuns.length} in-flight runs
          · {submittedApplications.length} applications submitted
        </p>
      </header>

      <ul className="summary-cards" aria-label="Summary">
        <li className="summary-card">
          <span className="summary-card-label">Active jobs</span>
          <span className="summary-card-value">{activeJobs.length}</span>
          <Link to="/jobs" className="summary-card-link">
            View jobs
          </Link>
        </li>
        <li className="summary-card">
          <span className="summary-card-label">Drafts approved</span>
          <span className="summary-card-value">{draftsApproved.length}</span>
          <span className="summary-card-meta">
            {draftsApproved.length === 0
              ? "Approve a draft to unlock submitting"
              : "Approved and ready to send"}
          </span>
        </li>
        <li className="summary-card">
          <span className="summary-card-label">Applications submitted</span>
          <span className="summary-card-value">
            {submittedApplications.length}
          </span>
          <Link to="/applications" className="summary-card-link">
            View applications
          </Link>
        </li>
        <li className="summary-card">
          <span className="summary-card-label">In-flight runs</span>
          <span className="summary-card-value">{inFlightRuns.length}</span>
          <span className="summary-card-meta">
            {inFlightRuns.length === 0
              ? "No tailoring runs in progress"
              : "Tailoring in progress"}
          </span>
        </li>
      </ul>

      <section className="dashboard-section" aria-labelledby="dashboard-next">
        <h3 id="dashboard-next">Next action</h3>
        {nextAction ? (
          <article className="next-action-card">
            <div className="next-action-body">
              <h4 className="next-action-title">{nextAction.title}</h4>
              <p className="next-action-description">
                {nextAction.description}
              </p>
            </div>
            <Link to={nextAction.href} className="button button-primary">
              {nextAction.cta}
            </Link>
          </article>
        ) : (
          <p className="dashboard-empty">
            {hasData
              ? "Nothing waiting on you — every active job is up to date."
              : "Once you capture a job, your next action will appear here."}
          </p>
        )}
      </section>

      <DashboardFinishOnPc jobs={jobs} />

      <DashboardComingUp />

      <DashboardInsights />

      <DashboardActiveJobs views={activeJobViews} />

      <section className="dashboard-section dashboard-later" aria-labelledby="dashboard-runs">
        <h3 id="dashboard-runs">In-flight runs</h3>
        {inFlightRuns.length === 0 ? (
          <p className="dashboard-empty">
            No runs in progress — start a tailoring run from a job page.
          </p>
        ) : (
          <ul className="run-list">
            {inFlightRuns.map((run) => {
              const job = jobs.find((j) => j.id === run.job_id);
              const label = job
                ? `${job.title} — ${job.company}`
                : `Run ${run.id}`;
              return (
                <li key={run.id} className="run-list-item">
                  <Link to={`/runs/${run.id}`}>
                    <strong>{label}</strong>
                  </Link>
                  <span className="run-meta-inline">
                    {" "}
                    · {runStatusLabel(run.status)} ·{" "}
                    {formatTimestamp(run.created_at)}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section
        className="dashboard-section dashboard-later"
        aria-labelledby="dashboard-activity"
      >
        <h3 id="dashboard-activity">Recent activity</h3>
        {activity.length === 0 ? (
          <p className="dashboard-empty">
            No applications yet — approve a tailored resume on a job to create one.
          </p>
        ) : (
          <ol className="timeline">
            {activity.map((item) => (
              <li key={item.id} className="timeline-item">
                <span className="timeline-dot" aria-hidden="true" />
                <div className="timeline-body">
                  <Link to={item.href} className="timeline-title">
                    {item.label}
                  </Link>
                  <span className="timeline-meta">{item.sub}</span>
                </div>
              </li>
            ))}
          </ol>
        )}
      </section>
    </section>
  );
}
