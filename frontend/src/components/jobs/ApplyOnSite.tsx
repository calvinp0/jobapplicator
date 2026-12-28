import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  checkJobPosting,
  launchApplicationFill,
  listApplicationFills,
  markJobApplied,
  markJobPostingGone,
  markJobPostingOpen,
  unmarkJobApplied,
} from "../../api";
import type { ApplicationFill, Job } from "../../api";
import { isLinkedIn } from "../../lib/postingCheck";
import { extractApiDetail } from "../../lib/api-errors";
import {
  canFillOnSite,
  fillIsActive,
  fillStateLabel,
  jobStandingLabel,
} from "../../lib/applicationFill";
import { usePhone } from "../../lib/phone";
import { Button } from "../ui/Button";

const POLL_MS = 3000;

interface Props {
  job: Job;
  /** The job as the server now has it, after a check or an applied mark. */
  onJobChange: (job: Job) => void;
}

/**
 * Applying to a job: fill its form on the employer's site, and record that
 * it was applied to.
 *
 * The app cannot type into the employer's page. It records that a fill is
 * wanted and opens the posting; the extension starts there by itself and
 * reports back, and this shows how far it got. Submitting stays with the
 * applicant, on the site, which is why "applied" is theirs to mark.
 */
export function ApplyOnSite({ job, onJobChange }: Props) {
  const [fill, setFill] = useState<ApplicationFill | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const jobId = job.id;
  const phone = usePhone();

  const refresh = useCallback(async () => {
    try {
      setFill((await listApplicationFills(jobId))[0] ?? null);
    } catch {
      // The state line is extra: a failed refresh leaves the last one shown.
    }
  }, [jobId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const active = fillIsActive(fill);
  useEffect(() => {
    if (!active) return undefined;
    const timer = window.setInterval(() => void refresh(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [active, refresh]);

  const run = async (work: () => Promise<void>, fallback: string) => {
    setError(null);
    setBusy(true);
    try {
      await work();
    } catch (err) {
      setError(extractApiDetail(err) || fallback);
    } finally {
      setBusy(false);
    }
  };

  const apply = () => {
    // Opened at once, while the click still counts: a tab opened after the
    // requests return is blocked as a pop-up.
    const tab = window.open("about:blank", "_blank");
    return run(async () => {
      try {
        // Ask the site first, so a posting that is gone is not opened.
        const checked = await checkJobPosting(jobId).catch(() => null);
        if (checked) onJobChange(checked);
        if (checked?.posting_state === "closed") {
          tab?.close();
          return;
        }
        const launched = await launchApplicationFill(jobId);
        setFill(launched);
        if (tab && launched.url) tab.location.href = launched.url;
        else if (!tab) setError("The browser blocked the new tab. Allow pop-ups for this page and try again.");
      } catch (err) {
        tab?.close();
        throw err;
      }
    }, "The fill could not be started.");
  };

  const applied = Boolean(job.applied_at);
  const closed = job.posting_state === "closed";
  const standing = jobStandingLabel(job);
  // A phone has no extension to fill the form in.
  const fillable = canFillOnSite(job.external_url) && !phone;
  const disabled = busy ? "true" : undefined;

  let line = "";
  if (applied) line = "";
  else if (closed) line = job.posting_note || "The site no longer has this posting.";
  else if (fill) line = fillStateLabel(fill) + (fill.detail && fill.state !== "ready" ? `: ${fill.detail}` : "");
  else if (fillable) line = "Opens the posting and fills the form up to the review. You submit it.";

  return (
    <div className="apply-on-site" data-testid="apply-on-site">
      {standing ? <strong className="apply-standing">{standing}</strong> : null}
      {!closed || applied ? (
        <Link
          to={`/jobs/${jobId}/apply`}
          className={`ui-button ui-button-sm ui-button-${phone && !applied ? "primary" : "secondary"}`}
        >
          {applied ? "What you sent" : phone ? "Apply" : "Apply by hand"}
        </Link>
      ) : null}
      {fillable && !applied && !closed ? (
        <Button variant="primary" size="sm" onClick={apply} aria-disabled={disabled}>
          {fill ? "Fill the application again" : "Apply: fill the application"}
        </Button>
      ) : null}
      {applied ? (
        <Button
          variant="secondary"
          size="sm"
          aria-disabled={disabled}
          onClick={() => run(async () => onJobChange(await unmarkJobApplied(jobId)), "Could not undo it.")}
        >
          Not applied after all
        </Button>
      ) : (
        <Button
          variant="secondary"
          size="sm"
          aria-disabled={disabled}
          onClick={() => run(async () => onJobChange(await markJobApplied(jobId)), "Could not mark it.")}
        >
          {fill?.state === "ready" ? "I submitted it: mark as applied" : "Mark as applied"}
        </Button>
      )}
      {!closed && !applied ? (
        <Button
          variant="secondary"
          size="sm"
          aria-disabled={disabled}
          onClick={() => run(async () => onJobChange(await markJobPostingGone(jobId)), "Could not mark it.")}
        >
          The posting is gone
        </Button>
      ) : null}
      {closed && !applied && !isLinkedIn(job.external_url) ? (
        <Button
          variant="secondary"
          size="sm"
          aria-disabled={disabled}
          onClick={() => run(async () => onJobChange(await checkJobPosting(jobId)), "Could not check it.")}
        >
          Check again
        </Button>
      ) : null}
      {closed && !applied ? (
        <Button
          variant="secondary"
          size="sm"
          aria-disabled={disabled}
          onClick={() => run(async () => onJobChange(await markJobPostingOpen(jobId)), "Could not mark it.")}
        >
          It is still open
        </Button>
      ) : null}
      {line ? (
        <p className="job-meta" role="status">
          {line}
        </p>
      ) : null}
      {error ? (
        <p className="job-meta error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
