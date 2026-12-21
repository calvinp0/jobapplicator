import { useEffect, useId, useState } from "react";

export type WritingTone = "plain" | "warm" | "formal";

export interface WritingBrief {
  tone?: WritingTone;
  language?: string;
  notes?: string;
  /** Page limit for this draft; unset, the Settings default applies. */
  pages?: 1 | 2;
}

const LENGTHS: ReadonlyArray<{ id: 0 | 1 | 2; label: string }> = [
  { id: 0, label: "Your default" },
  { id: 1, label: "One page" },
  { id: 2, label: "Two pages" },
];

const TONES: ReadonlyArray<{ id: WritingTone | ""; label: string; hint: string }> = [
  { id: "", label: "Your usual", hint: "Follow your saved tailoring preferences." },
  { id: "plain", label: "Plain", hint: "Short sentences, concrete verbs." },
  { id: "warm", label: "Warm", hint: "Personable, still factual." },
  { id: "formal", label: "Formal", hint: "Measured, conservative wording." },
];

const storageKey = (jobId: string) => `jobapply.brief.${jobId}`;

/** The brief to send, or undefined when nothing was chosen. */
export function briefPayload(brief: WritingBrief): WritingBrief | undefined {
  const out: WritingBrief = {};
  if (brief.tone) out.tone = brief.tone;
  if (brief.language?.trim()) out.language = brief.language.trim();
  if (brief.notes?.trim()) out.notes = brief.notes.trim();
  if (brief.pages) out.pages = brief.pages;
  return Object.keys(out).length > 0 ? out : undefined;
}

/** A job's brief, kept in this browser so a reload doesn't lose it. */
export function useWritingBrief(jobId: string | undefined) {
  const [brief, setBrief] = useState<WritingBrief>({});
  useEffect(() => {
    if (!jobId) return;
    try {
      const saved = localStorage.getItem(storageKey(jobId));
      setBrief(saved ? (JSON.parse(saved) as WritingBrief) : {});
    } catch {
      setBrief({});
    }
  }, [jobId]);
  function update(next: WritingBrief) {
    setBrief(next);
    if (!jobId) return;
    try {
      if (briefPayload(next)) localStorage.setItem(storageKey(jobId), JSON.stringify(next));
      else localStorage.removeItem(storageKey(jobId));
    } catch {
      // Storage full or blocked: the brief still applies to this visit.
    }
  }
  return [brief, update] as const;
}

/**
 * The writing brief: how this job's draft should read. It steers wording
 * only; the draft's facts still come from the candidate's own files.
 */
export function WritingBriefFields({
  brief,
  onChange,
  disabled,
}: {
  brief: WritingBrief;
  onChange: (brief: WritingBrief) => void;
  disabled?: boolean;
}) {
  const id = useId();
  const tone = brief.tone ?? "";
  const hint = TONES.find((t) => t.id === tone)?.hint;
  return (
    <fieldset className="writing-brief" disabled={disabled}>
      <legend>Writing brief</legend>
      <div className="writing-brief-row">
        <span className="writing-brief-label" id={`${id}-tone`}>
          Tone
        </span>
        <div className="view-switch" role="radiogroup" aria-labelledby={`${id}-tone`}>
          {TONES.map((t) => (
            <button
              key={t.id || "usual"}
              type="button"
              role="radio"
              aria-checked={tone === t.id}
              className="view-switch-option"
              onClick={() => onChange({ ...brief, tone: t.id || undefined })}
            >
              {t.label}
            </button>
          ))}
        </div>
        {hint ? <span className="writing-brief-hint">{hint}</span> : null}
      </div>
      <div className="writing-brief-row">
        <span className="writing-brief-label" id={`${id}-length`}>
          Length
        </span>
        <div className="view-switch" role="radiogroup" aria-labelledby={`${id}-length`}>
          {LENGTHS.map((l) => (
            <button
              key={l.id}
              type="button"
              role="radio"
              aria-checked={(brief.pages ?? 0) === l.id}
              className="view-switch-option"
              onClick={() => onChange({ ...brief, pages: l.id || undefined })}
            >
              {l.label}
            </button>
          ))}
        </div>
        {!brief.pages ? (
          <span className="writing-brief-hint">The limit set in Settings.</span>
        ) : null}
      </div>
      <div className="writing-brief-row">
        <label className="writing-brief-label" htmlFor={`${id}-lang`}>
          Language
        </label>
        <input
          id={`${id}-lang`}
          className="writing-brief-language"
          list={`${id}-langs`}
          placeholder="English"
          maxLength={40}
          value={brief.language ?? ""}
          onChange={(e) => onChange({ ...brief, language: e.target.value })}
        />
        <datalist id={`${id}-langs`}>
          <option value="English" />
          <option value="German" />
          <option value="French" />
        </datalist>
      </div>
      <div className="writing-brief-notes">
        <label className="writing-brief-label" htmlFor={`${id}-notes`}>
          Anything to stress or leave out?
        </label>
        <textarea
          id={`${id}-notes`}
          rows={3}
          maxLength={2000}
          placeholder="Lead with the ML platform work; skip the teaching job."
          value={brief.notes ?? ""}
          onChange={(e) => onChange({ ...brief, notes: e.target.value })}
          aria-describedby={`${id}-notes-help`}
        />
        <p id={`${id}-notes-help`} className="writing-brief-hint">
          This guides wording and emphasis. It never adds facts: every claim
          still comes from your own files.
        </p>
      </div>
    </fieldset>
  );
}
