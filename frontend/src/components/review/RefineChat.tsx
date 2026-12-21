import { useCallback, useEffect, useId, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  getRun,
  listResumeVersions,
  listRevisionFeedbacks,
  submitRevisionFeedback,
} from "../../api";
import type {
  ClaudeRun,
  ResumeVersion,
  RevisionFeedback,
  RevisionFeedbackCreate,
} from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { usePollWhile } from "../jobs/usePollWhile";

const COMMON_ASKS: ReadonlyArray<{ key: string; label: string }> = [
  { key: "shorten", label: "Shorten" },
  { key: "reorder_sections", label: "Reorder sections" },
  { key: "emphasize_x_over_y", label: "Emphasize X over Y" },
];

const POLL_MS = 4000;

type Reply =
  | { kind: "ready"; version: ResumeVersion }
  | { kind: "writing" }
  | { kind: "replaced" }
  | { kind: "failed"; message: string | null };

/** What came of one request: the draft it produced, or how its run is doing. */
function replyFor(
  feedback: RevisionFeedback,
  versionsByRun: Map<string, ResumeVersion>,
  runs: Record<string, ClaudeRun>,
): Reply {
  const runId = feedback.followup_claude_run_id;
  const version = runId ? versionsByRun.get(runId) : undefined;
  if (version) return { kind: "ready", version };
  if (feedback.status === "superseded") return { kind: "replaced" };
  const run = runId ? runs[runId] : undefined;
  if (!runId || run?.status === "failed") {
    return { kind: "failed", message: run?.error_message ?? null };
  }
  // Imported yet no draft on record: the run ended without one. Calling it
  // writing would poll forever.
  if (run?.status === "imported") {
    return { kind: "failed", message: "the run finished without a new draft" };
  }
  return { kind: "writing" };
}

function when(value: string): string {
  return new Date(value).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

/**
 * Refine a draft by asking for changes, as a conversation. Each request is
 * revision feedback (ADR-008): the server starts a follow-up run at once, and
 * its reply here is the new draft, or how that run is doing. Requests and
 * replies for every draft of the job are shown, oldest first.
 */
export function RefineChat({
  versionId,
  jobId,
  approved,
}: {
  versionId: string;
  jobId: string;
  approved: boolean;
}) {
  const headingId = useId();
  const [feedbacks, setFeedbacks] = useState<RevisionFeedback[]>([]);
  const [versions, setVersions] = useState<ResumeVersion[]>([]);
  const [runs, setRuns] = useState<Record<string, ClaudeRun>>({});
  const [message, setMessage] = useState("");
  const [flags, setFlags] = useState<Record<string, boolean>>({});
  const [pageTarget, setPageTarget] = useState<"" | "1" | "2">("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const versionsByRun = new Map(
    versions
      .filter((v) => v.claude_run_id)
      .map((v) => [v.claude_run_id as string, v]),
  );
  const pending = feedbacks.filter(
    (f) => replyFor(f, versionsByRun, runs).kind === "writing",
  );

  const refresh = useCallback(async () => {
    const [jobFeedback, allVersions] = await Promise.all([
      listRevisionFeedbacks(jobId),
      listResumeVersions(),
    ]);
    const mine = jobFeedback
      .filter((f) => f.job_id === jobId)
      .sort((a, b) => a.created_at.localeCompare(b.created_at));
    const jobVersions = allVersions.filter((v) => v.job_id === jobId);
    const done = new Set(jobVersions.map((v) => v.claude_run_id));
    // Only runs without a draft yet need a look: they are writing or failed.
    const open = mine
      .map((f) => f.followup_claude_run_id)
      .filter((id): id is string => !!id && !done.has(id));
    const fetched = await Promise.all(open.map((id) => getRun(id).catch(() => null)));
    setFeedbacks(mine);
    setVersions(jobVersions);
    setRuns((prev) => {
      const next = { ...prev };
      for (const run of fetched) if (run) next[run.id] = run;
      return next;
    });
  }, [jobId]);

  useEffect(() => {
    void refresh().catch(() => {
      // The thread is a convenience: the composer still works without it.
    });
  }, [refresh]);

  usePollWhile({
    active: pending.length > 0,
    key: jobId,
    intervalMs: POLL_MS,
    tick: refresh,
  });

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = message.trim();
    if (!text) return;
    setSending(true);
    setError(null);
    const active = Object.keys(flags).filter((k) => flags[k]);
    const body: RevisionFeedbackCreate = { feedback_markdown: text };
    if (active.length > 0) {
      body.structured_flags = Object.fromEntries(active.map((k) => [k, true]));
    }
    if (pageTarget) body.page_target = pageTarget === "1" ? 1 : 2;
    try {
      const created = await submitRevisionFeedback(versionId, body);
      setFeedbacks((prev) => [...prev.filter((f) => f.id !== created.id), created]);
      setMessage("");
      setFlags({});
      setPageTarget("");
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setSending(false);
    }
  }

  const draftNumber = (id: string) =>
    versions.find((v) => v.id === id)?.version_number;

  return (
    <section className="refine-chat" aria-labelledby={headingId}>
      <h3 id={headingId}>Refine this draft</h3>
      {feedbacks.length === 0 ? (
        <p className="refine-empty">
          Ask for a change in your own words. Each request writes a new draft
          from this one, using only your own files.
        </p>
      ) : (
        <ol className="refine-thread" aria-label="Refine conversation">
          {feedbacks.map((f) => {
            const reply = replyFor(f, versionsByRun, runs);
            const fromDraft = draftNumber(f.source_resume_version_id);
            return (
              <li key={f.id} className="refine-turn">
                <div className="refine-ask">
                  <p className="refine-meta">
                    {f.origin === "quality_gate" ? "Automatic check" : "You"}
                    {fromDraft ? `, on draft v${fromDraft}` : ""} ·{" "}
                    {when(f.created_at)}
                  </p>
                  <p className="refine-text">{f.feedback_markdown}</p>
                </div>
                <div
                  className={`refine-reply refine-reply-${reply.kind}`}
                  aria-live={reply.kind === "writing" ? "polite" : undefined}
                >
                  {reply.kind === "ready" ? (
                    <p>
                      Draft v{reply.version.version_number} is ready.{" "}
                      {reply.version.id === versionId ? (
                        <span className="refine-here">You are on it.</span>
                      ) : (
                        <Link to={`/resume-versions/${reply.version.id}`}>
                          Open draft v{reply.version.version_number}
                        </Link>
                      )}
                    </p>
                  ) : reply.kind === "replaced" ? (
                    <p>A newer request replaced this one.</p>
                  ) : reply.kind === "writing" ? (
                    <p>
                      <span className="tailoring-spinner" aria-hidden="true" />{" "}
                      Writing a revised draft…
                    </p>
                  ) : (
                    <p>
                      That revision did not finish
                      {reply.message
                        ? `: ${reply.message.replace(/[.!?]?\s*$/, ".")}`
                        : "."}{" "}
                      Ask again to retry.
                    </p>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}

      {approved ? (
        <p className="refine-empty">
          This draft is approved. Open a newer draft to keep refining.
        </p>
      ) : (
        <form className="refine-composer" onSubmit={send}>
          <label className="refine-label" htmlFor={`${headingId}-msg`}>
            What should change?
          </label>
          <textarea
            id={`${headingId}-msg`}
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            rows={3}
            placeholder="Shorten the summary and move the Kubernetes work up."
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.currentTarget.form?.requestSubmit();
              }
            }}
          />
          <div className="refine-composer-row">
            <fieldset className="refine-asks">
              <legend className="visually-hidden">Common asks (optional)</legend>
              {COMMON_ASKS.map((ask) => (
                <label key={ask.key} className="refine-ask-chip">
                  <input
                    type="checkbox"
                    checked={!!flags[ask.key]}
                    onChange={(e) =>
                      setFlags((prev) => ({ ...prev, [ask.key]: e.target.checked }))
                    }
                  />
                  <span>{ask.label}</span>
                </label>
              ))}
            </fieldset>
            <label className="refine-pages">
              <span>Page limit</span>
              <select
                value={pageTarget}
                onChange={(e) => setPageTarget(e.target.value as "" | "1" | "2")}
              >
                <option value="">Same as this draft</option>
                <option value="1">One page</option>
                <option value="2">Two pages</option>
              </select>
            </label>
            <button type="submit" disabled={sending || message.trim().length === 0}>
              {sending ? "Sending…" : "Send"}
            </button>
          </div>
          <p className="refine-hint">
            The new draft is generated on the server once you send. You can
            leave the page; it will appear here and on the job page when it is
            ready.
          </p>
        </form>
      )}
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}
    </section>
  );
}
