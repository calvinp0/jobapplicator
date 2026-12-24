/** The best of the postings waiting in Discover's To review list. */
import { apiRequest } from "./client";
import type { FitBatchStatus } from "./companyRoles";
import type { JobFit } from "./types";

export interface ShortlistPosting {
  id: string;
  title: string;
  company: string | null;
  location: string | null;
  url: string | null;
}

/** Scores of waiting postings, by posting id. */
export type InboxScores = Record<string, { score: number; verdict: string }>;

export interface InboxShortlist {
  waiting: number;
  /** Postings the title screen kept that have no current score. */
  to_score: number;
  /** Their ids, likeliest first. */
  pending: string[];
  /** How many of those one press scores. */
  next_batch: number;
  scored: number;
  /** Scored, with the verdict "skip". */
  skipped: number;
  scores: InboxScores;
  /** Worth applying to, best first; more than the page shows, for filtering. */
  best: (ShortlistPosting & { fit: JobFit })[];
  set_aside: (ShortlistPosting & { reason: string })[];
}

export function getInboxShortlist(): Promise<InboxShortlist> {
  return apiRequest("/inbox-shortlist");
}

/**
 * Scores postings in the background, likeliest first: the next few, or
 * `everything` left; `only` keeps to the ones the filters show.
 */
export function scoreInboxNext(body: { only?: string[]; everything?: boolean } = {}): Promise<FitBatchStatus> {
  return apiRequest("/inbox-shortlist/score", { method: "POST", body });
}
