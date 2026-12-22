import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { unmarkJobApplied } from "../api";
import {
  attachmentUrl,
  getApplyKit,
  kitFileUrl,
  markAppliedWith,
  removeEditedResume,
  removeSentResume,
  sentResumeUrl,
  setFinishOnPc,
  setSentResume,
  uploadEditedResume,
} from "../api/applyKit";
import type { ApplyKit } from "../api/applyKit";
import { CopyRow } from "../components/apply/CopyRow";
import { FormQuestions } from "../components/apply/FormQuestions";
import { contactItems, historyGroups } from "../components/apply/kitModel";
import { Button, ButtonLink, SectionCard } from "../components/ui";
import { extractApiDetail } from "../lib/api-errors";
import { jobStandingLabel } from "../lib/applicationFill";

const kindOf = (key: string) => (key.endsWith("pdf") ? "PDF" : "Word");

/**
 * Applying by hand: everything a form asks for on one screen, to save or copy.
 *
 * Made for a phone, where no extension can fill the form in. Submitting stays
 * with the applicant, on the employer's site (ADR-003); this records which
 * file went with it.
 */
export function ApplyPage() {
  const { jobId = "" } = useParams<{ jobId: string }>();
  const [kit, setKit] = useState<ApplyKit | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState("");
  const [picked, setPicked] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => setKit(await getApplyKit(jobId)), [jobId]);

  useEffect(() => {
    let cancelled = false;
    getApplyKit(jobId)
      .then((next) => !cancelled && setKit(next))
      .catch((err: unknown) => !cancelled && setError(extractApiDetail(err)));
    return () => {
      cancelled = true;
    };
  }, [jobId]);

  async function run(name: string, work: () => Promise<unknown>) {
    if (busy) return;
    setBusy(name);
    setError(null);
    try {
      await work();
      await load();
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setBusy("");
    }
  }

  if (!kit) {
    return (
      <section className="apply-page">
        <h2>Apply</h2>
        {error ? (
          <p role="alert" className="error">
            {error}
          </p>
        ) : (
          <p>Loading…</p>
        )}
      </section>
    );
  }

  const { job, sent } = kit;
  const applied = Boolean(job.applied_at);
  const standing = jobStandingLabel(job);
  // "none" is a real choice: the resume sent may be one this app never had.
  const choice =
    picked === "none" || kit.resume_files.some((f) => f.key === picked)
      ? (picked as string)
      : (kit.resume_files[0]?.key ?? "none");
  const contact = contactItems(kit);
  const history = historyGroups(kit);
  const disabled = busy ? "true" : undefined;

  const filePicker = (
    <fieldset className="apply-files-pick">
      <legend>Which file did you send?</legend>
      {kit.resume_files.map((file) => (
        <label key={file.key}>
          <input type="radio" name="sent-file" checked={choice === file.key} onChange={() => setPicked(file.key)} />
          <span>
            {kindOf(file.key)}: {file.label}
          </span>
        </label>
      ))}
      <label>
        <input type="radio" name="sent-file" checked={choice === "none"} onChange={() => setPicked("none")} />
        <span>None of these, or not sure</span>
      </label>
    </fieldset>
  );

  return (
    <section className="apply-page">
      <header className="page-header">
        <Link to={`/jobs/${job.id}`} className="apply-back">
          Back to the job
        </Link>
        <h2>{job.title}</h2>
        <p className="job-meta">
          {job.company}
          {job.location ? ` · ${job.location}` : ""}
        </p>
        {standing ? <strong className="apply-standing">{standing}</strong> : null}
      </header>

      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}

      <div className="apply-open">
        {job.external_url ? (
          <ButtonLink href={job.external_url} target="_blank" rel="noreferrer">
            Open the employer's form
          </ButtonLink>
        ) : (
          <p className="job-meta">This job has no link to its posting.</p>
        )}
        {!applied ? (
          <Button
            variant="secondary"
            aria-pressed={Boolean(job.finish_on_pc_at)}
            aria-disabled={disabled}
            onClick={() => void run("pc", () => setFinishOnPc(job.id, !job.finish_on_pc_at))}
          >
            {job.finish_on_pc_at ? "On your PC list: take it off" : "Finish on my PC"}
          </Button>
        ) : null}
      </div>

      <SectionCard title="Resume">
        {kit.resume_files.length > 0 ? (
          <ul className="apply-files">
            {kit.resume_files.map((file) => (
              <li key={file.key}>
                <a href={kitFileUrl(job.id, file.key)} download={file.name}>
                  Save {kindOf(file.key)}
                </a>
                <span>
                  {file.label} · {file.name}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p>
            There is no resume for this job yet. <Link to={`/jobs/${job.id}`}>Generate one on the job page</Link>, or
            upload your own below.
          </p>
        )}
        {kit.attachments.length > 0 ? (
          <ul className="apply-files" aria-label="Attachments">
            {kit.attachments.map((name) => (
              <li key={name}>
                <a href={attachmentUrl(job.id, name)} download={name}>
                  Save {name}
                </a>
              </li>
            ))}
          </ul>
        ) : null}
        <input
          ref={fileInput}
          type="file"
          hidden
          aria-label="Edited resume file"
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void run("upload", () => uploadEditedResume(job.id, file));
          }}
        />
        <div className="apply-edited">
          <Button variant="secondary" size="sm" aria-disabled={disabled} onClick={() => fileInput.current?.click()}>
            {busy === "upload" ? "Uploading…" : kit.edited_name ? "Replace your edited copy" : "Upload an edited copy"}
          </Button>
          {kit.edited_name ? (
            <>
              <span>{kit.edited_name}</span>
              <Button
                variant="ghost"
                size="sm"
                aria-disabled={disabled}
                onClick={() => void run("remove", () => removeEditedResume(job.id))}
              >
                Remove
              </Button>
            </>
          ) : null}
        </div>
      </SectionCard>

      {kit.warnings.length > 0 ? (
        <ul className="apply-warnings">
          {kit.warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      ) : null}

      {contact.length > 0 ? (
        <SectionCard title="Your details" description="Tap a line to copy it.">
          <ul className="copy-list">
            {contact.map((item, i) => (
              <CopyRow key={`${item.label}-${i}`} {...item} />
            ))}
          </ul>
        </SectionCard>
      ) : null}

      <FormQuestions key={job.id} jobId={job.id} initial={kit.questions} />

      {history.length > 0 ? (
        <SectionCard title="Work and education">
          {history.map((group, i) => (
            <details key={`${group.title}-${i}`} className="apply-history">
              <summary>{group.title}</summary>
              <ul className="copy-list">
                {group.items.map((item) => (
                  <CopyRow key={item.label} {...item} />
                ))}
              </ul>
            </details>
          ))}
        </SectionCard>
      ) : null}

      <SectionCard title={applied ? "What you sent" : "When you have submitted it"}>
        {applied && sent ? (
          <>
            <p>
              <a href={sentResumeUrl(job.id)} download={sent.name}>
                {sent.name}
              </a>{" "}
              ({sent.source}). This is a copy of the exact file, whatever changes later.
            </p>
            <details className="apply-history">
              <summary>That is not the file I sent</summary>
              {filePicker}
              <Button
                variant="secondary"
                aria-disabled={disabled}
                onClick={() =>
                  void run("sent", () => (choice === "none" ? removeSentResume(job.id) : setSentResume(job.id, choice)))
                }
              >
                Correct it
              </Button>
            </details>
          </>
        ) : (
          <>
            {filePicker}
            {applied ? (
              <Button
                aria-disabled={disabled || choice === "none" ? "true" : undefined}
                onClick={() => {
                  if (choice !== "none") void run("sent", () => setSentResume(job.id, choice));
                }}
              >
                Record it
              </Button>
            ) : (
              <Button
                aria-disabled={disabled}
                onClick={() => void run("applied", () => markAppliedWith(job.id, choice === "none" ? null : choice))}
              >
                {busy === "applied" ? "Saving…" : "I submitted it: mark as applied"}
              </Button>
            )}
          </>
        )}
        {applied ? (
          <Button
            variant="ghost"
            size="sm"
            aria-disabled={disabled}
            onClick={() => void run("undo", () => unmarkJobApplied(job.id))}
          >
            Not applied after all
          </Button>
        ) : null}
      </SectionCard>
    </section>
  );
}
