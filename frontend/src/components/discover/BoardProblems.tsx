import type { DiscoverySource } from "../../api";
import { StatusBadge } from "../ui";
import { boardProblems, plural, providerLabel } from "./discoverModel";

/** The switched-on boards whose last reading failed: which, the code, and what to do. */
export function BoardProblems({
  sources,
  busy,
  onShowBoards,
}: {
  sources: DiscoverySource[] | null;
  /** A search is on: its boards are not all read yet. */
  busy: boolean;
  onShowBoards: () => void;
}) {
  const { failed, waiting } = boardProblems(sources ?? []);
  if (busy || (failed.length === 0 && waiting.length === 0)) return null;
  return (
    <section className="board-problems" aria-label="Boards with errors">
      {failed.length ? (
        <>
          <h3>{plural(failed.length, "board")} with errors</h3>
          <ul>
            {failed.map(({ source, code, hint }) => (
              <li key={source.id}>
                <StatusBadge variant="failed">{code ? `HTTP ${code}` : "Error"}</StatusBadge>
                <div>
                  <strong>{source.company_name}</strong>{" "}
                  <span className="muted">{providerLabel(source.provider)}</span>
                  <p>{source.last_error}</p>
                  {hint ? <p className="muted">{hint}</p> : null}
                </div>
              </li>
            ))}
          </ul>
          <button type="button" className="link-button" onClick={onShowBoards}>
            Pause or remove boards
          </button>
        </>
      ) : null}
      {waiting.length ? (
        <p className="muted">
          Not read yet by the browser extension: {waiting.map((s) => s.company_name).join(", ")}. Press Find new
          jobs and keep this tab open.
        </p>
      ) : null}
    </section>
  );
}
