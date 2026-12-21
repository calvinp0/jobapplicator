import { useEffect, useId, useState } from "react";
import { getResumeLength, setResumeLength } from "../../api";
import type { ResumePages } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";

const CHOICES: ReadonlyArray<{ pages: ResumePages; label: string }> = [
  { pages: 1, label: "One page" },
  { pages: 2, label: "Two pages" },
];

/**
 * The page limit a new draft gets. A job's writing brief can still choose
 * the other one, and a revision can change it.
 */
export function ResumeLengthCard() {
  const id = useId();
  const [pages, setPages] = useState<ResumePages | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");

  useEffect(() => {
    let cancelled = false;
    getResumeLength()
      .then((v) => {
        if (!cancelled) setPages(v.default_pages);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(extractApiDetail(err));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function choose(next: ResumePages) {
    if (busy || next === pages) return;
    setBusy(true);
    setError(null);
    setStatus("");
    try {
      const saved = await setResumeLength(next);
      setPages(saved.default_pages);
      setStatus(
        saved.default_pages === 1
          ? "New drafts aim for one page."
          : "New drafts may use two pages.",
      );
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="settings-card" data-testid="resume-length-card">
      <header className="settings-card-header">
        <h3 id={`${id}-title`}>Resume length</h3>
      </header>
      <p className="settings-helper">
        The page limit for new drafts. Israeli tech recruiters expect one page
        below senior level; two pages suit research roles where papers and
        teaching matter. Choose the other limit for a single job in its writing
        brief, or for a revision in the refine box.
      </p>
      <div className="view-switch" role="radiogroup" aria-labelledby={`${id}-title`}>
        {CHOICES.map((c) => (
          <button
            key={c.pages}
            type="button"
            role="radio"
            aria-checked={pages === c.pages}
            aria-disabled={busy || pages === null ? "true" : undefined}
            className="view-switch-option"
            onClick={() => void choose(c.pages)}
          >
            {c.label}
          </button>
        ))}
      </div>
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}
      <p role="status" className="settings-success">
        {status}
      </p>
    </section>
  );
}
