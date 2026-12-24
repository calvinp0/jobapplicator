import { useEffect, useRef, useState } from "react";
import { createDiscoverySource } from "../../api";
import type { DiscoverySource } from "../../api";
import { findBoard, listUnwatchedCompanies } from "../../api/unwatched";
import type { FoundBoard, UnwatchedCompany } from "../../api/unwatched";
import { extractApiDetail } from "../../lib/api-errors";
import { Button } from "../ui";
import { DiscoverSection } from "./DiscoverSection";
import { plural, providerLabel } from "./discoverModel";

const AT_FIRST = 5;

/** Companies that turned up in alerts and searches but have no board here. */
export function UnwatchedCompanies({ onAdded }: { onAdded: (source: DiscoverySource) => void }) {
  const [rows, setRows] = useState<UnwatchedCompany[]>([]);
  const [all, setAll] = useState(false);
  const [found, setFound] = useState<Record<string, FoundBoard[]>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    listUnwatchedCompanies()
      .then((next) => {
        if (mounted.current && Array.isArray(next)) setRows(next);
      })
      .catch(() => {
        // Only a suggestion: the boards below work without it.
      });
    return () => {
      mounted.current = false;
    };
  }, []);

  async function act(company: string, work: () => Promise<void>) {
    if (busy) return;
    setBusy(company);
    setError(null);
    setStatus("");
    try {
      await work();
    } catch (err: unknown) {
      if (mounted.current) setError(extractApiDetail(err));
    } finally {
      if (mounted.current) setBusy(null);
    }
  }

  const look = (company: string) =>
    act(company, async () => {
      const boards = await findBoard(company);
      if (mounted.current) setFound((prev) => ({ ...prev, [company]: boards }));
    });

  const add = (company: string, board: FoundBoard) =>
    act(company, async () => {
      const source = await createDiscoverySource({
        provider: board.provider,
        board_token: board.board_token,
        company_name: company,
      });
      onAdded(source);
      if (!mounted.current) return;
      setRows((prev) => prev.filter((r) => r.company !== company));
      setStatus(`Added ${company}. Its jobs come with the next search.`);
    });

  if (!rows.length && !status) return null;
  const shown = all ? rows : rows.slice(0, AT_FIRST);
  return (
    <DiscoverSection
      title="Companies you do not follow yet"
      description="They turned up in your LinkedIn alerts, searches or saved jobs. Add a company's board to see all its jobs."
    >
      <p role="status" className="discover-status">
        {status}
      </p>
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}
      <ul className="discover-list" aria-label="Companies you do not follow yet">
        {shown.map((row) => (
          <li key={row.company} className="discover-row">
            <div className="discover-row-main">
              <p className="discover-row-title">
                <strong>{row.company}</strong>
              </p>
              <p className="discover-row-meta">
                {plural(row.jobs, "job")} seen{row.example ? `, such as ${row.example}` : ""}
              </p>
              {found[row.company]?.map((board) => (
                <div key={`${board.provider}:${board.board_token}`}>
                  <p className="discover-row-meta">
                    {providerLabel(board.provider)}: {plural(board.jobs, "job")}, {board.in_your_places} in your places.
                    Check that this is the same company: {board.examples.join("; ")}
                  </p>
                  <Button size="sm" disabled={busy !== null} onClick={() => void add(row.company, board)}>
                    Add board
                  </Button>
                </div>
              ))}
              {found[row.company]?.length === 0 ? (
                <p className="discover-row-meta">
                  No board under this name on Greenhouse, Lever or Ashby.{" "}
                  <a
                    href={`https://www.google.com/search?${new URLSearchParams({ q: `${row.company} careers Israel` })}`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Find its careers page
                  </a>{" "}
                  and paste the address below.
                </p>
              ) : null}
            </div>
            {found[row.company] ? null : (
              <div className="discover-row-actions">
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={busy !== null}
                  aria-label={`Find the board of ${row.company}`}
                  onClick={() => void look(row.company)}
                >
                  {busy === row.company ? "Looking…" : "Find its board"}
                </Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      {rows.length > shown.length ? (
        <button type="button" className="link-button" onClick={() => setAll(true)}>
          Show all {rows.length}
        </button>
      ) : null}
    </DiscoverSection>
  );
}
