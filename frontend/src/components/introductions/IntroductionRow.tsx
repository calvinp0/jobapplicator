import { Link } from "react-router-dom";
import type { Introduction, IntroductionStatus } from "../../api/introductions";
import { Button } from "../ui";
import { daysSince, needsNudge, STATUS_OPTIONS } from "./introductionModel";

interface IntroductionRowProps {
  row: Introduction;
  /** Leave out what the page around the row already says. */
  hide?: "connector" | "job";
  onStatus: (row: Introduction, status: IntroductionStatus) => void;
  onDelete: (row: Introduction) => void;
}

function target(row: Introduction) {
  if (row.direct) return `works at ${row.company}`;
  if (!row.employee_name) return `who they know at ${row.company}`;
  return `${row.employee_name}${row.employee_position ? `, ${row.employee_position},` : ""} at ${row.company}`;
}

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export function IntroductionRow({ row, hide, onStatus, onDelete }: IntroductionRowProps) {
  const who = hide === "connector" ? capital(target(row)) : `${row.connector_name}: ${target(row)}`;
  return (
    <li className="intro-row">
      <div className="intro-main">
        <p className="intro-who">{who}</p>
        {hide !== "job" && row.job_id ? (
          <p className="intro-meta">
            For <Link to={`/jobs/${row.job_id}`}>{row.job_title}</Link>
          </p>
        ) : null}
        {needsNudge(row) ? (
          <p className="intro-nudge">Asked {daysSince(row.status_at)} days ago. A short reminder is fine.</p>
        ) : null}
      </div>
      <div className="intro-actions">
        <select
          aria-label={`Status of ${row.connector_name}, ${row.company}`}
          value={row.status}
          onChange={(e) => onStatus(row, e.target.value as IntroductionStatus)}
        >
          {STATUS_OPTIONS.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </select>
        <Button variant="ghost" size="sm" aria-label={`Remove ${row.connector_name}, ${row.company}`} onClick={() => onDelete(row)}>
          Remove
        </Button>
      </div>
    </li>
  );
}
