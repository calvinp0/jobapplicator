import { useEffect, useId, useState } from "react";
import type { FormEvent } from "react";
import { ApiError, deleteOffer, getOffer, saveOffer } from "../../api";
import type { Offer, OfferDecision } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { formatDay } from "../../lib/localTime";

const DECISIONS: ReadonlyArray<{ id: OfferDecision; label: string }> = [
  { id: "pending", label: "Deciding" },
  { id: "accepted", label: "Accepted" },
  { id: "declined", label: "Declined" },
];

interface Draft {
  salary: string;
  equity: string;
  start_date: string;
  respond_by: string;
  notes: string;
  decision: OfferDecision;
}

const EMPTY: Draft = {
  salary: "",
  equity: "",
  start_date: "",
  respond_by: "",
  notes: "",
  decision: "pending",
};

function toDraft(offer: Offer): Draft {
  return {
    salary: offer.salary ?? "",
    equity: offer.equity ?? "",
    start_date: offer.start_date ?? "",
    respond_by: offer.respond_by ?? "",
    notes: offer.notes ?? "",
    decision: offer.decision,
  };
}

const orNull = (value: string) => value.trim() || null;

/**
 * The offer an application received. Saving the first one moves the
 * application to Offer on the server, so the page refreshes its status.
 */
export function OfferPanel({
  applicationId,
  onStatusMaybeChanged,
}: {
  applicationId: string;
  onStatusMaybeChanged: () => void;
}) {
  const id = useId();
  const [offer, setOffer] = useState<Offer | null | undefined>(undefined);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getOffer(applicationId)
      .then((row) => !cancelled && setOffer(row))
      .catch((err: unknown) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) setOffer(null);
        else setError(extractApiDetail(err));
      });
    return () => {
      cancelled = true;
    };
  }, [applicationId]);

  function startEditing() {
    setDraft(offer ? toDraft(offer) : EMPTY);
    setEditing(true);
  }

  const set = <K extends keyof Draft>(key: K, value: Draft[K]) =>
    setDraft((d) => ({ ...d, [key]: value }));

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const saved = await saveOffer(applicationId, {
        salary: orNull(draft.salary),
        equity: orNull(draft.equity),
        start_date: orNull(draft.start_date),
        respond_by: orNull(draft.respond_by),
        notes: orNull(draft.notes),
        decision: draft.decision,
      });
      setOffer(saved);
      setEditing(false);
      onStatusMaybeChanged();
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setError(null);
    try {
      await deleteOffer(applicationId);
      setOffer(null);
      setEditing(false);
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    }
  }

  if (offer === undefined && !error) return null;

  return (
    <section className="tracking-panel" aria-labelledby={`${id}-h`}>
      <div className="tracking-panel-head">
        <h3 id={`${id}-h`}>Offer</h3>
        {!editing ? (
          <button
            type="button"
            className="ui-button ui-button-secondary ui-button-sm"
            onClick={startEditing}
          >
            {offer ? "Edit offer" : "Record an offer"}
          </button>
        ) : null}
      </div>

      {!editing && !offer ? (
        <p className="tracking-empty">
          No offer recorded. Saving one moves the application to Offer.
        </p>
      ) : null}

      {!editing && offer ? (
        <dl className="offer-facts">
          <dt>Decision</dt>
          <dd>
            <span className={`offer-decision offer-decision-${offer.decision}`}>
              {DECISIONS.find((d) => d.id === offer.decision)?.label}
            </span>
          </dd>
          {offer.salary ? (
            <>
              <dt>Pay</dt>
              <dd>{offer.salary}</dd>
            </>
          ) : null}
          {offer.equity ? (
            <>
              <dt>Equity</dt>
              <dd>{offer.equity}</dd>
            </>
          ) : null}
          {offer.start_date ? (
            <>
              <dt>Starts</dt>
              <dd>{formatDay(offer.start_date)}</dd>
            </>
          ) : null}
          {offer.respond_by ? (
            <>
              <dt>Reply by</dt>
              <dd>{formatDay(offer.respond_by)}</dd>
            </>
          ) : null}
          {offer.notes ? (
            <>
              <dt>Notes</dt>
              <dd className="offer-notes">{offer.notes}</dd>
            </>
          ) : null}
        </dl>
      ) : null}

      {editing ? (
        <form className="tracking-form" onSubmit={save}>
          <div className="tracking-form-grid">
            <label className="field">
              <span>Pay</span>
              <input
                value={draft.salary}
                onChange={(e) => set("salary", e.target.value)}
                placeholder="Base salary, as offered"
                maxLength={120}
              />
            </label>
            <label className="field">
              <span>Equity and extras</span>
              <input
                value={draft.equity}
                onChange={(e) => set("equity", e.target.value)}
                maxLength={200}
              />
            </label>
            <label className="field">
              <span>Start date</span>
              <input
                type="date"
                value={draft.start_date}
                onChange={(e) => set("start_date", e.target.value)}
              />
            </label>
            <label className="field">
              <span>Reply by</span>
              <input
                type="date"
                value={draft.respond_by}
                onChange={(e) => set("respond_by", e.target.value)}
              />
            </label>
          </div>
          <fieldset className="offer-decision-field">
            <legend>Decision</legend>
            <div className="view-switch" role="radiogroup" aria-label="Decision">
              {DECISIONS.map((d) => (
                <button
                  key={d.id}
                  type="button"
                  role="radio"
                  aria-checked={draft.decision === d.id}
                  className="view-switch-option"
                  onClick={() => set("decision", d.id)}
                >
                  {d.label}
                </button>
              ))}
            </div>
          </fieldset>
          <label className="field">
            <span>Notes</span>
            <textarea
              rows={2}
              value={draft.notes}
              onChange={(e) => set("notes", e.target.value)}
              placeholder="What to negotiate, benefits, conditions"
            />
          </label>
          <div className="tracking-form-actions">
            <button type="submit" disabled={busy}>
              {busy ? "Saving…" : "Save offer"}
            </button>
            <button type="button" className="link-button" onClick={() => setEditing(false)}>
              Cancel
            </button>
            {offer ? (
              <button type="button" className="link-button danger-link" onClick={() => void remove()}>
                Remove offer
              </button>
            ) : null}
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
