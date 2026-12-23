import { useEffect, useId, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { captureJobByHand } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { Button } from "../ui";

/** Short enough that it cannot be a whole posting: probably a pasted title. */
const SHORT_DESCRIPTION = 200;

/**
 * Add a job without the browser extension, which a phone does not have. The
 * server files it as a capture that is complete, so it becomes a job at once,
 * or answers with the job already there for the same posting.
 */
export function AddJobForm({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const ids = useId();
  const linkRef = useRef<HTMLInputElement>(null);
  const [link, setLink] = useState("");
  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  const [location, setLocation] = useState("");
  const [description, setDescription] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    linkRef.current?.focus();
  }, []);

  const length = description.trim().length;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving) return;
    if (!title.trim() || !company.trim() || !length) {
      setError("Fill in the job title, the company and the description.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const saved = await captureJobByHand({
        external_url: link.trim(),
        title: title.trim(),
        company: company.trim(),
        location: location.trim() || null,
        description_text: description.trim(),
      });
      if (saved.job_id) navigate(`/jobs/${saved.job_id}`);
      else navigate(`/captures/${saved.id}`);
    } catch (err: unknown) {
      setError(extractApiDetail(err));
      setSaving(false);
    }
  }

  return (
    <form className="add-job" aria-labelledby={`${ids}-title`} onSubmit={submit}>
      <h3 id={`${ids}-title`}>Add a job</h3>
      <label className="field">
        <span>Link to the posting</span>
        <input
          ref={linkRef}
          type="url"
          inputMode="url"
          autoComplete="off"
          placeholder="https://"
          required
          value={link}
          onChange={(e) => setLink(e.target.value)}
        />
      </label>
      <div className="add-job-row">
        <label className="field">
          <span>Job title</span>
          <input type="text" autoComplete="off" required value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className="field">
          <span>Company</span>
          <input type="text" autoComplete="off" required value={company} onChange={(e) => setCompany(e.target.value)} />
        </label>
        <label className="field">
          <span>Location (optional)</span>
          <input type="text" autoComplete="off" value={location} onChange={(e) => setLocation(e.target.value)} />
        </label>
      </div>
      <label className="field">
        <span>Description</span>
        <textarea
          rows={8}
          required
          value={description}
          aria-describedby={`${ids}-hint`}
          onChange={(e) => setDescription(e.target.value)}
        />
      </label>
      <p id={`${ids}-hint`} className="muted add-job-hint">
        {length > 0 && length < SHORT_DESCRIPTION
          ? "That is short for a whole posting. Scoring and drafts use only what is here."
          : "Copy the whole posting, with its requirements. Scoring and drafts use only what is here."}
      </p>
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}
      <div className="add-job-actions">
        <Button type="submit" aria-disabled={saving ? "true" : undefined}>
          {saving ? "Adding…" : "Add job"}
        </Button>
        <Button variant="secondary" onClick={onClose}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
