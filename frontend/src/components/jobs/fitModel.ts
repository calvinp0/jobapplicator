import { ApiError } from "../../api";
import type { FitRequirement, Job, JobFit } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { parseTimestamp } from "../../lib/workflow";
import type { StatusBadgeVariant } from "../ui";

/**
 * What the fit column and the fit card show for a job.
 *
 * - `unscored`: nothing stored.
 * - `placeholder`: a dry run stored a stand-in result. It is not a score.
 * - `scored`: a real score. `fit` is null when the stored detail no longer
 *   validates but the flat score and verdict are still set.
 */
export type FitView =
  | { kind: "unscored" }
  | { kind: "placeholder"; scoredAt: string | null; fit: JobFit }
  | {
      kind: "scored";
      score: number;
      verdict: string;
      scoredAt: string | null;
      fit: JobFit | null;
    };

export function fitView(job: Job): FitView {
  const fit = job.fit ?? null;
  if (fit?.meta.dry_run) {
    return {
      kind: "placeholder",
      scoredAt: fit.scored_at ?? job.fit_scored_at ?? null,
      fit,
    };
  }
  const score = job.fit_score ?? fit?.score ?? null;
  if (score === null) return { kind: "unscored" };
  return {
    kind: "scored",
    score,
    verdict: job.fit_verdict ?? fit?.verdict ?? "",
    scoredAt: job.fit_scored_at ?? fit?.scored_at ?? null,
    fit,
  };
}

const VERDICT_LABELS: Record<string, string> = {
  strong: "Strong fit",
  possible: "Possible fit",
  stretch: "Stretch",
  skip: "Skip",
};

const VERDICT_VARIANTS: Record<string, StatusBadgeVariant> = {
  strong: "completed",
  possible: "running",
  stretch: "pending",
  skip: "failed",
};

export function verdictLabel(verdict: string): string {
  return VERDICT_LABELS[verdict] ?? verdict;
}

export function verdictBadgeVariant(verdict: string): StatusBadgeVariant {
  return VERDICT_VARIANTS[verdict] ?? "default";
}

/** True when a dealbreaker, not the model, made the verdict `skip`. */
export function dealbreakerForcedSkip(fit: JobFit | null | undefined): boolean {
  return !!fit && fit.verdict === "skip" && fit.dealbreakers_hit.length > 0;
}

/** True only for a real skip verdict; a dry-run placeholder never warns. */
export function isSkipWarning(job: Job): boolean {
  const view = fitView(job);
  return view.kind === "scored" && view.verdict === "skip";
}

function createdTime(job: Job): number {
  return parseTimestamp(job.created_at)?.getTime() ?? 0;
}

/**
 * Same order as `GET /jobs?sort=fit`: jobs with a score first by score
 * descending, then newest first; jobs with no score last, newest first. A
 * dry-run placeholder is stored with score 0, so it ranks as scored.
 */
export function compareByFit(a: Job, b: Job): number {
  const as = a.fit_score ?? null;
  const bs = b.fit_score ?? null;
  if (as === null && bs !== null) return 1;
  if (as !== null && bs === null) return -1;
  if (as !== null && bs !== null && as !== bs) return bs - as;
  return createdTime(b) - createdTime(a);
}

/** Required items first; otherwise the stored order. */
export function requirementsByImportance(
  items: FitRequirement[],
): FitRequirement[] {
  return [
    ...items.filter((r) => r.importance === "required"),
    ...items.filter((r) => r.importance !== "required"),
  ];
}

export function importanceLabel(importance: string): string {
  return importance === "required" ? "Required" : "Preferred";
}

export function formatScoredAt(value: string | null): string | null {
  const parsed = parseTimestamp(value);
  return parsed ? parsed.toLocaleString() : null;
}

/** The text for a fit badge. Meaning never rests on colour alone. */
export function fitBadgeText(view: FitView): string {
  switch (view.kind) {
    case "unscored":
      return "Not scored";
    case "placeholder":
      return "Placeholder (dry run)";
    case "scored":
      return view.verdict
        ? `${view.score} · ${verdictLabel(view.verdict)}`
        : String(view.score);
  }
}

export const NETWORK_ERROR_MESSAGE =
  "Could not reach the app server. Check that it is running, then try again.";

/**
 * A readable message for a failed scoring call. The backend's own message is
 * kept; a dropped connection never surfaces as the browser's raw text.
 */
export function fitErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    const message = extractApiDetail(err);
    return err.status === 502 ? `Scoring failed: ${message}` : message;
  }
  return NETWORK_ERROR_MESSAGE;
}

export function jobLabel(job: Pick<Job, "title" | "company">): string {
  return `${job.title} at ${job.company}`;
}

export function scoringStatusText(job: Job): string {
  return `Scoring fit for ${jobLabel(job)}. This can take a minute or two.`;
}

export function scoredStatusText(job: Job): string {
  const view = fitView(job);
  const label = jobLabel(job);
  switch (view.kind) {
    case "unscored":
      return `Scoring finished for ${label}, but no score was stored.`;
    case "placeholder":
      return `Placeholder stored for ${label} (dry run). It is not a real score.`;
    case "scored":
      return `Fit scored for ${label}: ${fitBadgeText(view)}.`;
  }
}
