import type { CompanyRole, ReferralStage } from "../../api/companyRoles";
import type { FitRequirement } from "../../api/types";

/** Roles still listed, split by what the shortlist does with them. */
export interface RoleGroups {
  /** Kept and scored, best first. */
  ranked: CompanyRole[];
  /** Kept, not scored yet (or scoring failed). */
  unscored: CompanyRole[];
  /** Set aside by the title screen. */
  setAside: CompanyRole[];
  /** No longer listed by the company. */
  gone: CompanyRole[];
}

export function isKept(role: CompanyRole): boolean {
  return role.screen_reason === null || role.included;
}

export function requiredGaps(role: Pick<CompanyRole, "fit">): FitRequirement[] {
  return (role.fit?.missing_requirements ?? []).filter((r) => r.importance === "required");
}

export function preferredGaps(role: Pick<CompanyRole, "fit">): FitRequirement[] {
  return (role.fit?.missing_requirements ?? []).filter((r) => r.importance !== "required");
}

/**
 * Order for the shortlist: which roles to send a referrer first.
 *
 * A higher fit score first; at the same score, the role with fewer unmet
 * required items, since a referral cannot carry you past a hard filter; then
 * a role you have not applied to, since a referral counts most before an
 * application exists; then the newer posting.
 */
export function referralRank(a: CompanyRole, b: CompanyRole): number {
  const score = (b.fit?.score ?? -1) - (a.fit?.score ?? -1);
  if (score !== 0) return score;
  const required = requiredGaps(a).length - requiredGaps(b).length;
  if (required !== 0) return required;
  const applied = Number(Boolean(a.history?.applied_at)) - Number(Boolean(b.history?.applied_at));
  if (applied !== 0) return applied;
  return (b.posted_at ?? "").localeCompare(a.posted_at ?? "");
}

export function groupRoles(roles: CompanyRole[]): RoleGroups {
  const groups: RoleGroups = { ranked: [], unscored: [], setAside: [], gone: [] };
  for (const role of roles) {
    if (role.gone_at) groups.gone.push(role);
    else if (!isKept(role)) groups.setAside.push(role);
    else if (role.fit) groups.ranked.push(role);
    else groups.unscored.push(role);
  }
  groups.ranked.sort(referralRank);
  groups.unscored.sort((a, b) => a.title.localeCompare(b.title));
  groups.setAside.sort((a, b) => a.title.localeCompare(b.title));
  return groups;
}

/** What a referrer needs to find the role in their company's system. */
export function referralNote(role: CompanyRole): string {
  const head = [role.company, role.external_job_id, role.title, role.location]
    .filter((part): part is string => Boolean(part && part.trim()))
    .join(" · ");
  return `${head}\n${role.url}`;
}

export const VERDICT_WORDS: Record<string, string> = {
  strong: "Strong fit",
  possible: "Possible fit",
  stretch: "Stretch",
  skip: "Skip",
};

const STATUS_WORDS: Record<string, string> = {
  draft: "Draft started",
  generated: "Draft started",
  approved: "Draft ready",
  submitted: "Applied",
  response_received: "Heard back",
  interview: "Interviewing",
  offer: "Offer",
  rejected: "Rejected",
  withdrawn: "Withdrawn",
};

/** "Applied Dec 14 · Rejected", or null when you have no history with the role. */
export function historyText(role: CompanyRole): string | null {
  const history = role.history;
  if (!history) return null;
  const status = history.application_status ? STATUS_WORDS[history.application_status] ?? history.application_status : null;
  const applied = history.applied_at
    ? `Applied ${new Date(history.applied_at).toLocaleDateString(undefined, { day: "numeric", month: "short" })}`
    : null;
  const parts = [applied, status && status !== "Applied" ? status : null].filter(Boolean);
  return parts.length ? parts.join(" · ") : "In your jobs";
}

/** Kept roles that a "Score" press would queue: unscored, or scored before your files changed. */
export function scorableCount(roles: CompanyRole[], inputsChangedAt: string | null): number {
  const changed = inputsChangedAt ? Date.parse(inputsChangedAt) : NaN;
  return roles.filter(
    (role) =>
      !role.gone_at &&
      isKept(role) &&
      role.has_description &&
      (!role.fit || (!Number.isNaN(changed) && Date.parse(role.fit.scored_at) < changed)),
  ).length;
}

/** The referral stages in the order they usually go, with their words. */
export const REFERRAL_STAGES: { value: ReferralStage; label: string }[] = [
  { value: "picked", label: "Picked" },
  { value: "asked", label: "Asked for a referral" },
  { value: "referred", label: "Referred" },
  { value: "dropped", label: "Not pursuing" },
];

export function stageLabel(stage: ReferralStage | null): string {
  return REFERRAL_STAGES.find((s) => s.value === stage)?.label ?? "Not picked";
}

/**
 * Your picks, in the order to act on them: those still moving first (in
 * stage order, so a role waiting on your referrer sits after one you have
 * not asked about yet), "Not pursuing" last; the latest change first within
 * a stage.
 */
export function sortPicks(picks: CompanyRole[]): CompanyRole[] {
  const order = (role: CompanyRole) => REFERRAL_STAGES.findIndex((s) => s.value === role.referral_stage);
  return [...picks].sort(
    (a, b) => order(a) - order(b) || (b.referral_stage_at ?? "").localeCompare(a.referral_stage_at ?? ""),
  );
}
