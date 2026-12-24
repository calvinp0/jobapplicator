import { useCallback, useEffect, useRef, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import { Link } from "react-router-dom";
import { confirmCapture, dismissCapture } from "../../api";
import type { JobCapture } from "../../api";
import { getFitBatch, stopFitBatch } from "../../api/companyRoles";
import type { FitBatchStatus } from "../../api/companyRoles";
import { getInboxShortlist, scoreInboxNext } from "../../api/inboxShortlist";
import type { InboxScores, InboxShortlist as Shortlist } from "../../api/inboxShortlist";
import { extractApiDetail } from "../../lib/api-errors";
import { Dealbreakers, Reasons, RequirementChecklist } from "../jobs/JobFitCard";
import { Button } from "../ui";
import { DiscoverSection } from "./DiscoverSection";
import { preferredGaps, requiredGaps, VERDICT_WORDS } from "./referralModel";

const POLL_MS = 3000;
/** Rows shown at a time. */
const SHOWN = 10;

function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

/** "about 10 to 20 minutes" for this many postings, one after another. */
function scoringTime(postings: number) {
  if (postings <= 90) return `about ${Math.ceil(postings / 2)} to ${postings} minutes`;
  return `about ${Math.round(postings / 120)} to ${Math.round(postings / 60)} hours`;
}

interface InboxShortlistProps {
  /** How many postings the list below shows; a change reloads the shortlist. */
  waiting: number;
  setCaptures: Dispatch<SetStateAction<JobCapture[] | null>>;
  /** The postings the page's filters show; unset while none are on. */
  only?: ReadonlySet<string>;
  /** Told the scores whenever they are read, for the list below. */
  onScores?: (scores: InboxScores) => void;
}

/**
 * The postings waiting for review that fit best. A title screen sets aside
 * plain mismatches, and each press scores the next likeliest ones.
 */
export function InboxShortlist({ waiting, setCaptures, only, onScores }: InboxShortlistProps) {
  const [list, setList] = useState<Shortlist | null>(null);
  const [batch, setBatch] = useState<FitBatchStatus | null>(null);
  const [asking, setAsking] = useState(false);
  const [pending, setPending] = useState<string | null>(null);
  const [status, setStatus] = useState<{ text: string; jobId?: string }>({ text: "" });
  const [error, setError] = useState<string | null>(null);
  const settled = useRef<number | null>(null);
  const request = useRef(0);
  const headingRef = useRef<HTMLHeadingElement>(null);

  const load = useCallback(async () => {
    const mine = ++request.current;
    try {
      const next = await getInboxShortlist();
      if (mine === request.current) {
        setList(next);
        onScores?.(next.scores);
      }
    } catch (err: unknown) {
      if (mine === request.current) setError(extractApiDetail(err));
    }
  }, [onScores]);

  useEffect(() => {
    void load();
  }, [load, waiting]);

  useEffect(() => {
    let cancelled = false;
    getFitBatch()
      .then((b) => {
        if (!cancelled) setBatch(b);
      })
      .catch(() => {
        // Scoring can still be started; its answer carries the status.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const running = batch?.running ?? false;
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => {
      getFitBatch()
        .then((next) => {
          setBatch(next);
          const now = next.done + next.failed.length;
          if (settled.current !== now || !next.running) {
            settled.current = now;
            void load();
          }
        })
        .catch(() => {
          // The next tick tries again.
        });
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [running, load]);

  const pendingIds = (list?.pending ?? []).filter((id) => !only || only.has(id));
  const nextCount = Math.min(list?.next_batch ?? 0, pendingIds.length);

  async function score(everything = false) {
    if (asking || running) return;
    if (
      everything &&
      !window.confirm(
        `Score all ${pendingIds.length} postings? At 30 to 60 seconds each this takes ${scoringTime(pendingIds.length)} and uses your AI plan's limit. You can stop it at any time, and scores already made are kept.`,
      )
    ) {
      return;
    }
    setAsking(true);
    setError(null);
    setStatus({ text: "" });
    try {
      const next = await scoreInboxNext({
        ...(only ? { only: pendingIds } : {}),
        ...(everything ? { everything } : {}),
      });
      settled.current = next.done + next.failed.length;
      setBatch(next);
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setAsking(false);
    }
  }

  async function stop() {
    try {
      setBatch(await stopFitBatch());
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    }
  }

  async function decide(id: string, title: string, action: "confirm" | "dismiss") {
    if (pending) return;
    setPending(id);
    setError(null);
    try {
      if (action === "confirm") {
        const job = await confirmCapture(id);
        setStatus({ text: `Added ${title} to Jobs.`, jobId: job.id });
      } else {
        await dismissCapture(id);
        setStatus({ text: `Dismissed ${title}.` });
      }
      setList((prev) => prev && { ...prev, best: prev.best.filter((p) => p.id !== id) });
      // The list below drops it too, which reloads this one.
      setCaptures((prev) => prev && prev.filter((c) => c.id !== id));
      headingRef.current?.focus();
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setPending(null);
    }
  }

  // Nothing waiting: the list below says so.
  if (list === null ? !error : list.waiting === 0 && !status.text) return null;
  const best = (list?.best ?? []).filter((posting) => !only || only.has(posting.id)).slice(0, SHOWN);
  const failed = running ? [] : (batch?.failed ?? []).filter((f) => f.kind === "capture");

  return (
    <DiscoverSection
      ref={headingRef}
      title="Best fits"
      description="The waiting postings that fit you best. Titles that plainly do not fit are set aside, and the rest are scored against your files, likeliest first."
    >
      {list ? (
        <div className="referral-bar">
          <p className="referral-counts">
            {plural(list.waiting, "posting")} waiting · {list.scored} scored
            {list.skipped ? ` (${list.skipped} not worth applying to)` : ""} · {list.to_score} to score ·{" "}
            {list.set_aside.length} set aside by title
          </p>
          <div className="referral-actions">
            {running ? (
              <Button variant="secondary" onClick={() => void stop()}>
                Stop after this one
              </Button>
            ) : pendingIds.length > 0 ? (
              <>
                <Button onClick={() => void score()} aria-disabled={asking ? "true" : undefined}>
                  {`Score the next ${nextCount}`}
                </Button>
                {pendingIds.length > nextCount ? (
                  <Button variant="secondary" onClick={() => void score(true)} aria-disabled={asking ? "true" : undefined}>
                    {`Score all ${pendingIds.length}${only ? " shown" : ""}`}
                  </Button>
                ) : null}
              </>
            ) : null}
          </div>
        </div>
      ) : null}

      <p role="status" className="discover-status">
        {running && batch
          ? `Scoring ${Math.min(batch.done + batch.failed.length + 1, batch.total)} of ${batch.total}${
              batch.current ? `: ${batch.current.title}` : ""
            }… You can leave this page.`
          : status.text}
        {!running && status.jobId ? (
          <>
            {" "}
            <Link to={`/jobs/${status.jobId}`}>Open job</Link>
          </>
        ) : null}
      </p>
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}
      {!running && batch?.halted ? (
        <p className="muted">Scoring stopped after three failures in a row. The rest are still waiting for a score.</p>
      ) : null}
      {failed.length ? (
        <details className="referral-failed">
          <summary>{plural(failed.length, "posting")} could not be scored</summary>
          <ul>
            {failed.map((f) => (
              <li key={f.id}>
                {f.title}: {f.error}
              </li>
            ))}
          </ul>
        </details>
      ) : null}

      {list && best.length === 0 ? (
        <p className="muted">
          {list.best.length
            ? "No scored posting worth applying to matches these filters."
            : list.scored
            ? "None of the postings scored so far is worth applying to."
            : "Nothing scored yet."}
        </p>
      ) : null}
      {list && best.length > 0 ? (
        <ol className="referral-list">
          {best.map((posting) => {
            const { fit } = posting;
            const required = requiredGaps(posting);
            const preferred = preferredGaps(posting);
            const gaps = required.length + preferred.length;
            const label = [posting.title, posting.company].filter(Boolean).join(" at ");
            return (
              <li key={posting.id} className="referral-item">
                <div
                  className={`referral-score referral-score-${fit.verdict}`}
                  role="img"
                  aria-label={`Fit ${fit.score} of 100`}
                >
                  {fit.score}
                </div>
                <div className="referral-main">
                  <p className="referral-title">
                    {posting.url ? (
                      <a href={posting.url} target="_blank" rel="noreferrer">
                        {posting.title}
                      </a>
                    ) : (
                      posting.title
                    )}
                  </p>
                  <p className="referral-meta">
                    {[VERDICT_WORDS[fit.verdict] ?? fit.verdict, posting.company, posting.location]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                  <p className="referral-gaps">
                    {required.length
                      ? `Missing required: ${required.map((r) => r.skill).join(", ")}`
                      : "Meets every required item"}
                    {preferred.length
                      ? ` · Missing preferred: ${preferred.map((r) => r.skill).join(", ")}`
                      : ""}
                  </p>
                  {fit.reasons[0] ? <p className="referral-reason">{fit.reasons[0]}</p> : null}
                  <details className="referral-details">
                    <summary>{gaps ? `See ${plural(gaps, "gap")} and matches` : "Every requirement"}</summary>
                    <div className="referral-details-body">
                      <Dealbreakers fit={fit} />
                      <RequirementChecklist fit={fit} />
                      <Reasons reasons={fit.reasons} />
                    </div>
                  </details>
                </div>
                <div className="referral-item-actions">
                  <Button
                    size="sm"
                    aria-label={`Add ${label} to Jobs`}
                    aria-disabled={pending ? "true" : undefined}
                    onClick={() => void decide(posting.id, label, "confirm")}
                  >
                    Add to Jobs
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    aria-label={`Dismiss ${label} from best fits`}
                    aria-disabled={pending ? "true" : undefined}
                    onClick={() => void decide(posting.id, label, "dismiss")}
                  >
                    Dismiss
                  </Button>
                </div>
              </li>
            );
          })}
        </ol>
      ) : null}

      {list && list.set_aside.length > 0 ? (
        <details className="referral-aside">
          <summary>Set aside by title ({list.set_aside.length})</summary>
          <p className="muted">These stay in the full list below, where you can still confirm one.</p>
          <ul className="referral-plain">
            {list.set_aside.map((posting) => (
              <li key={posting.id}>
                {posting.title}
                <span className="muted">
                  {" "}
                  · {[posting.company, posting.reason].filter(Boolean).join(" · ")}
                </span>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </DiscoverSection>
  );
}
