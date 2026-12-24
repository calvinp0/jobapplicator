import type { JobFit } from "../../api";
import { Dealbreakers, Reasons, RequirementChecklist } from "../jobs/JobFitCard";
import { preferredGaps, requiredGaps } from "./referralModel";

/** What a scored posting asks for that you lack, and the full checklist. */
export function PostingFit({ fit }: { fit: JobFit }) {
  const required = requiredGaps({ fit });
  const preferred = preferredGaps({ fit });
  const gaps = required.length + preferred.length;
  return (
    <>
      <p className="referral-gaps">
        {required.length
          ? `Missing required: ${required.map((r) => r.skill).join(", ")}`
          : "Meets every required item"}
        {preferred.length
          ? ` · Missing preferred: ${preferred.map((r) => r.skill).join(", ")}`
          : ""}
      </p>
      {fit.reasons[0] ? <p className="referral-reason">{fit.reasons[0]}</p> : null}
      <details className="referral-details">
        <summary>{gaps ? `See ${gaps} ${gaps === 1 ? "gap" : "gaps"} and matches` : "Every requirement"}</summary>
        <div className="referral-details-body">
          <Dealbreakers fit={fit} />
          <RequirementChecklist fit={fit} />
          <Reasons reasons={fit.reasons} />
        </div>
      </details>
    </>
  );
}
