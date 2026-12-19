import type { ApplicationFill, Job } from "../api";

const FILLABLE_HOSTS = [
  /\.myworkdayjobs\.com$/,
  /\.myworkdaysite\.com$/,
  /^job-boards\.greenhouse\.io$/,
  /^boards\.greenhouse\.io$/,
  /^jobs\.lever\.co$/,
];

/** Whether the extension can fill the application behind this posting link. */
export function canFillOnSite(url: string | null | undefined): boolean {
  if (!url) return false;
  try {
    const host = new URL(url).hostname.toLowerCase();
    return FILLABLE_HOSTS.some((pattern) => pattern.test(host));
  } catch {
    return false;
  }
}

/** One line a person can act on. A fill never means "submitted". */
export function fillStateLabel(fill: ApplicationFill): string {
  const step = fill.step ? ` (${fill.step})` : "";
  switch (fill.state) {
    case "requested":
      return "Waiting for the application page to open";
    case "filling":
      return `Filling the application${step}`;
    case "needs_you":
      return `Stopped: needs you${step}`;
    case "ready":
      return "Filled. Read it on the site and submit it yourself";
    case "error":
      return `Could not fill it${step}`;
    default:
      return fill.state;
  }
}

export const fillIsActive = (fill: ApplicationFill | null): boolean =>
  fill !== null && (fill.state === "requested" || fill.state === "filling");

type Standing = Pick<Job, "applied_at" | "posting_state">;

/** A job there is nothing left to do about: applied to, or its posting is gone. */
export const jobIsDone = (job: Standing): boolean =>
  Boolean(job.applied_at) || job.posting_state === "closed";

/** "Applied 15 Dec 2026", "Posting closed", or nothing. */
export function jobStandingLabel(job: Standing): string | null {
  if (job.applied_at) {
    const day = new Date(job.applied_at).toLocaleDateString(undefined, {
      day: "numeric",
      month: "short",
      year: "numeric",
    });
    return `Applied ${day}`;
  }
  return job.posting_state === "closed" ? "Posting closed" : null;
}

/** Workday turns programs away: only the browser extension can ask it. */
export function checkedFromBrowser(url: string | null | undefined): boolean {
  try {
    return new URL(url ?? "").hostname.toLowerCase().endsWith(".myworkdayjobs.com");
  } catch {
    return false;
  }
}
