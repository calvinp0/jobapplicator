import { useEffect, useId, useState } from "react";
import type { FormEvent } from "react";
import { deleteJSearchKey, getJSearchKey, setJSearchKey } from "../../api";
import type { JSearchKeySettings } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { Button } from "../ui";

/**
 * The operator's own JSearch API key (ADR-016). The key is never shown back:
 * the card says where it comes from and its last four characters.
 */
export function JSearchKeyCard() {
  const ids = useId();
  const [view, setView] = useState<JSearchKeySettings | null>(null);
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");

  useEffect(() => {
    let cancelled = false;
    getJSearchKey()
      .then((v) => {
        if (!cancelled) setView(v);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(extractApiDetail(err));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = key.trim();
    if (busy) return;
    if (!value) {
      setError("Paste your JSearch API key first.");
      return;
    }
    setBusy(true);
    setError(null);
    setStatus("");
    try {
      const saved = await setJSearchKey(value);
      setView(saved);
      setKey("");
      setStatus(`Saved. Key ending ${saved.key_last4 ?? ""}.`);
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (busy) return;
    setBusy(true);
    setError(null);
    setStatus("");
    try {
      await deleteJSearchKey();
      const fresh = await getJSearchKey();
      setView(fresh);
      setStatus(
        fresh.configured
          ? "Removed the saved key. The key from JSEARCH_API_KEY is still used."
          : "Removed. JSearch searches are skipped until you add a key.",
      );
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setBusy(false);
    }
  }

  const where =
    view === null
      ? "Loading…"
      : !view.configured
        ? "No key yet. JSearch searches on your watchlist are skipped until you add one."
        : view.source === "environment"
          ? `Using the key from the JSEARCH_API_KEY setting, ending ${view.key_last4 ?? "????"}.`
          : `Using your saved key, ending ${view.key_last4 ?? "????"}.`;

  return (
    <section className="settings-card" data-testid="jsearch-card">
      <header className="settings-card-header">
        <h3>JSearch key</h3>
      </header>
      <p className="settings-helper">
        JSearch searches LinkedIn, Indeed, Glassdoor and company sites for you,
        so this app never contacts LinkedIn itself. Each search on your
        watchlist sends its query and country to OpenWeb Ninja with your key,
        once per run. Get a key from OpenWeb Ninja; the free plan allows a few
        searches a month.
      </p>
      <p className="settings-meta" data-testid="jsearch-key-status">
        {where}
      </p>
      <form onSubmit={save} noValidate className="settings-card-form">
        <label className="field" htmlFor={`${ids}-key`}>
          <span>{view?.source === "settings" ? "Replace the key" : "API key"}</span>
          <input
            id={`${ids}-key`}
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={key}
            onChange={(e) => setKey(e.target.value)}
          />
        </label>
        {error ? (
          <p role="alert" className="error">
            {error}
          </p>
        ) : null}
        <p role="status" className="settings-success">
          {status}
        </p>
        <div className="settings-card-form-actions">
          <Button type="submit" aria-disabled={busy ? "true" : undefined}>
            {busy ? "Saving…" : "Save key"}
          </Button>
          {view?.source === "settings" ? (
            <Button variant="secondary" onClick={() => void remove()}>
              Remove saved key
            </Button>
          ) : null}
        </div>
      </form>
    </section>
  );
}
