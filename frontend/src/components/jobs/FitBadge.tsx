import type { Job } from "../../api";
import { StatusBadge } from "../ui";
import { fitBadgeText, fitView, verdictBadgeVariant } from "./fitModel";

/** The fit result of one job as a badge whose text carries the meaning. */
export function FitBadge({ job }: { job: Job }) {
  const view = fitView(job);
  const scored = view.kind === "scored";
  return (
    <StatusBadge
      variant={scored ? verdictBadgeVariant(view.verdict) : "default"}
      className={`fit-badge fit-badge-${scored ? view.verdict : view.kind}`}
    >
      {fitBadgeText(view)}
    </StatusBadge>
  );
}
