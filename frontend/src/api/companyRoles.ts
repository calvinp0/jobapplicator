/**
 * Scoring many postings at once, and a company's referral shortlist: every
 * open role it lists in your places, scored against your files.
 */
import { apiRequest } from "./client";
import type { JobFit } from "./types";

export type BatchKind = "job" | "role" | "capture";

export interface BatchItem {
  kind: BatchKind;
  id: string;
  title: string;
}

export interface FitBatchStatus {
  running: boolean;
  current: BatchItem | null;
  queued: BatchItem[];
  done: number;
  /** Stopped by itself after three failures in a row. */
  halted?: boolean;
  failed: (BatchItem & { error: string })[];
  total: number;
  started_at: string | null;
  finished_at: string | null;
  /** Jobs a batch would take: never scored, or scored before your files changed. */
  jobs: { unscored: number; stale: number; inputs_changed_at: string | null };
}

export type JobBatchScope = "unscored" | "stale";

export function getFitBatch(): Promise<FitBatchStatus> {
  return apiRequest("/fit-batch");
}

/** Queues jobs for scoring, one at a time, in the background. */
export function scoreJobsInBatch(scope: JobBatchScope): Promise<FitBatchStatus> {
  return apiRequest("/fit-batch/jobs", { method: "POST", body: { scope } });
}

/** Drops what is still queued; the posting being scored finishes. */
export function stopFitBatch(): Promise<FitBatchStatus> {
  return apiRequest("/fit-batch", { method: "DELETE" });
}

export interface CompanySourceSummary {
  id: string;
  provider: string;
  board_token: string;
  /** Read by the browser extension (Workday), not by the app. */
  browser: boolean;
}

export interface CompanySummary {
  key: string;
  company: string;
  sources: CompanySourceSummary[];
  roles: number;
  scored: number;
  last_seen_at: string | null;
}

/** Your own history with a role, when one of your jobs is the same posting. */
export interface RoleHistory {
  job_id: string;
  application_status: string | null;
  applied_at: string | null;
}

export interface CompanyRole {
  id: string;
  company: string;
  external_job_id: string;
  provider: string;
  title: string;
  location: string | null;
  url: string;
  posted_at: string | null;
  has_description: boolean;
  /** Why the title screen set the role aside, or null. */
  screen_reason: string | null;
  /** Put back on the shortlist after the title screen set it aside. */
  included: boolean;
  fit: JobFit | null;
  fit_scoring: boolean;
  fit_scoring_error: string | null;
  first_seen_at: string;
  last_seen_at: string;
  gone_at: string | null;
  history: RoleHistory | null;
  /** Where you are with a referral for it; null when you have not picked it. */
  referral_stage: ReferralStage | null;
  referral_stage_at: string | null;
  /** Your own note: who you asked, what they said. */
  referral_note: string | null;
}

export type ReferralStage = "picked" | "asked" | "referred" | "dropped";

/** Send only what changes; ``referral_stage: null`` unpicks the role. */
export interface RoleUpdate {
  included?: boolean;
  referral_stage?: ReferralStage | null;
  referral_note?: string;
}

export interface CompanyScanSourceResult {
  source_id: string;
  error: string | null;
  listed?: number;
  new?: number;
  gone?: number;
  set_aside?: number;
  described?: number;
}

export interface CompanyScanResult {
  results: CompanyScanSourceResult[];
  /** Workday boards for the extension to read. */
  browser_source_ids: string[];
}

export function listCompanies(): Promise<CompanySummary[]> {
  return apiRequest("/company-roles/companies");
}

export function listCompanyRoles(company: string): Promise<CompanyRole[]> {
  return apiRequest(`/company-roles?company=${encodeURIComponent(company)}`);
}

/** Reads the company's boards the app may read itself. */
export function scanCompany(company: string): Promise<CompanyScanResult> {
  return apiRequest("/company-roles/scan", { method: "POST", body: { company } });
}

/** Queues the company's kept roles that have no score, or one older than your files. */
export function scoreCompanyRoles(company: string): Promise<FitBatchStatus> {
  return apiRequest("/company-roles/score", { method: "POST", body: { company } });
}

export function updateRole(roleId: string, update: RoleUpdate): Promise<CompanyRole> {
  return apiRequest(`/company-roles/${roleId}`, { method: "PATCH", body: update });
}

export function setRoleIncluded(roleId: string, included: boolean): Promise<CompanyRole> {
  return updateRole(roleId, { included });
}

/** Every role you picked for a referral, across companies, newest change first. */
export function listReferralPicks(): Promise<CompanyRole[]> {
  return apiRequest("/company-roles/picks");
}

/** Makes the role one of your jobs (or finds the one it already is), to tailor for it. */
export function makeJobFromRole(roleId: string): Promise<{ job_id: string; made: boolean }> {
  return apiRequest(`/company-roles/${roleId}/job`, { method: "POST" });
}
