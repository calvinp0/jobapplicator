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
import { formatWhen, sourceMeta } from "./discoverModel";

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
  // "comeet": Comeet by uid and token, for a company whose page showed no
  // token. "jsearch": a JSearch search (ADR-016) instead of a board.
  const [mode, setMode] = useState<"url" | "comeet" | "jsearch">("url");
  const comeetMode = mode === "comeet";
  const searchMode = mode === "jsearch";
  const [comeetUid, setComeetUid] = useState("");
  const [comeetToken, setComeetToken] = useState("");
  const [query, setQuery] = useState("");
  const [country, setCountry] = useState("il");
  const [formError, setFormError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [status, setStatus] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyIds, setBusyIds] = useState<ReadonlySet<string>>(new Set());

  const headingRef = useRef<HTMLHeadingElement>(null);
  const urlRef = useRef<HTMLInputElement>(null);
  const uidRef = useRef<HTMLInputElement>(null);
  const tokenRef = useRef<HTMLInputElement>(null);
  const queryRef = useRef<HTMLInputElement>(null);
  const nameRef = useRef<HTMLInputElement>(null);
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
    const name = companyName.trim();
    let body: DiscoverySourceCreate;
    if (searchMode) {
      const words = query.trim().replace(/\s+/g, " ");
      const code = country.trim().toLowerCase();
      if (words.length < 2 || !/^[a-z]{2}$/.test(code)) {
        setFormError("Enter what to search for and a two-letter country code, for example il.");
        queryRef.current?.focus();
        return;
      }
      body = name
        ? { provider: "jsearch", board_token: `${code}:${words}`, company_name: name }
        : { provider: "jsearch", board_token: `${code}:${words}` };
    } else if (comeetMode) {
      const uid = comeetUid.trim();
      const token = comeetToken.trim();
      if (!uid || !token || !name) {
        setFormError("Enter the Comeet company uid, token and company name.");
        (!uid ? uidRef : !token ? tokenRef : nameRef).current?.focus();
        return;
      }
      body = {
        provider: "comeet",
        board_token: uid,
        api_token: token,
        company_name: name,
      };
    } else {
      const boardUrl = url.trim();
      if (!boardUrl) {
        setFormError("Enter the board URL of a company to add.");
        urlRef.current?.focus();
        return;
      }
      body = name
        ? { board_url: boardUrl, company_name: name }
        : { board_url: boardUrl };
    }

    setAdding(true);
    setStatus("");
    try {
      const created = await createDiscoverySource(body);
      setSources((prev) => [...(prev ?? []), created]);
      setUrl("");
      setCompanyName("");
      setComeetUid("");
      setComeetToken("");
      setQuery("");
      setFormError(null);
      setActionError(null);
      setStatus(`Added ${created.company_name}.`);
    } catch (err: unknown) {
      setFormError(extractApiDetail(err));
      (searchMode ? queryRef : comeetMode ? tokenRef : urlRef).current?.focus();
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

  const searches = (sources ?? []).filter((source) => source.provider === "jsearch");
  const boards = (sources ?? []).filter((source) => source.provider !== "jsearch");

  function renderRow(source: DiscoverySource) {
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
            {sourceMeta(source)}
          </p>
          <p className="discover-row-meta">
            {checkedAt ? (
              <time dateTime={checkedAt.toISOString()}>
                Last checked {formatWhen(checkedAt)}
              </time>
            ) : (
              "Not checked yet"
            )}
            {source.enabled && source.resting
              ? source.provider === "jsearch"
                ? " · resting, to save requests"
                : " · up to date, skipped for a day"
              : null}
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
  }

  return (
    <DiscoverSection
      ref={headingRef}
      title="Watched boards"
      description="Company job boards that are checked each time you find new jobs."
    >
      <form className="discover-add-form" onSubmit={handleAdd} noValidate>
        {searchMode ? (
          <>
            <label className="field">
              <span>Search for</span>
              <input
                ref={queryRef}
                type="text"
                autoComplete="off"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                aria-invalid={formError ? "true" : undefined}
                aria-describedby={formError ? `${helpId} ${errorId}` : helpId}
              />
            </label>
            <label className="field discover-field-short">
              <span>Country</span>
              <input
                type="text"
                autoComplete="off"
                spellCheck={false}
                maxLength={2}
                value={country}
                onChange={(e) => setCountry(e.target.value)}
                aria-describedby={helpId}
              />
            </label>
            <p id={helpId} className="muted discover-hint">
              JSearch looks across LinkedIn, Indeed, Glassdoor and company
              sites, for example &ldquo;python developer&rdquo; in il. It is sent
              every 3 days with your key from Settings, to save requests, and
              asks only for postings since the last time. Your filters still apply.
            </p>
          </>
        ) : comeetMode ? (
          <>
            <label className="field">
              <span>Comeet company uid</span>
              <input
                ref={uidRef}
                type="text"
                autoComplete="off"
                spellCheck={false}
                value={comeetUid}
                onChange={(e) => setComeetUid(e.target.value)}
                aria-invalid={formError ? "true" : undefined}
                aria-describedby={formError ? `${helpId} ${errorId}` : helpId}
              />
            </label>
            <label className="field">
              <span>Comeet token</span>
              <input
                ref={tokenRef}
                type="text"
                autoComplete="off"
                spellCheck={false}
                value={comeetToken}
                onChange={(e) => setComeetToken(e.target.value)}
                aria-invalid={formError ? "true" : undefined}
                aria-describedby={formError ? `${helpId} ${errorId}` : helpId}
              />
            </label>
            <p id={helpId} className="muted discover-hint">
              Use this when pasting a Comeet address did not find the token.
              The uid looks like E6.001; the token is a long string of letters
              and digits.
            </p>
          </>
        ) : (
          <>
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
              Paste a Greenhouse, Lever, Ashby, Comeet or Workday board
              address, for example https://boards.greenhouse.io/example-co.{" "}
              {"For Workday, paste any page of the employer's careers site (…myworkdayjobs.com/…); it is searched by your filter's places and keywords. "}
              {"For a Comeet company, open any job on the company's careers page; the address starts with comeet.com/jobs/… "}
              {"For Amazon, paste an amazon.jobs search for one country, such as https://www.amazon.jobs/en/search?country=ISR. The Nefesh B'Nefesh job board is https://www.nbn.org.il/jobboard/, and Deloitte Israel is https://careers.deloitte.co.il/. Microsoft (https://apply.careers.microsoft.com/), Mobileye (https://careers.mobileye.com/) and Google (https://www.google.com/about/careers/) work too."}
            </p>
          </>
        )}
        <label className="field">
          <span>
            {comeetMode ? "Company name" : searchMode ? "Name (optional)" : "Company name (optional)"}
          </span>
          <input
            ref={nameRef}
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
            {adding
              ? searchMode
                ? "Adding search…"
                : "Adding board…"
              : searchMode
                ? "Add search"
                : "Add board"}
          </Button>
          <Button
            variant="secondary"
            aria-expanded={comeetMode}
            onClick={() => {
              setMode((m) => (m === "comeet" ? "url" : "comeet"));
              setFormError(null);
            }}
          >
            Enter Comeet uid and token
          </Button>
          <Button
            variant="secondary"
            aria-expanded={searchMode}
            onClick={() => {
              setMode((m) => (m === "jsearch" ? "url" : "jsearch"));
              setFormError(null);
            }}
          >
            Add a JSearch search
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
        <>
          <h3 className="discover-group-title">JSearch searches ({searches.length})</h3>
          {searches.length === 0 ? (
            <p className="muted discover-group-empty">
              No JSearch searches yet. Use &ldquo;Add a JSearch search&rdquo; above; each one you add appears here.
            </p>
          ) : (
            <ul className="discover-list" aria-label="JSearch searches">
              {searches.map(renderRow)}
            </ul>
          )}
          <h3 className="discover-group-title">Company boards ({boards.length})</h3>
          <ul className="discover-list" aria-label="Company boards">
            {boards.map(renderRow)}
          </ul>
        </>
      )}
    </DiscoverSection>
  );
}
