import { Link } from "react-router-dom";
import type { Job } from "../../api";
import { jobIsDone } from "../../lib/applicationFill";

/** Applications started on a phone and left for the computer, oldest first. */
export function DashboardFinishOnPc({ jobs }: { jobs: Job[] }) {
  const waiting = jobs
    .filter((job) => job.finish_on_pc_at && !jobIsDone(job))
    .sort((a, b) => String(a.finish_on_pc_at).localeCompare(String(b.finish_on_pc_at)));
  if (waiting.length === 0) return null;
  return (
    <section className="dashboard-section" aria-labelledby="dashboard-finish">
      <h3 id="dashboard-finish">Finish on your PC</h3>
      <ul className="run-list">
        {waiting.map((job) => (
          <li key={job.id} className="run-list-item">
            <Link to={`/jobs/${job.id}/apply`}>
              <strong>{`${job.title}, ${job.company}`}</strong>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
