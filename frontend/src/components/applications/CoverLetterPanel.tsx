import { useEffect, useId, useState } from "react";
import { ApiError, downloadCoverLetter, getCoverLetter, saveCoverLetter, writeCoverLetter } from "../../api";
import type { CoverLetter } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { MAILTO_SAFE_LENGTH, mailtoHref } from "../../lib/mailDraft";

interface Fields {
  letter_markdown: string;
  email_subject: string;
  email_body: string;
}

const fieldsOf = (draft: CoverLetter): Fields => ({
  letter_markdown: draft.letter_markdown,
  email_subject: draft.email_subject,
  email_body: draft.email_body,
});

function errorCode(err: unknown): string | null {
  if (!(err instanceof ApiError)) return null;
  const detail = (err.body as { detail?: { error?: unknown } } | null)?.detail;
  return typeof detail?.error === "string" ? detail.error : null;
}

/**
 * A cover letter and covering email for one application, written from its
 * resume draft. Drafts only: the app never sends them. The user opens the
 * email in their own mail app (a mailto: link), or copies or downloads it.
 */
export function CoverLetterPanel({
  applicationId,
  hasResumeVersion,
}: {
  applicationId: string;
  hasResumeVersion: boolean;
}) {
  const id = useId();
  const [draft, setDraft] = useState<CoverLetter | null | undefined>(undefined);
  const [fields, setFields] = useState<Fields | null>(null);
  const [writing, setWriting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [askReplace, setAskReplace] = useState(false);
  const [copied, setCopied] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<"pdf" | "docx" | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getCoverLetter(applicationId)
      .then((row) => {
        if (cancelled) return;
        setDraft(row);
        setFields(fieldsOf(row));
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) setDraft(null);
        else setError(extractApiDetail(err));
      });
    return () => {
      cancelled = true;
    };
  }, [applicationId]);

  const dirty =
    draft && fields
      ? fields.letter_markdown !== draft.letter_markdown ||
        fields.email_subject !== draft.email_subject ||
        fields.email_body !== draft.email_body
      : false;

  async function write(replaceEdits: boolean) {
    setWriting(true);
    setError(null);
    setAskReplace(false);
    try {
      const row = await writeCoverLetter(applicationId, replaceEdits);
      setDraft(row);
      setFields(fieldsOf(row));
    } catch (err: unknown) {
      if (errorCode(err) === "edited") setAskReplace(true);
      else setError(extractApiDetail(err));
    } finally {
      setWriting(false);
    }
  }

  function rewrite() {
    // Unsaved typing counts as an edit too: ask before throwing it away.
    if (dirty || draft?.edited_at) setAskReplace(true);
    else void write(false);
  }

  async function save(): Promise<boolean> {
    if (!draft || !fields) return false;
    setSaving(true);
    setError(null);
    try {
      const row = await saveCoverLetter(applicationId, fields);
      setDraft(row);
      setFields(fieldsOf(row));
      return true;
    } catch (err: unknown) {
      setError(extractApiDetail(err));
      return false;
    } finally {
      setSaving(false);
    }
  }

  // The file is made from the saved letter, so changes on screen are saved first.
  async function download(kind: "pdf" | "docx") {
    if (dirty && !(await save())) return;
    setDownloading(kind);
    setError(null);
    try {
      await downloadCoverLetter(applicationId, kind);
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setDownloading(null);
    }
  }

  async function copy(label: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(label);
      window.setTimeout(() => setCopied((c) => (c === label ? null : c)), 2000);
    } catch {
      setError("Copying was blocked by the browser. Select the text and copy it instead.");
    }
  }

  const set = (key: keyof Fields, value: string) =>
    setFields((f) => (f ? { ...f, [key]: value } : f));

  // Built from what is on screen, unsaved edits included.
  const mailHref = fields ? mailtoHref(fields.email_subject, fields.email_body) : "mailto:";

  if (draft === undefined && !error) return null;

  return (
    <section className="tracking-panel cover-letter" aria-labelledby={`${id}-h`}>
      <div className="tracking-panel-head">
        <h3 id={`${id}-h`}>Cover letter and email</h3>
        {draft ? (
          <button
            type="button"
            className="ui-button ui-button-secondary ui-button-sm"
            onClick={rewrite}
            disabled={writing || !hasResumeVersion}
          >
            {writing ? "Writing…" : "Write again"}
          </button>
        ) : null}
      </div>
      <p className="cover-letter-note">
        Drafts only. Nothing here is sent: open the email in your mail app, attach your resume and
        letter, and send it yourself.
      </p>

      {!draft ? (
        <div className="cover-letter-empty">
          <button
            type="button"
            onClick={() => void write(false)}
            disabled={writing || !hasResumeVersion}
          >
            {writing ? "Writing the letter and email…" : "Write a cover letter and email"}
          </button>
          <span className="application-gating">
            {hasResumeVersion
              ? "Written from this application's resume draft and the job description. Takes up to two minutes."
              : "Pick a resume draft for this application first: the letter is written from it."}
          </span>
        </div>
      ) : null}

      {askReplace ? (
        <div className="cover-letter-confirm" role="alert">
          <span>You changed this draft. Writing a new one replaces your changes.</span>
          <button type="button" className="ui-button ui-button-sm" onClick={() => void write(true)}>
            Replace my changes
          </button>
          <button type="button" className="link-button" onClick={() => setAskReplace(false)}>
            Keep them
          </button>
        </div>
      ) : null}

      {draft && fields ? (
        <>
          {draft.dry_run ? (
            <p className="cover-letter-dry">
              Dry run: Claude Code was not called, so this text is a placeholder.
            </p>
          ) : null}
          <div className="cover-letter-part">
            <div className="cover-letter-part-head">
              <label htmlFor={`${id}-letter`}>Letter</label>
              <span className="cover-letter-tools">
                <button
                  type="button"
                  className="link-button"
                  onClick={() => void copy("letter", fields.letter_markdown)}
                >
                  {copied === "letter" ? "Copied" : "Copy"}
                </button>
                {(["pdf", "docx"] as const).map((kind) => (
                  <button
                    key={kind}
                    type="button"
                    className="link-button"
                    disabled={downloading !== null || saving}
                    onClick={() => void download(kind)}
                  >
                    {downloading === kind
                      ? "Preparing…"
                      : kind === "pdf"
                        ? "Download PDF"
                        : "Download Word"}
                  </button>
                ))}
              </span>
            </div>
            <textarea
              id={`${id}-letter`}
              className="cover-letter-text"
              rows={14}
              value={fields.letter_markdown}
              onChange={(e) => set("letter_markdown", e.target.value)}
            />
            <p className="cover-letter-hint">
              The PDF and Word files add your resume&apos;s header, today&apos;s date, the company
              and the role.
            </p>
          </div>
          <div className="cover-letter-part">
            <div className="cover-letter-part-head">
              <label htmlFor={`${id}-subject`}>Email subject</label>
              <span className="cover-letter-tools">
                <button
                  type="button"
                  className="link-button"
                  onClick={() => void copy("subject", fields.email_subject)}
                >
                  {copied === "subject" ? "Copied" : "Copy"}
                </button>
              </span>
            </div>
            <input
              id={`${id}-subject`}
              value={fields.email_subject}
              maxLength={200}
              onChange={(e) => set("email_subject", e.target.value)}
            />
          </div>
          <div className="cover-letter-part">
            <div className="cover-letter-part-head">
              <label htmlFor={`${id}-body`}>Email</label>
              <span className="cover-letter-tools">
                <a className="link-button" href={mailHref}>
                  Open in email
                </a>
                <button
                  type="button"
                  className="link-button"
                  onClick={() => void copy("email", fields.email_body)}
                >
                  {copied === "email" ? "Copied" : "Copy"}
                </button>
              </span>
            </div>
            {mailHref.length > MAILTO_SAFE_LENGTH ? (
              <p className="cover-letter-hint">
                This email is long, so some mail apps may open it cut short. If yours does, copy it
                instead.
              </p>
            ) : null}
            <textarea
              id={`${id}-body`}
              className="cover-letter-text"
              rows={6}
              value={fields.email_body}
              onChange={(e) => set("email_body", e.target.value)}
            />
          </div>
          <div className="tracking-form-actions">
            <button type="button" onClick={() => void save()} disabled={!dirty || saving}>
              {saving ? "Saving…" : "Save changes"}
            </button>
            <span className="cover-letter-meta">
              {draft.edited_at
                ? `Edited ${new Date(draft.edited_at).toLocaleString()}`
                : `Written ${new Date(draft.generated_at).toLocaleString()}`}
            </span>
          </div>
        </>
      ) : null}
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}
    </section>
  );
}
