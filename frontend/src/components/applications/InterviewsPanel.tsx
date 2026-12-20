import { useEffect, useId, useState } from "react";
import type { FormEvent } from "react";
import {
  addInterview,
  deleteInterview,
  listInterviews,
  updateInterview,
} from "../../api";
import type { Interview, InterviewKind, InterviewState } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { formatWhen, fromLocalInputValue } from "../../lib/localTime";

const KINDS: ReadonlyArray<{ id: InterviewKind; label: string }> = [
  { id: "phone", label: "Phone" },
  { id: "video", label: "Video" },
  { id: "onsite", label: "On site" },
  { id: "take_home", label: "Take-home" },
  { id: "other", label: "Other" },
];

const kindLabel = (kind: string) => KINDS.find((k) => k.id === kind)?.label ?? kind;

const STATE_LABEL: Record<InterviewState, string> = {
  scheduled: "Scheduled",
  done: "Done",
  cancelled: "Cancelled",
};

/**
 * The interview rounds of one application. Adding the first one moves a sent
 * application to Interview on the server, so the page refreshes its status.
 */
export function InterviewsPanel({
  applicationId,
  onStatusMaybeChanged,
}: {
  applicationId: string;
  onStatusMaybeChanged: () => void;
}) {
  const id = useId();
  const [rounds, setRounds] = useState<Interview[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<InterviewKind>("video");
  const [when, setWhen] = useState("");
  const [withWhom, setWithWhom] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    listInterviews(applicationId)
      .then((rows) => !cancelled && setRounds(rows))
      .catch((err: unknown) => !cancelled && setError(extractApiDetail(err)));
    return () => {
      cancelled = true;
    };
  }, [applicationId]);

  async function reload() {
    setRounds(await listInterviews(applicationId));
  }

  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!title.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await addInterview(applicationId, {
        title: title.trim(),
        kind,
        scheduled_at: fromLocalInputValue(when),
        with_whom: withWhom.trim() || null,
        notes: notes.trim() || null,
      });
      setTitle("");
      setWhen("");
      setWithWhom("");
      setNotes("");
      setAdding(false);
      await reload();
      onStatusMaybeChanged();
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setBusy(false);
    }
  }

  async function setState(round: Interview, state: InterviewState) {
    setError(null);
    try {
      await updateInterview(applicationId, round.id, { state });
      await reload();
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    }
  }

  async function remove(round: Interview) {
    setError(null);
    try {
      await deleteInterview(applicationId, round.id);
      await reload();
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    }
  }

  return (
    <section className="tracking-panel" aria-labelledby={`${id}-h`}>
      <div className="tracking-panel-head">
        <h3 id={`${id}-h`}>Interviews</h3>
        {!adding ? (
          <button type="button" className="ui-button ui-button-secondary ui-button-sm" onClick={() => setAdding(true)}>
            Add a round
          </button>
        ) : null}
      </div>

      {rounds === null ? null : rounds.length === 0 && !adding ? (
        <p className="tracking-empty">
          No rounds yet. Add one when an interview is set, and the application
          moves to Interview.
        </p>
      ) : (
        <ol className="interview-list">
          {rounds.map((round) => (
            <li key={round.id} className={`interview interview-${round.state}`}>
              <div className="interview-when">
                <span className="interview-date">{formatWhen(round.scheduled_at)}</span>
                <span className="interview-kind">{kindLabel(round.kind)}</span>
              </div>
              <div className="interview-body">
                <p className="interview-title">
                  {round.title}
                  {round.state !== "scheduled" ? (
                    <span className="interview-state"> · {STATE_LABEL[round.state]}</span>
                  ) : null}
                </p>
                {round.with_whom ? <p className="interview-meta">With {round.with_whom}</p> : null}
                {round.notes ? <p className="interview-notes">{round.notes}</p> : null}
              </div>
              <div className="interview-actions">
                {round.state === "scheduled" ? (
                  <>
                    <button type="button" className="link-button" onClick={() => void setState(round, "done")}>
                      Mark done
                    </button>
                    <button type="button" className="link-button" onClick={() => void setState(round, "cancelled")}>
                      Cancelled
                    </button>
                  </>
                ) : (
                  <button type="button" className="link-button" onClick={() => void setState(round, "scheduled")}>
                    Back to scheduled
                  </button>
                )}
                <button
                  type="button"
                  className="link-button"
                  aria-label={`Remove ${round.title}`}
                  onClick={() => void remove(round)}
                >
                  Remove
                </button>
              </div>
            </li>
          ))}
        </ol>
      )}

      {adding ? (
        <form className="tracking-form" onSubmit={add}>
          <div className="tracking-form-grid">
            <label className="field">
              <span>Round</span>
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Recruiter screen"
                maxLength={120}
                required
              />
            </label>
            <label className="field">
              <span>Type</span>
              <select value={kind} onChange={(e) => setKind(e.target.value as InterviewKind)}>
                {KINDS.map((k) => (
                  <option key={k.id} value={k.id}>
                    {k.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>When (your time)</span>
              <input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
            </label>
            <label className="field">
              <span>With</span>
              <input
                value={withWhom}
                onChange={(e) => setWithWhom(e.target.value)}
                placeholder="Noa, engineering manager"
                maxLength={300}
              />
            </label>
          </div>
          <label className="field">
            <span>Notes</span>
            <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="What to prepare" />
          </label>
          <div className="tracking-form-actions">
            <button type="submit" disabled={busy || !title.trim()}>
              {busy ? "Saving…" : "Save round"}
            </button>
            <button type="button" className="link-button" onClick={() => setAdding(false)}>
              Cancel
            </button>
          </div>
        </form>
      ) : null}
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}
    </section>
  );
}
