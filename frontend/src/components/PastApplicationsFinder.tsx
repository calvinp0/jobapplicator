import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { findPastApplications, recordPastApplication } from "../api";
import type { PastApplicationProposal } from "../api";
import { extractApiDetail } from "../lib/api-errors";
import { Button } from "./ui";

/** What each classifier label means to the applicant. */
const LABELS: Record<string, string> = {
  submission_confirmation: "Confirmation",
  rejection: "Rejection",
  interview_request: "Interview request",
  recruiter_followup: "Recruiter follow-up",
  assessment: "Assessment",
  offer: "Offer",
  application_update: "Update",
};

/** What a label leaves the application as, when it moves it. */
const OUTCOMES: Record<string, string> = {
  rejection: "Rejected",
  interview_request: "Interview",
  recruiter_followup: "Interview",
  assessment: "Interview",
  offer: "Offer",
};

export function emailLabel(classification: string): string {
  return LABELS[classification] ?? classification.replace(/_/g, " ");
}

/** The stage recording would leave the application in: the latest reply decides. */
export function proposalOutcome(proposal: PastApplicationProposal): string {
  let outcome = "Sent";
  for (const email of proposal.emails) {
    outcome = OUTCOMES[email.classification] ?? outcome;
  }
  return outcome;
}

function day(iso: string | null): string {
  if (!iso) return "an unknown date";
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? "an unknown date"
    : date.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

const keyOf = (p: PastApplicationProposal) => p.job_id ?? `company:${p.company}`;

interface PastApplicationsFinderProps {
  /** Called after a proposal is recorded, so the list can reload. */
  onRecorded: () => void;
}

/**
 * Finds applications made outside the app from the replies in Gmail, and
 * records each one only when the applicant confirms it.
 */
export function PastApplicationsFinder({ onRecorded }: PastApplicationsFinderProps) {
  const ids = useId();
  const [searching, setSearching] = useState(false);
  const [proposals, setProposals] = useState<PastApplicationProposal[] | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  // The job chosen for a proposal whose mail did not name one.
  const [chosen, setChosen] = useState<Record<string, string>>({});

  async function find() {
    setSearching(true);
    setError(null);
    setNotice(null);
    setStatus("");
    try {
      const result = await findPastApplications();
      if (!result.gmail_connected) {
        setProposals(null);
        setNotice(result.message ?? "Connect Gmail in Settings first.");
        return;
      }
      setProposals(result.proposals);
      setStatus(
        result.proposals.length === 0
          ? "No replies in Gmail point at a job you haven't marked applied."
          : `Found ${result.proposals.length} past application${result.proposals.length === 1 ? "" : "s"} in Gmail. Check each one before recording it.`,
      );
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setSearching(false);
    }
  }

  function drop(key: string) {
    setProposals((prev) => (prev ?? []).filter((p) => keyOf(p) !== key));
  }

  async function record(proposal: PastApplicationProposal) {
    const key = keyOf(proposal);
    const jobId = proposal.job_id ?? chosen[key];
    if (!jobId || !proposal.applied_on || busy) return;
    const title =
      proposal.job_title ?? proposal.candidate_jobs.find((j) => j.id === jobId)?.title ?? "the job";
    setBusy(key);
    setError(null);
    try {
      await recordPastApplication(jobId, {
        applied_at: proposal.applied_on,
        emails: proposal.emails,
      });
      drop(key);
      setStatus(
        `Recorded ${title} at ${proposal.company}: applied ${day(proposal.applied_on)}, now ${proposalOutcome(proposal)}.`,
      );
      onRecorded();
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="past-apps" aria-labelledby={`${ids}-h`}>
      <div className="past-apps-bar">
        <p id={`${ids}-h`} className="past-apps-lead">
          Applied somewhere without marking it? Gmail replies can tell.
        </p>
        <Button variant="secondary" size="sm" onClick={() => void find()} disabled={searching}>
          {searching ? "Reading Gmail…" : "Find past applications in Gmail"}
        </Button>
      </div>

      <p role="status" className="past-apps-status">
        {status}
      </p>
      {notice ? (
        <p className="past-apps-status">
          {notice} <Link to="/settings">Open Settings</Link>
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}

      {proposals && proposals.length > 0 ? (
        <ul className="past-apps-list">
          {proposals.map((proposal) => {
            const key = keyOf(proposal);
            const selectId = `${ids}-${key}`;
            const jobId = proposal.job_id ?? chosen[key];
            return (
              <li key={key} className="past-apps-item">
                <div className="past-apps-main">
                  <p className="past-apps-title">
                    <strong>{proposal.job_title ?? "Which job?"}</strong>
                    <span> · {proposal.company}</span>
                  </p>
                  <p className="past-apps-meta">
                    Applied {day(proposal.applied_on)} · would be{" "}
                    <strong>{proposalOutcome(proposal)}</strong>
                  </p>
                  {proposal.job_id ? null : (
                    <label className="field past-apps-choose" htmlFor={selectId}>
                      <span>The mail doesn't name the job. Pick it:</span>
                      <select
                        id={selectId}
                        value={chosen[key] ?? ""}
                        onChange={(e) => setChosen((prev) => ({ ...prev, [key]: e.target.value }))}
                      >
                        <option value="">Choose a job…</option>
                        {proposal.candidate_jobs.map((job) => (
                          <option key={job.id} value={job.id}>
                            {job.title}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  <ul className="past-apps-emails">
                    {proposal.emails.map((email) => (
                      <li key={email.message_id}>
                        <span className={`past-apps-tag past-apps-tag-${email.classification}`}>
                          {emailLabel(email.classification)}
                        </span>{" "}
                        <time dateTime={email.received_at ?? undefined}>{day(email.received_at)}</time>
                        {" · "}
                        <span className="past-apps-subject">{email.subject ?? "(no subject)"}</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <div className="past-apps-actions">
                  <Button
                    size="sm"
                    onClick={() => void record(proposal)}
                    aria-disabled={!jobId || busy !== null ? "true" : undefined}
                  >
                    {busy === key ? "Recording…" : "Record as applied"}
                  </Button>
                  <Button variant="secondary" size="sm" onClick={() => drop(key)}>
                    Not this
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}
