import {
  markApplicationInterview,
  markApplicationOffer,
  markApplicationRejected,
  markApplicationResponse,
  markApplicationWithdrawn,
  submitApplication,
  undoApplicationMove,
  unmarkJobApplied,
} from "../api";
import type { Application } from "../api";
import { stageBucket, type StageBucketId } from "./applicationStages";

/**
 * A status change the user can make from the board, by dragging a card or
 * from the card's "Move to" menu. Every move records something the user did
 * or heard elsewhere; none sends anything (ADR-003).
 */
export interface BoardMove {
  id: "sent" | "heard" | "interview" | "offer" | "rejected" | "withdrawn";
  label: string;
  /** The column a card lands in after the move. */
  target: StageBucketId;
  run: (applicationId: string) => Promise<Application>;
  /**
   * Take the move back, given the application as it was before the move.
   * Sent is undone through the job's un-mark (it also clears when it was
   * sent); every other move through ``undo-move``.
   */
  undo: (before: Application) => Promise<unknown>;
}

const undoMark = (before: Application) => undoApplicationMove(before.id);

export const BOARD_MOVES: readonly BoardMove[] = [
  {
    id: "sent",
    label: "Sent",
    target: "sent",
    run: (id) => submitApplication(id),
    undo: (before) => unmarkJobApplied(before.job_id),
  },
  { id: "heard", label: "Heard back", target: "heard", run: (id) => markApplicationResponse(id), undo: undoMark },
  { id: "interview", label: "Interview", target: "interview", run: (id) => markApplicationInterview(id), undo: undoMark },
  { id: "offer", label: "Offer", target: "offer", run: (id) => markApplicationOffer(id), undo: undoMark },
  { id: "rejected", label: "Rejected", target: "closed", run: (id) => markApplicationRejected(id), undo: undoMark },
  { id: "withdrawn", label: "Withdrawn", target: "closed", run: (id) => markApplicationWithdrawn(id), undo: undoMark },
];

const ORDER: Record<StageBucketId, number> = {
  draft: 0,
  sent: 1,
  heard: 2,
  interview: 3,
  offer: 4,
  closed: 5,
};

/**
 * Whether ``app`` may make ``move``.
 *
 * - Nothing moves back to Draft, and only a draft can be marked Sent: the
 *   submit endpoint would otherwise overwrite when it was sent.
 * - A draft can be withdrawn but not rejected (nobody saw it).
 * - After sending, a card can jump forward any number of stages (a reply can
 *   be an interview invitation) but not backward, so the record of how far it
 *   got stays honest.
 * - A closed card stays closed.
 */
export function canMove(app: Application, move: BoardMove): boolean {
  const from = stageBucket(app);
  if (from === null || from === "closed") return false;
  if (app.status === (move.id === "heard" ? "response_received" : move.id)) {
    return false;
  }
  if (from === "draft") return move.id === "sent" || move.id === "withdrawn";
  if (move.id === "sent") return false;
  if (move.target === "closed") return true;
  return ORDER[move.target] > ORDER[from];
}

/** The move a drop on ``column`` stands for: Closed means rejected. */
export function moveForColumn(column: StageBucketId): BoardMove | null {
  if (column === "draft") return null;
  if (column === "closed") return BOARD_MOVES.find((m) => m.id === "rejected")!;
  return BOARD_MOVES.find((m) => m.target === column) ?? null;
}
