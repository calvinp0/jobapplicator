import { useEffect, useId, useMemo, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { listApplications, listJobs } from "../api";
import type { Application, Job } from "../api";
import { stageBucket, stageBucketLabel } from "../lib/applicationStages";
import { Icon } from "./icons";

export interface JumpPage {
  to: string;
  label: string;
}

interface JumpEntry {
  key: string;
  section: "Pages" | "Jobs" | "Applications";
  title: string;
  detail: string;
  to: string;
  haystack: string;
}

const PER_SECTION = 6;

function buildEntries(
  pages: readonly JumpPage[],
  jobs: Job[],
  applications: Application[],
): JumpEntry[] {
  const jobsById = new Map(jobs.map((j) => [j.id, j]));
  const entries: JumpEntry[] = pages.map((p) => ({
    key: `page:${p.to}`,
    section: "Pages",
    title: p.label,
    detail: "",
    to: p.to,
    haystack: p.label.toLowerCase(),
  }));
  for (const job of jobs) {
    entries.push({
      key: `job:${job.id}`,
      section: "Jobs",
      title: `${job.company} · ${job.title}`,
      detail: job.location ?? "",
      to: `/jobs/${job.id}`,
      haystack: `${job.company} ${job.title} ${job.location ?? ""}`.toLowerCase(),
    });
  }
  for (const app of applications) {
    const job = jobsById.get(app.job_id);
    const bucket = stageBucket(app);
    const name = job ? `${job.company} · ${job.title}` : "Application";
    entries.push({
      key: `app:${app.id}`,
      section: "Applications",
      title: name,
      detail: bucket ? stageBucketLabel(bucket) : app.timeline_stage,
      to: `/applications/${app.id}`,
      haystack: `${name} ${bucket ?? ""}`.toLowerCase(),
    });
  }
  return entries;
}

/** Every whitespace-separated term must appear somewhere in the entry. */
function matches(entry: JumpEntry, terms: string[]): boolean {
  return terms.every((t) => entry.haystack.includes(t));
}

interface JumpPaletteProps {
  pages: readonly JumpPage[];
  onClose: () => void;
}

/**
 * Ctrl/Cmd K palette: type to jump to a page, a job or an application.
 * Jobs and applications load when the palette opens, so it always reflects
 * the current list without the shell polling for them.
 */
export function JumpPalette({ pages, onClose }: JumpPaletteProps) {
  const navigate = useNavigate();
  const listId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [applications, setApplications] = useState<Application[]>([]);
  const [loadFailed, setLoadFailed] = useState(false);

  useEffect(() => {
    inputRef.current?.focus();
    let cancelled = false;
    Promise.all([listJobs(), listApplications()])
      .then(([js, apps]) => {
        if (cancelled) return;
        setJobs(js);
        setApplications(apps);
      })
      .catch(() => {
        if (!cancelled) setLoadFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const results = useMemo(() => {
    const all = buildEntries(pages, jobs, applications);
    const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
    const shown: JumpEntry[] = [];
    for (const section of ["Pages", "Jobs", "Applications"] as const) {
      const inSection = all.filter(
        (e) => e.section === section && matches(e, terms),
      );
      // With no query, list pages only: jobs and applications appear as
      // soon as the user types.
      if (!terms.length && section !== "Pages") continue;
      shown.push(...inSection.slice(0, PER_SECTION));
    }
    return shown;
  }, [pages, jobs, applications, query]);

  useEffect(() => {
    setActive(0);
  }, [query]);

  function go(entry: JumpEntry | undefined) {
    if (!entry) return;
    onClose();
    navigate(entry.to);
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      onClose();
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((i) => Math.min(i + 1, results.length - 1));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (event.key === "Enter") {
      event.preventDefault();
      go(results[active]);
    }
  }

  let lastSection: string | null = null;
  const activeId = results[active] ? `${listId}-${active}` : undefined;

  return (
    <div
      className="jump-overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="jump-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="Find"
        onKeyDown={onKeyDown}
      >
        <div className="jump-input-row">
          <Icon name="search" />
          <input
            ref={inputRef}
            className="jump-input"
            type="text"
            role="combobox"
            aria-expanded="true"
            aria-controls={listId}
            aria-activedescendant={activeId}
            aria-label="Find a page, job or application"
            placeholder="Find a page, job or application"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <span className="kbd">Esc</span>
        </div>
        <ul className="jump-results" id={listId} role="listbox">
          {results.map((entry, i) => {
            const header =
              entry.section !== lastSection ? (
                <li
                  key={`h:${entry.section}`}
                  className="jump-section-label"
                  role="presentation"
                >
                  {entry.section}
                </li>
              ) : null;
            lastSection = entry.section;
            return [
              header,
              <li
                key={entry.key}
                id={`${listId}-${i}`}
                role="option"
                aria-selected={i === active}
                className={
                  i === active ? "jump-item jump-item-active" : "jump-item"
                }
                onMouseMove={() => setActive(i)}
                onClick={() => go(entry)}
              >
                <span className="jump-item-title">{entry.title}</span>
                {entry.detail ? (
                  <span className="jump-item-detail">{entry.detail}</span>
                ) : null}
              </li>,
            ];
          })}
        </ul>
        {results.length === 0 ? (
          <p className="jump-empty">
            Nothing matches “{query}”. Try a company name or a role.
          </p>
        ) : null}
        {loadFailed ? (
          <p className="jump-empty">
            Jobs and applications could not be loaded. Pages still work.
          </p>
        ) : null}
        <div className="jump-footer" aria-hidden="true">
          <span>
            <span className="kbd">↑</span> <span className="kbd">↓</span> move
          </span>
          <span>
            <span className="kbd">Enter</span> open
          </span>
        </div>
      </div>
    </div>
  );
}
