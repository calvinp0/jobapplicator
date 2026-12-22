import { useEffect, useRef, useState } from "react";
import type { DragEvent } from "react";
import { Link } from "react-router-dom";
import type { Application, Job } from "../../api";
import { usePhone } from "../../lib/phone";
import { parseTimestamp } from "../../lib/workflow";
import { buildApplicationRowActions } from "../../lib/applicationActions";
import {
  QUIET_AFTER_DAYS,
  STAGE_BUCKETS,
  stageBucket,
  type StageBucketId,
} from "../../lib/applicationStages";
import {
  BOARD_MOVES,
  canMove,
  moveForColumn,
  type BoardMove,
} from "../../lib/boardMoves";

const DAY_MS = 24 * 60 * 60 * 1000;

function daysSince(value: string | null | undefined, now: number): number | null {
  const d = parseTimestamp(value ?? null);
  if (!d) return null;
  return Math.max(0, Math.floor((now - d.getTime()) / DAY_MS));
}

function ageText(days: number | null, verb: string): string {
  if (days === null) return "";
  if (days === 0) return `${verb} today`;
  if (days === 1) return `${verb} yesterday`;
  return `${verb} ${days} days ago`;
}

interface CardInfo {
  quietDays: number | null;
  age: string;
  next: { label: string; href: string };
}

function describeCard(app: Application, now: number): CardInfo {
  const bucket = stageBucket(app);
  const primary = buildApplicationRowActions(app).primary;
  if (bucket === "sent") {
    const lastNews = daysSince(app.last_email_at ?? app.submitted_at, now);
    if (lastNews !== null && lastNews > QUIET_AFTER_DAYS) {
      return {
        quietDays: lastNews,
        age: `No news for ${lastNews} days`,
        next: { label: "Follow up", href: `/applications/${app.id}` },
      };
    }
    return {
      quietDays: null,
      age: ageText(daysSince(app.submitted_at, now), "Sent"),
      next: { label: primary.label, href: primary.href },
    };
  }
  return {
    quietDays: null,
    age: ageText(daysSince(app.updated_at, now), "Updated"),
    next: { label: primary.label, href: primary.href },
  };
}

interface ApplicationBoardProps {
  applications: Application[];
  jobsById: Map<string, Job>;
  pendingId: string | null;
  onMove: (app: Application, move: BoardMove) => void;
  /** Jobs still being prepared, for the Draft column's pointer to Jobs. */
  preparingCount: number;
}

/**
 * Applications as columns by stage. Drag a card to the stage it reached, or
 * use its "Move to" menu (the keyboard path). Columns match the sidebar's
 * stage counts. A phone shows one stage at a time.
 */
export function ApplicationBoard({
  applications,
  jobsById,
  pendingId,
  onMove,
  preparingCount,
}: ApplicationBoardProps) {
  const [dragging, setDragging] = useState<Application | null>(null);
  const [overColumn, setOverColumn] = useState<StageBucketId | null>(null);
  const now = Date.now();
  const phone = usePhone();
  const [pickedStage, setPickedStage] = useState<StageBucketId | null>(null);
  const countIn = (id: StageBucketId) =>
    applications.filter((a) => stageBucket(a) === id).length;
  // Until a stage is picked: the furthest open one that has anything in it.
  const phoneStage =
    pickedStage ??
    [...STAGE_BUCKETS].reverse().find((b) => b.id !== "closed" && countIn(b.id) > 0)
      ?.id ??
    "draft";

  // Bring the shown stage into the row without moving the page.
  const stageRow = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const row = stageRow.current;
    const shown = row?.querySelector<HTMLElement>('[aria-pressed="true"]');
    if (row && shown) {
      row.scrollLeft =
        shown.offsetLeft - row.offsetLeft - (row.clientWidth - shown.offsetWidth) / 2;
    }
  }, [phone, phoneStage]);

  function dropMove(column: StageBucketId): BoardMove | null {
    if (!dragging) return null;
    const move = moveForColumn(column);
    return move && canMove(dragging, move) ? move : null;
  }

  function onDragOver(event: DragEvent, column: StageBucketId) {
    if (!dropMove(column)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    if (overColumn !== column) setOverColumn(column);
  }

  function onDrop(event: DragEvent, column: StageBucketId) {
    event.preventDefault();
    const move = dropMove(column);
    if (dragging && move) onMove(dragging, move);
    setDragging(null);
    setOverColumn(null);
  }

  return (
    <>
    {phone ? (
      <div ref={stageRow} className="board-stages" role="group" aria-label="Stage">
        {STAGE_BUCKETS.map((bucket) => (
          <button
            key={bucket.id}
            type="button"
            className="board-stage"
            aria-pressed={bucket.id === phoneStage}
            onClick={() => setPickedStage(bucket.id)}
          >
            <span className={`stage-dot stage-dot-${bucket.id}`} aria-hidden="true" />
            {bucket.label}
            <span className="board-column-count">{countIn(bucket.id)}</span>
          </button>
        ))}
      </div>
    ) : null}
    <div className="board" data-testid="application-board">
      {STAGE_BUCKETS.filter((b) => !phone || b.id === phoneStage).map((bucket) => {
        const cards = applications.filter((a) => stageBucket(a) === bucket.id);
        const droppable = dragging !== null && dropMove(bucket.id) !== null;
        const classes = ["board-column"];
        if (droppable) classes.push("board-column-droppable");
        if (overColumn === bucket.id && droppable) classes.push("board-column-over");
        return (
          <section
            key={bucket.id}
            className={classes.join(" ")}
            aria-labelledby={`board-col-${bucket.id}`}
            onDragOver={(e) => onDragOver(e, bucket.id)}
            onDragLeave={() => setOverColumn((c) => (c === bucket.id ? null : c))}
            onDrop={(e) => onDrop(e, bucket.id)}
          >
            <header className="board-column-header">
              <span className={`stage-dot stage-dot-${bucket.id}`} aria-hidden="true" />
              <h3 id={`board-col-${bucket.id}`} className="board-column-title">
                {bucket.label}
              </h3>
              <span className="board-column-count">{cards.length}</span>
            </header>
            <ul className="board-cards">
              {cards.map((app) => {
                const job = jobsById.get(app.job_id);
                const info = describeCard(app, now);
                const moves = BOARD_MOVES.filter((m) => canMove(app, m));
                const busy = pendingId === app.id;
                return (
                  <li
                    key={app.id}
                    className={
                      dragging?.id === app.id ? "board-card board-card-dragging" : "board-card"
                    }
                    draggable={moves.length > 0 && !busy}
                    onDragStart={(e) => {
                      e.dataTransfer.effectAllowed = "move";
                      e.dataTransfer.setData("text/plain", app.id);
                      setDragging(app);
                    }}
                    onDragEnd={() => {
                      setDragging(null);
                      setOverColumn(null);
                    }}
                    aria-busy={busy || undefined}
                  >
                    <Link to={`/applications/${app.id}`} className="board-card-title">
                      {job?.title ?? "Application"}
                    </Link>
                    <p className="board-card-company">{job?.company ?? "Unknown company"}</p>
                    {info.age ? (
                      <p
                        className={
                          info.quietDays !== null
                            ? "board-card-age board-card-quiet"
                            : "board-card-age"
                        }
                      >
                        {info.age}
                      </p>
                    ) : null}
                    <div className="board-card-actions">
                      <Link
                        to={info.next.href}
                        className="ui-button ui-button-sm ui-button-secondary"
                      >
                        {info.next.label}
                      </Link>
                      {moves.length > 0 ? (
                        <select
                          className="board-card-move"
                          aria-label={`Move ${job?.title ?? "application"} to`}
                          value=""
                          disabled={busy}
                          onChange={(e) => {
                            const move = moves.find((m) => m.id === e.target.value);
                            if (move) onMove(app, move);
                          }}
                        >
                          <option value="" disabled>
                            Move to…
                          </option>
                          {moves.map((m) => (
                            <option key={m.id} value={m.id}>
                              {m.label}
                            </option>
                          ))}
                        </select>
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ul>
            {cards.length === 0 ? (
              <p className="board-column-empty">
                {bucket.id === "draft" && preparingCount > 0 ? (
                  <>
                    {preparingCount} {preparingCount === 1 ? "job is" : "jobs are"} being
                    prepared in <Link to="/jobs">Jobs</Link>. Mark one applied and it
                    lands in Sent.
                  </>
                ) : droppable ? (
                  "Drop here"
                ) : (
                  "Nothing here"
                )}
              </p>
            ) : null}
          </section>
        );
      })}
    </div>
    </>
  );
}
