import { useEffect, useMemo, useRef, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import { Link } from "react-router-dom";
import { confirmCapture, dismissCapture } from "../../api";
import type { JobCapture } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { parseTimestamp } from "../../lib/workflow";
import type { InboxShortlist } from "../../api/inboxShortlist";
import { distanceNote, kmBetween, useHomeTown } from "../../lib/distance";
import { sortByScore } from "../../lib/listFilters";
import type { ListSort } from "../../lib/listFilters";
import { verdictLabel } from "../jobs/fitModel";
import { Button, EmptyState } from "../ui";
import { PostingFit } from "./PostingFit";
import { DiscoverSection } from "./DiscoverSection";
import {
  discoveredInbox,
  formatWhen,
  hasDescription,
  jobLabel,
  postingUrl,
  sourceLabel,
} from "./discoverModel";

interface InboxSectionProps {
  captures: JobCapture[] | null;
  loadError: string | null;
  /** Whether any board is on the watchlist; null while that is unknown. */
  hasSources: boolean | null;
  onRetry: () => void;
  setCaptures: Dispatch<SetStateAction<JobCapture[] | null>>;
  sort?: ListSort;
  /** Where the scores and their details come from; null until read. */
  shortlist?: Pick<InboxShortlist, "scores" | "best"> | null;
  /** Show each scored posting's gaps in its row. */
  showFit?: boolean;
  /** Set while the page's filters are on. */
  keep?: (capture: JobCapture) => boolean;
}

const NO_SCORES: InboxShortlist["scores"] = {};

type ActionKind = "primary" | "dismiss";

interface Status {
  text: string;
  jobId?: string;
}

export function InboxSection({
  captures,
  loadError,
  hasSources,
  onRetry,
  setCaptures,
  sort = "newest",
  shortlist = null,
  showFit = false,
  keep,
}: InboxSectionProps) {
  const home = useHomeTown();
  const scores = shortlist?.scores ?? NO_SCORES;
  const details = useMemo(
    () => new Map((showFit ? (shortlist?.best ?? []) : []).map((p) => [p.id, p.fit])),
    [shortlist, showFit],
  );
  const items = useMemo(
    () =>
      sortByScore(
        (captures ? discoveredInbox(captures) : []).filter((c) => !keep || keep(c)),
        (c) => (sort === "near" ? kmBetween(home, c.location) : scores[c.id]?.score),
        sort,
      ),
    [captures, home, keep, scores, sort],
  );
  const gone = useMemo(
    () => (captures ?? []).filter((c) => c.gone_at && !c.user_confirmed && !c.dismissed_at),
    [captures],
  );
  const [status, setStatus] = useState<Status>({ text: "" });
  const [rowErrors, setRowErrors] = useState<Record<string, string>>({});
  const [pendingIds, setPendingIds] = useState<ReadonlySet<string>>(new Set());

  const headingRef = useRef<HTMLHeadingElement>(null);
  const actionRefs = useRef(new Map<string, HTMLElement>());
  const pendingFocus = useRef<{ id: string | null; kind: ActionKind } | null>(
    null,
  );

  // The rows as last rendered, so the focus neighbour of a removed row comes
  // from the current list rather than the one a click started with.
  const latestItems = useRef(items);

  // Focus moves after the re-render that dropped the row, to the same action
  // in the next row, else the previous row, else the first row left, else the
  // section heading.
  useEffect(() => {
    latestItems.current = items;
    const target = pendingFocus.current;
    if (!target) return;
    pendingFocus.current = null;
    // Leave focus alone when the user has moved it while the request ran.
    if (document.activeElement && document.activeElement !== document.body) {
      return;
    }
    const candidates = [target.id, items[0]?.id];
    for (const id of candidates) {
      if (!id) continue;
      const el =
        actionRefs.current.get(`${id}:${target.kind}`) ??
        actionRefs.current.get(`${id}:dismiss`);
      if (el) {
        el.focus();
        return;
      }
    }
    headingRef.current?.focus();
  }, [items]);

  function register(id: string, kind: ActionKind) {
    return (el: HTMLElement | null) => {
      const key = `${id}:${kind}`;
      if (el) actionRefs.current.set(key, el);
      else actionRefs.current.delete(key);
    };
  }

  function setPending(id: string, pending: boolean) {
    setPendingIds((prev) => {
      const next = new Set(prev);
      if (pending) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  function setRowError(id: string, message: string | null) {
    setRowErrors((prev) => {
      const next = { ...prev };
      if (message) next[id] = message;
      else delete next[id];
      return next;
    });
  }

  function removeRow(id: string, kind: ActionKind) {
    const list = latestItems.current;
    const index = list.findIndex((c) => c.id === id);
    const neighbour = list[index + 1] ?? list[index - 1] ?? null;
    // A row that is already gone has no focus to hand over.
    if (index !== -1) {
      pendingFocus.current = { id: neighbour ? neighbour.id : null, kind };
    }
    setCaptures((prev) => (prev ? prev.filter((c) => c.id !== id) : prev));
  }

  async function handleConfirm(capture: JobCapture) {
    if (pendingIds.has(capture.id)) return;
    setPending(capture.id, true);
    setRowError(capture.id, null);
    setStatus({ text: "" });
    try {
      // No payload: the capture already holds the stored fields.
      const job = await confirmCapture(capture.id);
      removeRow(capture.id, "primary");
      setStatus({
        text: `Added ${jobLabel(capture)} to Jobs.`,
        jobId: job.id,
      });
    } catch (err: unknown) {
      setRowError(capture.id, extractApiDetail(err));
    } finally {
      setPending(capture.id, false);
    }
  }

  async function handleDismiss(capture: JobCapture) {
    if (pendingIds.has(capture.id)) return;
    setPending(capture.id, true);
    setRowError(capture.id, null);
    setStatus({ text: "" });
    try {
      await dismissCapture(capture.id);
      removeRow(capture.id, "dismiss");
      setStatus({ text: `Dismissed ${jobLabel(capture)}.` });
    } catch (err: unknown) {
      setRowError(capture.id, extractApiDetail(err));
    } finally {
      setPending(capture.id, false);
    }
  }

  return (
    <DiscoverSection
      ref={headingRef}
      title="Jobs to review"
      description="Postings found on your boards, in job-alert emails or imported. Nothing becomes a job until you confirm it."
    >
      <p role="status" className="discover-status">
        {status.text}
        {status.jobId ? (
          <>
            {" "}
            <Link to={`/jobs/${status.jobId}`}>Open job</Link>
          </>
        ) : null}
      </p>

      {loadError ? (
        <div>
          <p role="alert" className="error">
            {loadError}
          </p>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              headingRef.current?.focus();
              onRetry();
            }}
          >
            Reload jobs to review
          </Button>
        </div>
      ) : captures === null ? (
        <p>Loading jobs…</p>
      ) : items.length === 0 && keep ? (
        <EmptyState variant="inline" title="No postings match these filters." />
      ) : items.length === 0 ? (
        hasSources === false ? (
          <EmptyState
            variant="inline"
            title="Nothing to review yet."
            description="Add a company board and choose Find new jobs, or choose Check job-alert emails."
          />
        ) : hasSources === null ? (
          <EmptyState variant="inline" title="No new jobs to review." />
        ) : (
          <EmptyState
            variant="inline"
            title="No new jobs to review."
            description="Choose Find new jobs to check your boards, or Check job-alert emails."
          />
        )
      ) : (
        <ul className="discover-list">
          {items.map((capture) => {
            const label = jobLabel(capture);
            const url = postingUrl(capture);
            const pending = pendingIds.has(capture.id);
            const found = capture.captured_at ?? capture.created_at;
            const foundAt = parseTimestamp(found);
            const rowError = rowErrors[capture.id];
            const describable = hasDescription(capture);
            const fit = scores[capture.id];
            const detail = details.get(capture.id);
            return (
              <li key={capture.id} className="discover-row">
                {fit ? (
                  <div
                    className={`referral-score referral-score-${fit.verdict}`}
                    role="img"
                    aria-label={`Fit ${fit.score} of 100`}
                  >
                    {fit.score}
                  </div>
                ) : (
                  <div className="referral-score discover-score-none" role="img" aria-label="Not scored">
                    –
                  </div>
                )}
                <div className="discover-row-main">
                  <p className="discover-row-title">
                    <strong>{capture.title?.trim() || "Untitled job"}</strong>
                  </p>
                  <p className="discover-row-meta">
                    {fit ? `${verdictLabel(fit.verdict)} · ` : ""}
                    {capture.company?.trim() || "Company not given"} ·{" "}
                    {capture.location?.trim() || "Location not given"}
                    {distanceNote(home, capture.location)}
                  </p>
                  <p className="discover-row-meta">
                    <span className="visually-hidden">Source: </span>
                    <span className="discover-source-tag">
                      {sourceLabel(capture.capture_method)}
                    </span>
                  </p>
                  {detail ? <PostingFit fit={detail} /> : null}
                  {foundAt ? (
                    <p className="discover-row-meta">
                      Found{" "}
                      <time dateTime={foundAt.toISOString()}>
                        {formatWhen(foundAt)}
                      </time>
                    </p>
                  ) : null}
                  {url ? (
                    <p className="discover-row-meta">
                      <a href={url} target="_blank" rel="noopener noreferrer">
                        {describable ? "View posting" : "Open posting"}
                        <span className="visually-hidden">
                          {" "}
                          for {label} (opens in a new tab)
                        </span>
                        <span aria-hidden="true"> ↗</span>
                      </a>
                    </p>
                  ) : null}
                  {describable ? null : (
                    <p className="muted discover-hint">
                      This posting came without a description, so it needs a
                      description before it can be added to Jobs. Capture the
                      posting page with the browser extension to fill it in, or
                      add a description by hand.
                    </p>
                  )}
                  {rowError ? (
                    <p role="alert" className="error">
                      {rowError}{" "}
                      <Link
                        to={`/captures/${capture.id}`}
                        aria-label={`Review ${label}`}
                      >
                        Review
                      </Link>
                    </p>
                  ) : null}
                </div>
                <div className="discover-row-actions">
                  {describable ? (
                    <Button
                      ref={register(capture.id, "primary")}
                      aria-label={`Confirm ${label}`}
                      aria-disabled={pending ? "true" : undefined}
                      onClick={() => void handleConfirm(capture)}
                    >
                      Confirm
                    </Button>
                  ) : (
                    <Link
                      ref={register(capture.id, "primary")}
                      className="ui-button ui-button-primary"
                      to={`/captures/${capture.id}`}
                      aria-label={`Add a description and confirm ${label}`}
                    >
                      Add a description
                    </Link>
                  )}
                  <Button
                    ref={register(capture.id, "dismiss")}
                    variant="secondary"
                    aria-label={`Dismiss ${label}`}
                    aria-disabled={pending ? "true" : undefined}
                    onClick={() => void handleDismiss(capture)}
                  >
                    Dismiss
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {gone.length ? (
        <details className="referral-aside">
          <summary>No longer on their boards ({gone.length})</summary>
          <p className="muted">Taken off the list because the company stopped listing them. One that comes back returns to the list.</p>
          <ul className="referral-plain">
            {gone.map((capture) => (
              <li key={capture.id}>
                {capture.title?.trim() || "Untitled job"}
                <span className="muted">{` · ${capture.company?.trim() || "Company not given"}`}</span>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </DiscoverSection>
  );
}
