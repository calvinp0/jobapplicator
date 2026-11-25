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

export function WatchlistSection({
  sources,
  loadError,
  onRetry,
  setSources,
}: WatchlistSectionProps) {
  const ids = useId();
  const helpId = `${ids}-help`;
  const errorId = `${ids}-error`;

  const [url, setUrl] = useState("");
  const [companyName, setCompanyName] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [status, setStatus] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyIds, setBusyIds] = useState<ReadonlySet<string>>(new Set());

  const headingRef = useRef<HTMLHeadingElement>(null);
  const urlRef = useRef<HTMLInputElement>(null);
  const checkboxRefs = useRef(new Map<string, HTMLInputElement>());
  const pendingFocus = useRef<FocusTarget | null>(null);
  // The list as last rendered, so the focus neighbour of a removed row comes
  // from the current list rather than the one a click started with.
  const latestSources = useRef(sources);
  useEffect(() => {
    latestSources.current = sources;
  }, [sources]);

  // Focus is moved after the re-render that removed the row, so the target
  // element is the one that is actually left on the page.
  useEffect(() => {
    const target = pendingFocus.current;
    if (!target) return;
    pendingFocus.current = null;
    // Leave focus alone when the user has moved it while the request ran.
    if (document.activeElement && document.activeElement !== document.body) {
      return;
    }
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
    setBusyIds((prev) => {
      const next = new Set(prev);
      if (busy) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  async function handleAdd(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (adding) return;
    const boardUrl = url.trim();
    if (!boardUrl) {
      setFormError("Enter the board URL of a company to add.");
      urlRef.current?.focus();
      return;
    }
    const body: DiscoverySourceCreate = { board_url: boardUrl };
    if (companyName.trim()) body.company_name = companyName.trim();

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
      setAdding(false);
    }
  }

  async function handleToggle(source: DiscoverySource) {
    if (busyIds.has(source.id)) return;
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

  async function handleRemove(source: DiscoverySource) {
    if (busyIds.has(source.id)) return;
    setBusy(source.id, true);
    setStatus("");
    setActionError(null);
    try {
      await deleteDiscoverySource(source.id);
      const list = latestSources.current ?? [];
      const index = list.findIndex((s) => s.id === source.id);
      const neighbour = list[index + 1] ?? list[index - 1];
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
      ref={headingRef}
      title="Watched boards"
      description="Company job boards that are checked each time you find new jobs."
    >
      <form className="discover-add-form" onSubmit={handleAdd} noValidate>
        <label className="field">
          <span>Board URL</span>
          <input
            ref={urlRef}
            type="url"
            inputMode="url"
            autoComplete="off"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            aria-invalid={formError ? "true" : undefined}
            aria-describedby={formError ? `${helpId} ${errorId}` : helpId}
          />
        </label>
        <p id={helpId} className="muted discover-hint">
          Paste a Greenhouse, Lever or Ashby board address, for example
          https://boards.greenhouse.io/example-co
        </p>
        <label className="field">
          <span>Company name (optional)</span>
          <input
            type="text"
            autoComplete="off"
            value={companyName}
            onChange={(e) => setCompanyName(e.target.value)}
          />
        </label>
        <div className="discover-form-actions">
          <Button
            type="submit"
            aria-disabled={adding ? "true" : undefined}
            onClick={(e) => {
              if (adding) e.preventDefault();
            }}
          >
            {adding ? "Adding board…" : "Add board"}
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
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              headingRef.current?.focus();
              onRetry();
            }}
          >
            Reload boards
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
          {sources.map((source) => {
            const busy = busyIds.has(source.id);
            const checkedAt = parseTimestamp(source.last_polled_at);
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
                        Last checked {formatWhen(checkedAt)}
                      </time>
                    ) : (
                      "Not checked yet"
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
                    onClick={() => void handleRemove(source)}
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
