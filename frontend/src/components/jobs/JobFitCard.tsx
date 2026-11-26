import { useId } from "react";
import type { FitRequirement, Job, JobFit } from "../../api";
import { Button } from "../ui";
import { FitBadge } from "./FitBadge";
import {
  dealbreakerForcedSkip,
  fitView,
  formatScoredAt,
  importanceLabel,
  requirementsByImportance,
  verdictLabel,
} from "./fitModel";
import { useScoreFit } from "./useScoreFit";

interface JobFitCardProps {
  job: Job;
  /** Called with the updated job after a successful score. */
  onScored: (job: Job) => void;
  /** Called when the server reports the job is already being scored. */
  onBusy?: (job: Job) => void;
}

function RequirementList({
  title,
  items,
}: {
  title: string;
  items: FitRequirement[];
}) {
  const headingId = useId();
  return (
    <div className="fit-card-section">
      <h5 id={headingId} className="fit-card-subheading">
        {title}
      </h5>
      {items.length === 0 ? (
        <p className="muted fit-card-none">None listed</p>
      ) : (
        <ul aria-labelledby={headingId} className="fit-card-list">
          {requirementsByImportance(items).map((item, index) => (
            <li key={`${item.requirement}-${index}`}>
              <span>
                {item.requirement} · {item.skill}
              </span>{" "}
              <span className="fit-tag">
                {importanceLabel(item.importance)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Reasons({ reasons }: { reasons: string[] }) {
  const headingId = useId();
  return (
    <div className="fit-card-section">
      <h5 id={headingId} className="fit-card-subheading">
        Reasons
      </h5>
      {reasons.length === 0 ? (
        <p className="muted fit-card-none">None listed</p>
      ) : (
        <ol aria-labelledby={headingId} className="fit-card-list">
          {reasons.map((reason, index) => (
            <li key={index}>{reason}</li>
          ))}
        </ol>
      )}
    </div>
  );
}

function Dealbreakers({ fit }: { fit: JobFit }) {
  const titleId = useId();
  if (fit.dealbreakers_hit.length === 0) return null;
  const forced = dealbreakerForcedSkip(fit);
  return (
    <div
      role="group"
      aria-labelledby={titleId}
      className={
        forced ? "fit-dealbreakers fit-dealbreakers-forced" : "fit-dealbreakers"
      }
    >
      <strong id={titleId}>
        {forced ? "Skip: dealbreaker hit" : "Dealbreakers hit"}
      </strong>
      <ul className="fit-card-list">
        {fit.dealbreakers_hit.map((item, index) => (
          <li key={index}>{item}</li>
        ))}
      </ul>
      {forced && fit.meta.model_verdict !== "skip" ? (
        <p className="fit-dealbreakers-note">
          The model alone rated this {verdictLabel(fit.meta.model_verdict)}.
        </p>
      ) : null}
    </div>
  );
}

/**
 * The fit result of one job with the action to score or re-score it. The
 * heading is an h4 so the job page keeps its five step headings at h3.
 */
export function JobFitCard({ job, onScored, onBusy }: JobFitCardProps) {
  const titleId = useId();
  const { scoringId, error, status, score } = useScoreFit(onScored, onBusy);
  // Scoring is under way here (this click) or on the server (`fit_scoring`,
  // for example a request started from the Jobs page).
  const busy = scoringId !== null || job.fit_scoring === true;
  const view = fitView(job);
  const scoredAt =
    view.kind === "unscored" ? null : formatScoredAt(view.scoredAt);

  return (
    <div className="fit-card" role="group" aria-labelledby={titleId}>
      <h4 id={titleId} className="fit-card-title">
        Job fit
      </h4>
      <div className="fit-card-summary">
        <FitBadge job={job} />
        {scoredAt ? (
          <span className="muted">
            {view.kind === "placeholder" ? "Placeholder stored" : "Scored"}{" "}
            {scoredAt}
          </span>
        ) : null}
      </div>

      {view.kind === "placeholder" ? (
        <>
          <p className="fit-placeholder-notice">
            This is a dry-run placeholder, not a real score. Score again with
            the model switched on to get a real one.
          </p>
          <Reasons reasons={view.fit.reasons} />
        </>
      ) : null}

      {view.kind === "scored" && view.fit === null ? (
        <p className="muted">
          Details for this score are no longer available. Re-score to see
          reasons.
        </p>
      ) : null}

      {view.kind === "scored" && view.fit ? (
        <>
          <Dealbreakers fit={view.fit} />
          <Reasons reasons={view.fit.reasons} />
          <RequirementList
            title="Matched requirements"
            items={view.fit.matched_requirements}
          />
          <RequirementList
            title="Missing requirements"
            items={view.fit.missing_requirements}
          />
        </>
      ) : null}

      <div className="fit-card-actions" aria-busy={busy ? "true" : undefined}>
        <Button
          variant={view.kind === "unscored" ? "primary" : "secondary"}
          size="sm"
          aria-disabled={busy ? "true" : undefined}
          onClick={() => {
            if (!busy) void score(job);
          }}
        >
          {busy
            ? "Scoring…"
            : view.kind === "unscored"
              ? "Score fit"
              : "Re-score fit"}
        </Button>
      </div>
      <p role="status" className="fit-status">
        {status}
      </p>
      {error ? (
        <p role="alert" className="error">
          {error.message}
        </p>
      ) : job.fit_scoring_error && !busy ? (
        <p role="alert" className="error">
          {`Scoring failed: ${job.fit_scoring_error}`}
          {view.kind === "unscored" ? "" : " The previous score is kept."}
        </p>
      ) : null}
    </div>
  );
}
