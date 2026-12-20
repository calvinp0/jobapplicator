import type { Application } from "../api";

/**
 * A sent application with no news for more than this many whole days is
 * "quiet": the board suggests a follow-up and the dashboard counts it.
 */
export const QUIET_AFTER_DAYS = 7;

/**
 * Pipeline buckets the sidebar counts and the Applications page filters by.
 *
 * Each bucket groups the server-computed ``timeline_stage`` values
 * (docs/contracts/application_status.md, ADR-010). The frontend never
 * re-derives a stage: it only groups the one the server sent, so a count in
 * the sidebar always equals the rows the linked list shows.
 */
export type StageBucketId =
  | "draft"
  | "sent"
  | "heard"
  | "interview"
  | "offer"
  | "closed";

export interface StageBucket {
  id: StageBucketId;
  label: string;
  stages: readonly string[];
}

export const STAGE_BUCKETS: readonly StageBucket[] = [
  { id: "draft", label: "Draft", stages: ["draft"] },
  { id: "sent", label: "Sent", stages: ["sent", "confirmation_received"] },
  { id: "heard", label: "Heard back", stages: ["response_received"] },
  { id: "interview", label: "Interview", stages: ["interview"] },
  { id: "offer", label: "Offer", stages: ["offer"] },
  { id: "closed", label: "Closed", stages: ["rejected", "withdrawn"] },
];

const BUCKET_BY_STAGE = new Map<string, StageBucketId>(
  STAGE_BUCKETS.flatMap((b) => b.stages.map((s) => [s, b.id] as const)),
);

export function isStageBucketId(value: string | null): value is StageBucketId {
  return STAGE_BUCKETS.some((b) => b.id === value);
}

export function stageBucket(app: Pick<Application, "timeline_stage">): StageBucketId | null {
  return BUCKET_BY_STAGE.get(app.timeline_stage) ?? null;
}

export function stageBucketLabel(id: StageBucketId): string {
  return STAGE_BUCKETS.find((b) => b.id === id)?.label ?? id;
}

export function countByStageBucket(
  apps: ReadonlyArray<Pick<Application, "timeline_stage">>,
): Record<StageBucketId, number> {
  const counts: Record<StageBucketId, number> = {
    draft: 0,
    sent: 0,
    heard: 0,
    interview: 0,
    offer: 0,
    closed: 0,
  };
  for (const app of apps) {
    const bucket = stageBucket(app);
    if (bucket) counts[bucket] += 1;
  }
  return counts;
}
