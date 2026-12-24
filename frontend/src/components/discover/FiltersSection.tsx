import { useCallback, useEffect, useId, useRef, useState } from "react";
import { getDiscoveryFilters, saveDiscoveryFilters } from "../../api";
import type { DiscoveryFilters } from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { Button } from "../ui";
import { DiscoverSection } from "./DiscoverSection";
import { joinLines, parseLines } from "./discoverModel";

export function FiltersSection() {
  const ids = useId();
  const [loaded, setLoaded] = useState<DiscoveryFilters | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [include, setInclude] = useState("");
  const [exclude, setExclude] = useState("");
  const [locations, setLocations] = useState("");
  const [remoteOk, setRemoteOk] = useState(true);
  const [limit, setLimit] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const headingRef = useRef<HTMLHeadingElement>(null);
  const mounted = useRef(true);

  const apply = useCallback((filters: DiscoveryFilters) => {
    setLoaded(filters);
    setInclude(joinLines(filters.include_keywords));
    setExclude(joinLines(filters.exclude_keywords));
    setLocations(joinLines(filters.locations));
    setRemoteOk(filters.remote_ok);
    setLimit(String(filters.max_new_per_run));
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
    if (!loaded || saving) return;
    setStatus("");
    const maxNew = Number(limit);
    if (!Number.isInteger(maxNew) || maxNew < 1) {
      setSaveError("New jobs per search must be a whole number, 1 or more.");
      return;
    }
    setSaving(true);
    setSaveError(null);
    try {
      const saved = await saveDiscoveryFilters({
        include_keywords: parseLines(include),
        exclude_keywords: parseLines(exclude),
        locations: parseLines(locations),
        remote_ok: remoteOk,
        max_new_per_run: maxNew,
      });
      if (!mounted.current) return;
      apply(saved);
      setStatus("Filters saved.");
    } catch (err: unknown) {
      if (mounted.current) setSaveError(extractApiDetail(err));
    } finally {
      if (mounted.current) setSaving(false);
    }
  }

  const includeId = `${ids}-include`;
  const excludeId = `${ids}-exclude`;
  const locationsId = `${ids}-locations`;
  const loadingId = `${ids}-loading`;
  const loadErrorId = `${ids}-load-error`;
  const canSave = loaded !== null && !saving;

  return (
    <DiscoverSection
      ref={headingRef}
      title="Filters"
      description="Narrow what gets filed. Matching ignores case and looks for the text anywhere in the title or description. Leave a list empty to let everything through."
    >
      {loadError ? (
        <div>
          <p id={loadErrorId} role="alert" className="error">
            {loadError}
          </p>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => {
              headingRef.current?.focus();
              load();
            }}
          >
            Reload filters
          </Button>
        </div>
      ) : loaded === null ? (
        <p id={loadingId}>Loading filters…</p>
      ) : null}

      <label className="field">
        <span>Include keywords</span>
        <textarea
          rows={3}
          value={include}
          onChange={(e) => setInclude(e.target.value)}
          aria-describedby={`${includeId}-hint`}
        />
      </label>
      <p id={`${includeId}-hint`} className="muted discover-hint">
        One per line. A job needs at least one of them.
      </p>
      <label className="field">
        <span>Exclude keywords</span>
        <textarea
          rows={3}
          value={exclude}
          onChange={(e) => setExclude(e.target.value)}
          aria-describedby={`${excludeId}-hint`}
        />
      </label>
      <p id={`${excludeId}-hint`} className="muted discover-hint">
        One per line. Jobs containing any of them are skipped.
      </p>
      <label className="field">
        <span>Locations</span>
        <textarea
          rows={3}
          value={locations}
          onChange={(e) => setLocations(e.target.value)}
          aria-describedby={`${locationsId}-hint`}
        />
      </label>
      <p id={`${locationsId}-hint`} className="muted discover-hint">
        One per line, for example Boston, MA.
      </p>
      <label className="field-inline">
        <input
          type="checkbox"
          checked={remoteOk}
          onChange={(e) => setRemoteOk(e.target.checked)}
        />
        <span>Include remote jobs even when the location does not match</span>
      </label>
      {loaded ? (
        <>
          <label className="field">
            <span>Most new jobs to add per search</span>
            <input
              type="number"
              inputMode="numeric"
              min={1}
              step={1}
              value={limit}
              onChange={(e) => setLimit(e.target.value)}
              aria-describedby={`${ids}-limit-hint`}
            />
          </label>
          <p id={`${ids}-limit-hint`} className="muted discover-hint">
            Shared across all your boards, one job from each in turn. If a search says more matching jobs
            are waiting, raise this to get them all at once.
          </p>
        </>
      ) : null}

      <div className="discover-form-actions">
        <Button
          aria-disabled={canSave ? undefined : "true"}
          aria-describedby={
            loaded === null ? (loadError ? loadErrorId : loadingId) : undefined
          }
          onClick={() => {
            if (canSave) void handleSave();
          }}
        >
          {saving ? "Saving filters…" : "Save filters"}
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
