import { useEffect, useState } from "react";
import { getApplicationInsights } from "../../api";
import type { ApplicationInsights, ApplicationInsightsWeek } from "../../api";

type RangeId = "30" | "90" | "all";

const RANGES: ReadonlyArray<{ id: RangeId; label: string; days?: number }> = [
  { id: "30", label: "30 days", days: 30 },
  { id: "90", label: "90 days", days: 90 },
  { id: "all", label: "All time" },
];

const FUNNEL_ROWS = [
  { key: "sent", label: "Sent" },
  { key: "heard", label: "Heard back" },
  { key: "interview", label: "Interview" },
  { key: "offer", label: "Offer" },
] as const;

function pct(part: number, whole: number): string {
  return whole === 0 ? "0%" : `${Math.round((part / whole) * 100)}%`;
}

function weekLabel(isoDate: string): string {
  const [y, m, d] = isoDate.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
  });
}

/** Round the y-axis top up to a clean step so ticks read 0 / 2 / 4. */
function niceMax(value: number): number {
  if (value <= 4) return 4;
  const step = value <= 10 ? 2 : value <= 25 ? 5 : 10;
  return Math.ceil(value / step) * step;
}

function WeekChart({ weeks }: { weeks: ApplicationInsightsWeek[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const top = niceMax(Math.max(0, ...weeks.map((w) => Math.max(w.sent, w.heard))));
  const ticks = [0, top / 2, top];
  // Label the first, last and every few weeks so labels never collide.
  const every = weeks.length > 16 ? 4 : weeks.length > 8 ? 2 : 1;

  return (
    <figure className="week-chart" aria-label="Applications sent and first replies by week">
      <div className="week-chart-legend" aria-hidden="true">
        <span><i className="week-key week-key-sent" /> Sent</span>
        <span><i className="week-key week-key-heard" /> First replies</span>
      </div>
      <div className="week-chart-plot">
        <div className="week-chart-axis" aria-hidden="true">
          {ticks
            .slice()
            .reverse()
            .map((t) => (
              <span key={t}>{t}</span>
            ))}
        </div>
        <div className="week-chart-area">
          <div className="week-chart-gridlayer" aria-hidden="true">
            {ticks.map((t) => (
              <span
                key={t}
                className="week-chart-grid"
                style={{ bottom: `${(t / top) * 100}%` }}
              />
            ))}
          </div>
          <ol className="week-chart-weeks">
            {weeks.map((w, i) => (
              <li
                key={w.week_start}
                className={hover === i ? "week week-hover" : "week"}
                tabIndex={0}
                aria-label={`Week of ${weekLabel(w.week_start)}: ${w.sent} sent, ${w.heard} first ${w.heard === 1 ? "reply" : "replies"}`}
                onPointerEnter={() => setHover(i)}
                onPointerLeave={() => setHover((h) => (h === i ? null : h))}
                onFocus={() => setHover(i)}
                onBlur={() => setHover((h) => (h === i ? null : h))}
              >
                <span className="week-bars" aria-hidden="true">
                  <span
                    className="week-bar week-bar-sent"
                    style={{ height: `${(w.sent / top) * 100}%` }}
                  />
                  <span
                    className="week-bar week-bar-heard"
                    style={{ height: `${(w.heard / top) * 100}%` }}
                  />
                </span>
                <span className="week-label" aria-hidden="true">
                  {i % every === 0 || i === weeks.length - 1
                    ? weekLabel(w.week_start)
                    : ""}
                </span>
                {hover === i ? (
                  <span className="week-tooltip" role="presentation">
                    <span className="week-tooltip-title">
                      Week of {weekLabel(w.week_start)}
                    </span>
                    <span>
                      <i className="week-key week-key-sent" /> <strong>{w.sent}</strong> sent
                    </span>
                    <span>
                      <i className="week-key week-key-heard" /> <strong>{w.heard}</strong>{" "}
                      first {w.heard === 1 ? "reply" : "replies"}
                    </span>
                  </span>
                ) : null}
              </li>
            ))}
          </ol>
        </div>
      </div>
    </figure>
  );
}

/**
 * "Progress": how far sent applications got, and the week-by-week
 * rhythm of sending and replies. One range control scopes both. Numbers come
 * from GET /applications/insights; nothing is derived here.
 */
export function DashboardInsights() {
  const [range, setRange] = useState<RangeId>("30");
  const [data, setData] = useState<ApplicationInsights | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    const days = RANGES.find((r) => r.id === range)?.days;
    getApplicationInsights(days)
      .then((result) => {
        if (cancelled) return;
        setData(result);
        setFailed(false);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [range]);

  const funnel = data?.funnel;

  return (
    <section className="dashboard-section insights" aria-labelledby="dashboard-insights">
      <div className="insights-head">
        <h3 id="dashboard-insights">Progress</h3>
        <div className="view-switch" role="group" aria-label="Range">
          {RANGES.map((r) => (
            <button
              key={r.id}
              type="button"
              className="view-switch-option"
              aria-pressed={range === r.id}
              onClick={() => setRange(r.id)}
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>

      {failed && !data ? (
        <p className="dashboard-empty">
          The numbers could not be loaded. Check that the backend is running.
        </p>
      ) : !funnel ? (
        <p className="dashboard-empty">Loading…</p>
      ) : (
        <div className={loading ? "insights-body insights-loading" : "insights-body"}>
          <div className="insights-panel">
            <h4 className="insights-panel-title">How far applications got</h4>
            {funnel.sent === 0 ? (
              <p className="insights-note">
                Nothing sent in this range. Mark an application sent and it
                shows up here.
              </p>
            ) : (
              <>
                <ul className="funnel" aria-label="Funnel">
                  {FUNNEL_ROWS.map((row) => {
                    const value = funnel[row.key];
                    return (
                      <li
                        key={row.key}
                        className="funnel-row"
                        title={`${row.label}: ${value} (${pct(value, funnel.sent)} of sent)`}
                      >
                        <span className="funnel-label">{row.label}</span>
                        <span className="funnel-track">
                          <span
                            className="funnel-bar"
                            style={{ width: `${(value / funnel.sent) * 100}%` }}
                          />
                          <span className="funnel-value">{value}</span>
                        </span>
                      </li>
                    );
                  })}
                </ul>
                <p className="insights-note">
                  {funnel.no_reply} still waiting for a reply · {funnel.rejected}{" "}
                  rejected · {funnel.withdrawn} withdrawn
                </p>
              </>
            )}
          </div>
          <div className="insights-panel">
            <h4 className="insights-panel-title">Week by week</h4>
            <WeekChart weeks={data.weeks} />
            <details className="insights-table">
              <summary>Show as a table</summary>
              <table>
                <thead>
                  <tr>
                    <th scope="col">Week of</th>
                    <th scope="col">Sent</th>
                    <th scope="col">First replies</th>
                  </tr>
                </thead>
                <tbody>
                  {data.weeks.map((w) => (
                    <tr key={w.week_start}>
                      <th scope="row">{weekLabel(w.week_start)}</th>
                      <td>{w.sent}</td>
                      <td>{w.heard}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          </div>
        </div>
      )}
    </section>
  );
}
