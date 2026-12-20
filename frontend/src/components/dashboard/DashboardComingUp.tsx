import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { listUpcoming } from "../../api";
import type { UpcomingItem } from "../../api";
import { formatWhen } from "../../lib/localTime";

const WINDOW_DAYS = 14;

/** Midnight-to-midnight day difference in the reader's zone. */
function daysAway(iso: string, now: Date): number {
  const d = new Date(iso);
  const a = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const b = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  return Math.round((b.getTime() - a.getTime()) / 86_400_000);
}

function dayLabel(item: UpcomingItem, now: Date): string {
  const n = daysAway(item.when, now);
  if (item.kind === "offer_deadline") {
    if (n < 0) return "Reply was due";
    if (n === 0) return "Reply today";
    return n === 1 ? "Reply tomorrow" : `Reply in ${n} days`;
  }
  if (n <= 0) return "Today";
  return n === 1 ? "Tomorrow" : `In ${n} days`;
}

/**
 * Interviews and offer reply-by dates in the next two weeks. Shows nothing
 * when there are none, so the dashboard stays quiet until it matters.
 */
export function DashboardComingUp() {
  const [items, setItems] = useState<UpcomingItem[]>([]);

  useEffect(() => {
    let cancelled = false;
    listUpcoming(WINDOW_DAYS)
      .then((rows) => !cancelled && setItems(rows))
      .catch(() => {
        // Optional section: a failed load leaves it hidden.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (items.length === 0) return null;
  const now = new Date();

  return (
    <section className="dashboard-section" aria-labelledby="dashboard-coming-up">
      <h3 id="dashboard-coming-up">Coming up</h3>
      <ol className="coming-up">
        {items.map((item) => (
          <li
            key={`${item.kind}-${item.application_id}-${item.when}`}
            className={`coming-up-item coming-up-${item.kind}`}
          >
            <span className="coming-up-day">{dayLabel(item, now)}</span>
            <span className="coming-up-what">
              <Link to={`/applications/${item.application_id}`}>{item.title}</Link>
              <span className="coming-up-job">
                {item.job_title}
                {item.company ? ` · ${item.company}` : ""}
              </span>
            </span>
            {item.kind === "interview" ? (
              <span className="coming-up-time">{formatWhen(item.when)}</span>
            ) : null}
          </li>
        ))}
      </ol>
    </section>
  );
}
