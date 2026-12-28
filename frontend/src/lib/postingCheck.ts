import type { Job } from "../api";
import { checkedFromBrowser } from "./applicationFill";

/** A Workday answer older than this is asked again (the server's BROWSER_ANSWER_LASTS). */
export const WORKDAY_STALE_MS = 3 * 24 * 60 * 60 * 1000;

export const isLinkedIn = (url: string | null | undefined): boolean => {
  try {
    const host = new URL(url ?? "").hostname.toLowerCase();
    return host === "linkedin.com" || host.endsWith(".linkedin.com");
  } catch {
    return false;
  }
};

type Row = Pick<Job, "external_url" | "applied_at" | "posting_state" | "posting_checked_at">;

/** Open Workday jobs, not applied to, whose answer from the browser is missing or old. */
export function workdayToAsk(rows: Row[], now: number = Date.now()): Row[] {
  return rows.filter((row) => {
    if (row.applied_at || row.posting_state === "closed" || !checkedFromBrowser(row.external_url)) return false;
    if (row.posting_state !== "open") return true;
    const at = row.posting_checked_at ? Date.parse(row.posting_checked_at) : NaN;
    return Number.isNaN(at) || now - at > WORKDAY_STALE_MS;
  });
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/**
 * What a check of every posting found, read from what is stored for each job
 * (the server's answers and the extension's alike), so a Workday job the
 * extension already asked about counts like any other.
 */
export function summarizePostingCheck(
  rows: Row[],
  {
    now = Date.now(),
    workdayHint = "Workday answers only your browser: install or reload the extension, and this button checks them too.",
  }: { now?: number; workdayHint?: string } = {},
): string {
  const open = rows.filter((row) => !row.applied_at);
  // A LinkedIn job the applicant marked as gone counts with the others.
  const unasked = (row: Row) => isLinkedIn(row.external_url) && row.posting_state !== "closed";
  const linkedIn = open.filter(unasked);
  const rest = open.filter((row) => !unasked(row));
  // An older Workday answer still counts; the extension refreshes it.
  const stale = workdayToAsk(rest, now);
  const staleSet = new Set(stale);
  const up = rest.filter((row) => row.posting_state === "open").length;
  const gone = rest.filter((row) => row.posting_state === "closed").length;
  const unreachable = rest.filter(
    (row) => !staleSet.has(row) && row.posting_state !== "open" && row.posting_state !== "closed",
  ).length;

  const parts = [`${count(up, "posting is", "postings are")} still open and ${gone} gone.`];
  if (unreachable) {
    parts.push(`${count(unreachable, "site", "sites")} did not answer: try again later.`);
  }
  if (stale.length) {
    parts.push(
      `${count(stale.length, "Workday job has", "Workday jobs have")} no answer from the last 3 days. ${workdayHint}`,
    );
  }
  if (linkedIn.length) {
    parts.push(
      `${count(linkedIn.length, "LinkedIn job is", "LinkedIn jobs are")} never checked, because the app does not contact LinkedIn. Open the posting to see.`,
    );
  }
  return parts.join(" ");
}
