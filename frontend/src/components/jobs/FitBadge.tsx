import type { Job } from "../../api";
import { StatusBadge } from "../ui";
import { fitBadgeText, fitView, verdictBadgeVariant } from "./fitModel";

/** The fit result of one job as a badge whose text carries the meaning. */
export function FitBadge({ job }: { job: Job }) {
  const view = fitView(job);
  const text = fitBadgeText(view);
  if (view.kind === "scored") {
    return (
      <StatusBadge
        variant={verdictBadgeVariant(view.verdict)}
        className={`fit-badge fit-badge-${view.verdict}`}
      >
        {text}
      </StatusBadge>
    );
  }
  return (
    <StatusBadge className={`fit-badge fit-badge-${view.kind}`}>
      {text}
    </StatusBadge>
  );
}
