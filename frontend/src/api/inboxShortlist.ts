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

export interface InboxShortlist {
  waiting: number;
  /** Postings the title screen kept that have no current score. */
  to_score: number;
  /** How many of those one press scores. */
  next_batch: number;
  scored: number;
  /** Scored, with the verdict "skip". */
  skipped: number;
  best: (ShortlistPosting & { fit: JobFit })[];
  set_aside: (ShortlistPosting & { reason: string })[];
}

export function getInboxShortlist(): Promise<InboxShortlist> {
  return apiRequest("/inbox-shortlist");
}

/** Scores the next postings in the background, likeliest first. */
export function scoreInboxNext(): Promise<FitBatchStatus> {
  return apiRequest("/inbox-shortlist/score", { method: "POST" });
}
