import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import {
  getFitBatch,
  listCompanies,
  listCompanyRoles,
  listReferralPicks,
  scanCompany,
  scoreCompanyRoles,
  setRoleIncluded,
  updateRole,
} from "../../api/companyRoles";
import type { CompanyRole, CompanySummary, FitBatchStatus, RoleUpdate } from "../../api/companyRoles";
import { extractApiDetail } from "../../lib/api-errors";
import { ExtensionMissing, scanCompanyWorkday } from "../../lib/extensionBridge";
import { Dealbreakers, Reasons, RequirementChecklist } from "../jobs/JobFitCard";
import { Button, EmptyState } from "../ui";
import { DiscoverSection } from "./DiscoverSection";
import { ReferralTracker, RoleJobAction } from "./ReferralTracker";
import {
  groupRoles,
  historyText,
  preferredGaps,
  referralNote,
  requiredGaps,
  scorableCount,
  sortPicks,
  stageLabel,
} from "./referralModel";

const POLL_MS = 3000;
const VERDICT_WORDS: Record<string, string> = {
  strong: "Strong fit",
  possible: "Possible fit",
  stretch: "Stretch",
  skip: "Skip",
};

function plural(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

function shortDate(iso: string | null) {
  if (!iso) return "";
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? ""
    : date.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/**
 * A company's referral shortlist: every open role it lists in your places,
 * scored against your files, best first, with what a referrer needs.
 */
export function ReferralsSection() {
  const ids = useId();
  const [companies, setCompanies] = useState<CompanySummary[] | null>(null);
  const [company, setCompany] = useState("");
  const [roles, setRoles] = useState<CompanyRole[] | null>(null);
  const [picks, setPicks] = useState<CompanyRole[]>([]);
  const [batch, setBatch] = useState<FitBatchStatus | null>(null);
  const [busy, setBusy] = useState<"scan" | "score" | null>(null);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);
  const lastDone = useRef<number | null>(null);

  const selected = companies?.find((c) => c.key === company) ?? null;

  const loadRoles = useCallback(async (key: string) => {
    if (!key) return;
    try {
      setRoles(await listCompanyRoles(key));
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.all([listCompanies(), getFitBatch(), listReferralPicks()])
      .then(([list, current, picked]) => {
        if (cancelled) return;
        setCompanies(list);
        setBatch(current);
        setPicks(picked);
        const first = list.find((c) => c.roles > 0) ?? list[0];
        if (first) setCompany((prev) => prev || first.key);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(extractApiDetail(err));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    setRoles(null);
    void loadRoles(company);
  }, [company, loadRoles]);

  // While a batch runs, follow it and refresh the list as scores land.
  useEffect(() => {
    if (!batch?.running) return;
    const timer = window.setInterval(() => {
      getFitBatch()
        .then((next) => {
          setBatch(next);
          const settled = next.done + next.failed.length;
          if (lastDone.current !== settled) {
            lastDone.current = settled;
            void loadRoles(company);
          }
        })
        .catch(() => {
          // The next tick tries again.
        });
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [batch?.running, company, loadRoles]);

  async function scan() {
    if (!selected || busy) return;
    setBusy("scan");
    setError(null);
    setStatus(`Reading ${selected.company}'s open roles…`);
    const lines: string[] = [];
    try {
      const result = await scanCompany(selected.key);
      for (const r of result.results) {
        if (r.error) lines.push(`A board could not be read: ${r.error}`);
      }
      const listed = result.results.reduce((n, r) => n + (r.listed ?? 0), 0);
      if (result.results.length) lines.push(`${plural(listed, "role")} listed in your places.`);
      if (result.browser_source_ids.length) {
        setStatus(`Reading ${selected.company}'s Workday site through the browser extension. This takes a few minutes…`);
        try {
          const read = await scanCompanyWorkday(selected.key);
          lines.push(`Workday: ${plural(read.listed, "role")} listed.`);
          if (read.stopped.length) lines.push("Workday turned the browser away part way; try again later.");
          for (const e of read.errors) lines.push(`Workday: ${e}`);
        } catch (err: unknown) {
          lines.push(
            err instanceof ExtensionMissing
              ? "Workday was not read: the browser extension did not answer. Install or reload it, then scan again."
              : `Workday was not read: ${err instanceof Error ? err.message : String(err)}`,
          );
        }
      }
      await loadRoles(selected.key);
      setCompanies(await listCompanies());
      setStatus(lines.join(" "));
    } catch (err: unknown) {
      setStatus("");
      setError(extractApiDetail(err));
    } finally {
      setBusy(null);
    }
  }

  async function score() {
    if (!selected || busy || running || toScore === 0) return;
    setBusy("score");
    setError(null);
    try {
      const next = await scoreCompanyRoles(selected.key);
      lastDone.current = next.done + next.failed.length;
      setBatch(next);
      setStatus(next.running ? "" : "Nothing to score: every kept role already has a current score.");
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    } finally {
      setBusy(null);
    }
  }

  async function include(role: CompanyRole, included: boolean) {
    try {
      const updated = await setRoleIncluded(role.id, included);
      setRoles((prev) => (prev ?? []).map((r) => (r.id === updated.id ? updated : r)));
      setStatus(included ? `Put ${role.title} back on the shortlist.` : `Set ${role.title} aside.`);
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    }
  }

  async function track(role: CompanyRole, update: RoleUpdate) {
    setError(null);
    try {
      const updated = await updateRole(role.id, update);
      setRoles((prev) => prev && prev.map((r) => (r.id === updated.id ? updated : r)));
      setPicks((prev) => {
        const rest = prev.filter((r) => r.id !== updated.id);
        return updated.referral_stage ? [updated, ...rest] : rest;
      });
      if ("referral_stage" in update) {
        setStatus(
          update.referral_stage
            ? `${updated.title}: ${stageLabel(updated.referral_stage)}.`
            : `Took ${updated.title} off your picks.`,
        );
      } else {
        setStatus(`Saved your note on ${updated.title}.`);
      }
    } catch (err: unknown) {
      setError(extractApiDetail(err));
    }
  }

  async function copy(role: CompanyRole) {
    try {
      await navigator.clipboard.writeText(referralNote(role));
      setStatus(`Copied ${role.title} for your referrer.`);
    } catch {
      setError("Could not copy. Select the role's id and link by hand.");
    }
  }

  const groups = useMemo(() => groupRoles(roles ?? []), [roles]);
  const toScore = scorableCount(roles ?? [], batch?.jobs.inputs_changed_at ?? null);
  const running = batch?.running ?? false;
  const progress = running && batch
    ? `Scoring ${batch.done + batch.failed.length + 1} of ${batch.total}${batch.current ? `: ${batch.current.title}` : ""}…`
    : "";

  return (
    <DiscoverSection
      title="Referral shortlist"
      description="Every open role a watched company lists in your places, scored against your files, so you can ask someone there to refer you for the best one. Nothing here enters your review list."
    >
      {companies === null && !error ? <p>Loading…</p> : null}
      {companies && companies.length === 0 ? (
        <EmptyState
          title="No companies on your watchlist"
          description="Add a company's board on the Boards tab first."
        />
      ) : null}

      {picks.length > 0 ? (
        <section className="referral-picks" aria-labelledby={`${ids}-picks`}>
          <h4 id={`${ids}-picks`} className="referral-subhead">
            Your picks ({picks.length})
          </h4>
          <ul className="referral-pick-list">
            {sortPicks(picks).map((role) => (
              <li key={role.id} className="referral-pick">
                <div className="referral-main">
                  <p className="referral-title">
                    <a href={role.url} target="_blank" rel="noreferrer">
                      {role.title}
                    </a>
                  </p>
                  <p className="referral-meta">
                    {[
                      role.company,
                      role.external_job_id,
                      role.fit ? `fit ${role.fit.score}` : "not scored",
                      role.gone_at ? "no longer listed" : null,
                      historyText(role),
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                  {role.referral_note ? <p className="referral-pick-note">{role.referral_note}</p> : null}
                </div>
                <div className="referral-item-actions">
                  <ReferralTracker role={role} onUpdate={track} />
                  <RoleJobAction role={role} onError={setError} />
                </div>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {companies && companies.length > 0 ? (
        <div className="referral-bar">
          <label className="field referral-company" htmlFor={`${ids}-company`}>
            <span>Company</span>
            <select id={`${ids}-company`} value={company} onChange={(e) => setCompany(e.target.value)}>
              {companies.map((c) => (
                <option key={c.key} value={c.key}>
                  {c.roles ? `${c.company} (${plural(c.roles, "role")})` : c.company}
                </option>
              ))}
            </select>
          </label>
          <div className="referral-actions">
            <Button
              variant="secondary"
              onClick={() => void scan()}
              aria-disabled={busy !== null ? "true" : undefined}
            >
              {busy === "scan" ? "Scanning…" : `Scan ${selected?.company ?? ""}`}
            </Button>
            <Button
              onClick={() => void score()}
              aria-disabled={busy !== null || running || toScore === 0 ? "true" : undefined}
            >
              {running ? "Scoring…" : `Score ${plural(toScore, "role")}`}
            </Button>
          </div>
        </div>
      ) : null}

      {selected ? (
        <p className="referral-scope muted">
          {selected.sources.length
            ? `Reads ${selected.sources
                .map((s) => (s.browser ? `${s.board_token} (through the browser extension)` : s.board_token))
                .join(" and ")}, every role in your places, without your keyword filter.`
            : null}
          {selected.last_seen_at ? ` Last scanned ${shortDate(selected.last_seen_at)}.` : " Not scanned yet."}
        </p>
      ) : null}

      <p role="status" className="discover-status">
        {progress || status}
      </p>
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}
      {batch && !running && batch.failed.length > 0 ? (
        <details className="referral-failed">
          <summary>{plural(batch.failed.length, "role")} could not be scored</summary>
          <ul>
            {batch.failed.map((f) => (
              <li key={`${f.kind}-${f.id}`}>
                {f.title}: {f.error}
              </li>
            ))}
          </ul>
        </details>
      ) : null}

      {roles && roles.length === 0 ? (
        <p className="muted">No roles yet. Scan {selected?.company ?? "the company"} to list its open roles.</p>
      ) : null}

      {roles && roles.length > 0 ? (
        <>
          <p className="referral-counts">
            {plural(groups.ranked.length + groups.unscored.length, "role")} on the shortlist ·{" "}
            {groups.ranked.length} scored · {groups.setAside.length} set aside by title
            {groups.gone.length ? ` · ${groups.gone.length} no longer listed` : ""}
          </p>

          {groups.ranked.length > 0 ? (
            <ol className="referral-list">
              {groups.ranked.map((role) => (
                <RankedRole key={role.id} role={role} onCopy={copy} onTrack={track} onError={setError} />
              ))}
            </ol>
          ) : null}

          {groups.unscored.length > 0 ? (
            <>
              <h4 className="referral-subhead">Not scored yet</h4>
              <ul className="referral-plain">
                {groups.unscored.map((role) => (
                  <li key={role.id}>
                    <a href={role.url} target="_blank" rel="noreferrer">
                      {role.title}
                    </a>
                    <span className="muted">
                      {" "}
                      · {role.location ?? ""}
                      {role.fit_scoring ? " · scoring…" : ""}
                      {!role.has_description ? " · description not read yet" : ""}
                      {role.fit_scoring_error ? ` · ${role.fit_scoring_error}` : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          ) : null}

          {groups.setAside.length > 0 ? (
            <details className="referral-aside">
              <summary>Set aside by title ({groups.setAside.length})</summary>
              <ul className="referral-plain">
                {groups.setAside.map((role) => (
                  <li key={role.id}>
                    <span>{role.title}</span>
                    <span className="muted"> · {role.screen_reason}</span>{" "}
                    <Button variant="ghost" size="sm" onClick={() => void include(role, true)}>
                      Put back
                    </Button>
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </>
      ) : null}
    </DiscoverSection>
  );
}

interface RankedRoleProps {
  role: CompanyRole;
  onCopy: (role: CompanyRole) => void;
  onTrack: (role: CompanyRole, update: RoleUpdate) => Promise<void>;
  onError: (message: string) => void;
}

function RankedRole({ role, onCopy, onTrack, onError }: RankedRoleProps) {
  const fit = role.fit!;
  const required = requiredGaps(role);
  const preferred = preferredGaps(role);
  const history = historyText(role);
  return (
    <li className="referral-item">
      <div className={`referral-score referral-score-${fit.verdict}`} aria-label={`Fit ${fit.score} of 100`}>
        {fit.score}
      </div>
      <div className="referral-main">
        <p className="referral-title">
          <a href={role.url} target="_blank" rel="noreferrer">
            {role.title}
          </a>
        </p>
        <p className="referral-meta">
          {VERDICT_WORDS[fit.verdict] ?? fit.verdict} · {role.external_job_id}
          {role.location ? ` · ${role.location}` : ""}
          {history ? (
            <>
              {" · "}
              <strong className="referral-history">{history}</strong>
            </>
          ) : null}
        </p>
        <p className="referral-gaps">
          {required.length
            ? `Missing required: ${required.map((r) => r.skill).join(", ")}`
            : "Meets every required item"}
          {preferred.length ? ` · Missing preferred: ${preferred.map((r) => r.skill).join(", ")}` : ""}
          {` · ${plural(fit.matched_requirements.length, "match", "matches")}`}
        </p>
        {fit.reasons[0] ? <p className="referral-reason">{fit.reasons[0]}</p> : null}
        <details className="referral-details">
          <summary>
            {required.length + preferred.length
              ? `What the ${plural(required.length + preferred.length, "gap")} ${required.length + preferred.length === 1 ? "is" : "are"}`
              : "Every requirement"}
          </summary>
          <div className="referral-details-body">
            <Dealbreakers fit={fit} />
            <RequirementChecklist fit={fit} />
            <Reasons reasons={fit.reasons} />
            {role.referral_stage ? <ReferralTracker role={role} onUpdate={onTrack} withNote /> : null}
          </div>
        </details>
      </div>
      <div className="referral-item-actions">
        <ReferralTracker role={role} onUpdate={onTrack} />
        {role.referral_stage || role.history?.job_id ? <RoleJobAction role={role} onError={onError} /> : null}
        <Button variant="secondary" size="sm" onClick={() => onCopy(role)}>
          Copy for referrer
        </Button>
      </div>
    </li>
  );
}
