import { useCallback, useEffect, useId, useRef, useState } from "react";
import { getDiscoveryFilters, saveDiscoveryFilters } from "../../api";
import type { DiscoveryFilters } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { Button } from "../ui";
import { DiscoverSection } from "./DiscoverSection";
import { joinLines, parseLines } from "./discoverModel";

export function FiltersSection() {
  const ids = useId();
  // The stored record. Its `max_new_per_run` is sent back unchanged on save,
  // because the server replaces the whole record.
  const [loaded, setLoaded] = useState<DiscoveryFilters | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [include, setInclude] = useState("");
  const [exclude, setExclude] = useState("");
  const [locations, setLocations] = useState("");
  const [remoteOk, setRemoteOk] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const savingRef = useRef(false);
  const mounted = useRef(true);

  const apply = useCallback((filters: DiscoveryFilters) => {
    setLoaded(filters);
    setInclude(joinLines(filters.include_keywords));
    setExclude(joinLines(filters.exclude_keywords));
    setLocations(joinLines(filters.locations));
    setRemoteOk(filters.remote_ok);
  }, []);

  const load = useCallback(() => {
    setLoadError(null);
    getDiscoveryFilters()
      .then((filters) => {
        if (mounted.current) apply(filters);
      })
      .catch((err: unknown) => {
        if (mounted.current) setLoadError(extractApiDetail(err));
      });
  }, [apply]);

  useEffect(() => {
    mounted.current = true;
    load();
    return () => {
      mounted.current = false;
    };
  }, [load]);

  async function handleSave() {
    if (!loaded || savingRef.current) return;
    savingRef.current = true;
    setSaving(true);
    setSaveError(null);
    setStatus("");
    try {
      const saved = await saveDiscoveryFilters({
        include_keywords: parseLines(include),
        exclude_keywords: parseLines(exclude),
        locations: parseLines(locations),
        remote_ok: remoteOk,
        max_new_per_run: loaded.max_new_per_run,
      });
      if (!mounted.current) return;
      apply(saved);
      setStatus("Filters saved.");
    } catch (err: unknown) {
      if (mounted.current) setSaveError(extractApiDetail(err));
    } finally {
      savingRef.current = false;
      if (mounted.current) setSaving(false);
    }
  }

  const includeId = `${ids}-include`;
  const excludeId = `${ids}-exclude`;
  const locationsId = `${ids}-locations`;
  const canSave = loaded !== null && !saving;

  return (
    <DiscoverSection
      title="Filters"
      description="Narrow what gets filed. Matching ignores case and looks for the text anywhere in the title or description. Leave a list empty to let everything through."
    >
      {loadError ? (
        <div>
          <p role="alert" className="error">
            {loadError}
          </p>
          <Button variant="secondary" size="sm" onClick={load}>
            Try again
          </Button>
        </div>
      ) : loaded === null ? (
        <p>Loading filters…</p>
      ) : null}

      <div className="field">
        <label htmlFor={includeId}>Include keywords</label>
        <textarea
          id={includeId}
          rows={3}
          value={include}
          onChange={(e) => setInclude(e.target.value)}
          aria-describedby={`${includeId}-hint`}
        />
        <p id={`${includeId}-hint`} className="discover-hint">
          One per line. A job needs at least one of them.
        </p>
      </div>
      <div className="field">
        <label htmlFor={excludeId}>Exclude keywords</label>
        <textarea
          id={excludeId}
          rows={3}
          value={exclude}
          onChange={(e) => setExclude(e.target.value)}
          aria-describedby={`${excludeId}-hint`}
        />
        <p id={`${excludeId}-hint`} className="discover-hint">
          One per line. Jobs containing any of them are skipped.
        </p>
      </div>
      <div className="field">
        <label htmlFor={locationsId}>Locations</label>
        <textarea
          id={locationsId}
          rows={3}
          value={locations}
          onChange={(e) => setLocations(e.target.value)}
          aria-describedby={`${locationsId}-hint`}
        />
        <p id={`${locationsId}-hint`} className="discover-hint">
          One per line, for example Boston, MA.
        </p>
      </div>
      <label className="field-inline">
        <input
          type="checkbox"
          checked={remoteOk}
          onChange={(e) => setRemoteOk(e.target.checked)}
        />
        <span>Include remote jobs even when the location does not match</span>
      </label>
      {loaded ? (
        <p className="discover-hint">
          Up to {loaded.max_new_per_run} new jobs per run.
        </p>
      ) : null}

      <div className="discover-form-actions">
        <Button
          aria-disabled={canSave ? undefined : "true"}
          onClick={() => {
            if (canSave) void handleSave();
          }}
        >
          Save filters
        </Button>
      </div>
      <p role="status" className="discover-status">
        {status}
      </p>
      {saveError ? (
        <p role="alert" className="error">
          {saveError}
        </p>
      ) : null}
    </DiscoverSection>
  );
}
