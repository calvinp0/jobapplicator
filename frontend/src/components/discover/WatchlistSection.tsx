import { useEffect, useId, useRef, useState } from "react";
import type { Dispatch, FormEvent, SetStateAction } from "react";
import {
  createDiscoverySource,
  deleteDiscoverySource,
  updateDiscoverySource,
} from "../../api";
import type { DiscoverySource, DiscoverySourceCreate } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { parseTimestamp } from "../../lib/workflow";
import { Button, EmptyState, StatusBadge } from "../ui";
import { DiscoverSection } from "./DiscoverSection";
import { formatWhen, providerLabel } from "./discoverModel";

interface WatchlistSectionProps {
  sources: DiscoverySource[] | null;
  loadError: string | null;
  onRetry: () => void;
  setSources: Dispatch<SetStateAction<DiscoverySource[] | null>>;
}

type FocusTarget = { kind: "row"; id: string } | { kind: "input" };

function lastChecked(source: DiscoverySource): string {
  const when = source.last_polled_at ? formatWhen(source.last_polled_at) : null;
  return when ? `Last checked ${when}` : "Not checked yet";
}

export function WatchlistSection({
  sources,
  loadError,
  onRetry,
  setSources,
}: WatchlistSectionProps) {
  const ids = useId();
  const urlId = `${ids}-url`;
  const nameId = `${ids}-name`;
  const helpId = `${ids}-help`;
  const errorId = `${ids}-error`;

  const [url, setUrl] = useState("");
  const [companyName, setCompanyName] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [status, setStatus] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyIds, setBusyIds] = useState<ReadonlySet<string>>(new Set());

  const urlRef = useRef<HTMLInputElement>(null);
  const checkboxRefs = useRef(new Map<string, HTMLInputElement>());
  const busyRef = useRef(new Set<string>());
  const addingRef = useRef(false);
  const pendingFocus = useRef<FocusTarget | null>(null);

  // Focus is moved after the re-render that removed the row, so the target
  // element is the one that is actually left on the page.
  useEffect(() => {
    const target = pendingFocus.current;
    if (!target) return;
    pendingFocus.current = null;
    if (target.kind === "row") {
      const el = checkboxRefs.current.get(target.id);
      if (el) {
        el.focus();
        return;
      }
    }
    urlRef.current?.focus();
  }, [sources]);

  function setBusy(id: string, busy: boolean) {
    if (busy) busyRef.current.add(id);
    else busyRef.current.delete(id);
    setBusyIds(new Set(busyRef.current));
  }

  async function handleAdd(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (addingRef.current) return;
    const boardUrl = url.trim();
    if (!boardUrl) {
      setFormError("Enter the board URL of a company to add.");
      urlRef.current?.focus();
      return;
    }
    const body: DiscoverySourceCreate = { board_url: boardUrl };
    if (companyName.trim()) body.company_name = companyName.trim();

    addingRef.current = true;
    setAdding(true);
    setStatus("");
    try {
      const created = await createDiscoverySource(body);
      setSources((prev) => [...(prev ?? []), created]);
      setUrl("");
      setCompanyName("");
      setFormError(null);
      setActionError(null);
      setStatus(`Added ${created.company_name}.`);
    } catch (err: unknown) {
      setFormError(extractApiDetail(err));
      urlRef.current?.focus();
    } finally {
      addingRef.current = false;
      setAdding(false);
    }
  }

  async function handleToggle(source: DiscoverySource) {
    if (busyRef.current.has(source.id)) return;
    setBusy(source.id, true);
    setStatus("");
    setActionError(null);
    try {
      const updated = await updateDiscoverySource(source.id, {
        enabled: !source.enabled,
      });
      setSources((prev) =>
        (prev ?? []).map((s) => (s.id === updated.id ? updated : s)),
      );
      setStatus(
        `${updated.company_name} ${updated.enabled ? "included in" : "paused for"} runs.`,
      );
    } catch (err: unknown) {
      setActionError(extractApiDetail(err));
    } finally {
      setBusy(source.id, false);
    }
  }

  async function handleRemove(source: DiscoverySource, index: number) {
    if (busyRef.current.has(source.id) || !sources) return;
    setBusy(source.id, true);
    setStatus("");
    setActionError(null);
    try {
      await deleteDiscoverySource(source.id);
      const neighbour = sources[index + 1] ?? sources[index - 1];
      pendingFocus.current = neighbour
        ? { kind: "row", id: neighbour.id }
        : { kind: "input" };
      setSources((prev) => (prev ?? []).filter((s) => s.id !== source.id));
      setStatus(
        `Removed ${source.company_name}. Jobs it already found are kept.`,
      );
    } catch (err: unknown) {
      setActionError(extractApiDetail(err));
    } finally {
      setBusy(source.id, false);
    }
  }

  return (
    <DiscoverSection
      title="Watched boards"
      description="Company job boards that are checked each time you find new jobs."
    >
      <form className="discover-add-form" onSubmit={handleAdd} noValidate>
        <div className="field">
          <label htmlFor={urlId}>Board URL</label>
          <input
            id={urlId}
            ref={urlRef}
            type="url"
            inputMode="url"
            autoComplete="off"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            aria-invalid={formError ? "true" : undefined}
            aria-describedby={formError ? `${helpId} ${errorId}` : helpId}
          />
          <p id={helpId} className="discover-hint">
            Paste a Greenhouse, Lever or Ashby board address, for example
            https://boards.greenhouse.io/example-co
          </p>
        </div>
        <div className="field">
          <label htmlFor={nameId}>Company name (optional)</label>
          <input
            id={nameId}
            type="text"
            autoComplete="off"
            value={companyName}
            onChange={(e) => setCompanyName(e.target.value)}
          />
        </div>
        <div className="discover-form-actions">
          <Button
            type="submit"
            aria-disabled={adding ? "true" : undefined}
            onClick={(e) => {
              if (adding) e.preventDefault();
            }}
          >
            Add board
          </Button>
        </div>
        {formError ? (
          <p id={errorId} role="alert" className="error">
            {formError}
          </p>
        ) : null}
      </form>

      <p role="status" className="discover-status">
        {status}
      </p>
      {actionError ? (
        <p role="alert" className="error">
          {actionError}
        </p>
      ) : null}

      {loadError ? (
        <div>
          <p role="alert" className="error">
            {loadError}
          </p>
          <Button variant="secondary" size="sm" onClick={onRetry}>
            Try again
          </Button>
        </div>
      ) : sources === null ? (
        <p>Loading boards…</p>
      ) : sources.length === 0 ? (
        <EmptyState
          variant="inline"
          title="No company boards yet."
          description="Add a company board above to start finding jobs, for example https://boards.greenhouse.io/example-co"
        />
      ) : (
        <ul className="discover-list">
          {sources.map((source, index) => {
            const busy = busyIds.has(source.id);
            const checkedAt = source.last_polled_at
              ? parseTimestamp(source.last_polled_at)
              : null;
            return (
              <li key={source.id} className="discover-row">
                <div className="discover-row-main">
                  <p className="discover-row-title">
                    <strong>{source.company_name}</strong>
                    {source.enabled ? null : (
                      <StatusBadge variant="draft">Paused</StatusBadge>
                    )}
                  </p>
                  <p className="discover-row-meta">
                    {providerLabel(source.provider)} · {source.board_token}
                  </p>
                  <p className="discover-row-meta">
                    {checkedAt ? (
                      <time dateTime={checkedAt.toISOString()}>
                        {lastChecked(source)}
                      </time>
                    ) : (
                      lastChecked(source)
                    )}
                  </p>
                  {source.last_error ? (
                    <p className="discover-row-error">
                      <StatusBadge variant="failed">Error</StatusBadge>{" "}
                      <span>{source.last_error}</span>
                    </p>
                  ) : null}
                </div>
                <div className="discover-row-actions">
                  <label className="field-inline">
                    <input
                      type="checkbox"
                      ref={(el) => {
                        if (el) checkboxRefs.current.set(source.id, el);
                        else checkboxRefs.current.delete(source.id);
                      }}
                      checked={source.enabled}
                      aria-busy={busy ? "true" : undefined}
                      onChange={() => void handleToggle(source)}
                    />
                    <span>Include {source.company_name} in runs</span>
                  </label>
                  <Button
                    variant="danger"
                    size="sm"
                    aria-label={`Remove ${source.company_name} from watchlist`}
                    aria-disabled={busy ? "true" : undefined}
                    onClick={() => void handleRemove(source, index)}
                  >
                    Remove
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </DiscoverSection>
  );
}
