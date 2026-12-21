import { useId } from "react";
import type { FitRequirement, Job, JobFit } from "../../api";
import { Button } from "../ui";
import { FitBadge } from "./FitBadge";
import {
  dealbreakerForcedSkip,
  fitView,
  formatScoredAt,
  importanceLabel,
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

type ChecklistItem = FitRequirement & { met: boolean };

/**
 * Every requirement the posting asks for, met or not, in one checklist:
 * required ones first, each marked Met or Gap in words (never colour alone).
 */
export function RequirementChecklist({ fit }: { fit: JobFit }) {
  const headingId = useId();
  const items: ChecklistItem[] = [
    ...fit.matched_requirements.map((r) => ({ ...r, met: true })),
    ...fit.missing_requirements.map((r) => ({ ...r, met: false })),
  ];
  const groups = [
    { key: "required", label: "Required", items: items.filter((i) => i.importance === "required") },
    { key: "preferred", label: "Preferred", items: items.filter((i) => i.importance !== "required") },
  ];
  const tally = groups
    .filter((g) => g.items.length > 0)
    .map((g) => `${g.items.filter((i) => i.met).length} of ${g.items.length} ${g.label.toLowerCase()} met`)
    .join(" · ");

  return (
    <div className="fit-card-section">
      <h5 id={headingId} className="fit-card-subheading">
        Requirements
      </h5>
      {items.length === 0 ? (
        <p className="muted fit-card-none">None listed</p>
      ) : (
        <>
          <p className="fit-checklist-tally">{tally}</p>
          {groups.map((group) =>
            group.items.length === 0 ? null : (
              <ul
                key={group.key}
                aria-label={`${group.label} requirements`}
                className="fit-checklist"
              >
                {/* Gaps first inside a group: they are what to plan for. */}
                {[...group.items.filter((i) => !i.met), ...group.items.filter((i) => i.met)].map(
                  (item, index) => (
                    <li
                      key={`${item.requirement}-${index}`}
                      className={item.met ? "fit-check fit-check-met" : "fit-check fit-check-gap"}
                    >
                      <span className="fit-check-mark">{item.met ? "Met" : "Gap"}</span>
                      <span className="fit-check-body">
                        <span className="fit-check-text">{item.requirement}</span>
                        <span className="fit-check-skill">
                          {item.met ? "Shown by " : "Needs "}
                          {item.skill} · {importanceLabel(item.importance)}
                        </span>
                      </span>
                    </li>
                  ),
                )}
              </ul>
            ),
          )}
        </>
      )}
    </div>
  );
}

export function Reasons({ reasons }: { reasons: string[] }) {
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

export function Dealbreakers({ fit }: { fit: JobFit }) {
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
          <RequirementChecklist fit={view.fit} />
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
