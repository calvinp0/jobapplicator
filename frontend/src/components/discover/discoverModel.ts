import { ApiError } from "../../api";
import type {
  DiscoveryCaptureMethod,
  DiscoveryProvider,
  DiscoveryRun,
  DiscoveryRunTrigger,
  DiscoverySource,
  DiscoverySourceResult,
  JobCapture,
} from "../../api";
import { extractApiDetail } from "../../lib/api-errors";
import { parseTimestamp } from "../../lib/workflow";

/** The `capture_method` values software files into the Discover inbox. */
export const DISCOVERED_METHODS: readonly DiscoveryCaptureMethod[] = [
  "ats_board_poll",
  "aggregator_search",
  "gmail_job_alert",
  "operator_import",
  "chat_share",
  "job_site_page",
];

const SOURCE_LABELS: Record<DiscoveryCaptureMethod, string> = {
  ats_board_poll: "Watched board",
  aggregator_search: "JSearch search",
  gmail_job_alert: "Job alert email",
  operator_import: "Imported",
  chat_share: "WhatsApp group",
  job_site_page: "Jobify",
};

/** Where a posting came from, from its `capture_method`. */
export function sourceLabel(method: string): string {
  return SOURCE_LABELS[method as DiscoveryCaptureMethod] ?? "Other source";
}

function capturedTime(capture: JobCapture): number {
  const parsed = parseTimestamp(capture.captured_at ?? capture.created_at);
  return parsed ? parsed.getTime() : 0;
}

/**
 * Captures that software filed (a board run, an alert check or an import) and
 * that still wait for a decision: unconfirmed and not dismissed, newest first.
 * Captures made by hand are not listed.
 */
export function discoveredInbox(captures: JobCapture[]): JobCapture[] {
  return captures
    .filter(
      (c) =>
        (DISCOVERED_METHODS as readonly string[]).includes(c.capture_method) &&
        !c.user_confirmed &&
        !c.dismissed_at &&
        !c.gone_at,
    )
    .sort((a, b) => capturedTime(b) - capturedTime(a));
}

/** One entry per non-blank line. Lines, not commas: "Boston, MA" is one value. */
export function parseLines(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

export function joinLines(values: string[]): string {
  return values.join("\n");
}

const PROVIDER_LABELS: Record<DiscoveryProvider, string> = {
  greenhouse: "Greenhouse",
  lever: "Lever",
  ashby: "Ashby",
  workday: "Workday",
  comeet: "Comeet",
  eightfold: "Careers site",
  amazon: "Amazon jobs",
  jsearch: "JSearch",
  wpjobmanager: "Job board",
  deloitte: "Careers site",
};

/** Board providers by name; the two capture-method providers by their source. */
export function providerLabel(provider: string): string {
  return (
    PROVIDER_LABELS[provider as DiscoveryProvider] ??
    SOURCE_LABELS[provider as DiscoveryCaptureMethod] ??
    provider
  );
}

/** A JSearch search's country and query, from its `<country>:<query>` token. */
export function jsearchParts(token: string): { country: string; query: string } {
  const at = token.indexOf(":");
  return at < 0
    ? { country: "", query: token }
    : { country: token.slice(0, at).toUpperCase(), query: token.slice(at + 1) };
}

/** Provider and board token of a watched board, with the masked token if it has one. */
export function sourceMeta(
  source: Pick<DiscoverySource, "provider" | "board_token" | "api_token_masked">,
): string {
  if (source.provider === "jsearch") {
    const { country, query } = jsearchParts(source.board_token);
    if (query.startsWith("@")) return `JSearch search · jobs at ${query.slice(1)} in ${country} · one request every 3 days`;
    return `JSearch search · “${query}” in ${country} · one request every 3 days`;
  }
  const base = `${providerLabel(source.provider)} · ${source.board_token.replace(/@eu$/, "")}`;
  return source.api_token_masked ? `${base} · token ${source.api_token_masked}` : base;
}

const TRIGGER_LABELS: Record<DiscoveryRunTrigger, string> = {
  manual: "Board check",
  scheduled: "Scheduled board check",
  import: "Import",
  alert_check: "Job-alert check",
};

/** What started a run, in words. */
export function triggerLabel(trigger: string): string {
  return TRIGGER_LABELS[trigger as DiscoveryRunTrigger] ?? "Run";
}

/** Whether a run polled watched boards, as opposed to an alert check or import. */
export function isBoardRun(run: Pick<DiscoveryRun, "trigger">): boolean {
  return run.trigger === "manual" || run.trigger === "scheduled";
}

const RUN_STATUS_LABELS: Record<DiscoveryRun["status"], string> = {
  running: "Running",
  completed: "Completed",
  failed: "Stopped early",
};

export function discoveryRunStatusLabel(status: string): string {
  return RUN_STATUS_LABELS[status as DiscoveryRun["status"]] ?? status;
}

/** The skipped count of an alert check, or null when the run has none. */
export function runSkipped(run: Pick<DiscoveryRun, "source_results">): number | null {
  let total: number | null = null;
  for (const result of run.source_results) {
    if (typeof result.skipped === "number") {
      total = (total ?? 0) + result.skipped;
    }
  }
  return total;
}

/** Provider and token of a board, or only the source of an alert or import. */
export function resultSourceMeta(result: DiscoverySourceResult): string {
  const provider = providerLabel(result.provider);
  if (result.provider === "jsearch" && result.board_token) {
    const { country, query } = jsearchParts(result.board_token);
    return `JSearch · “${query}” in ${country}`;
  }
  return result.board_token ? `${provider} · ${result.board_token}` : provider;
}

const ERROR_KIND_LABELS: Record<string, string> = {
  not_found: "Board not found",
  rate_limited: "Rate limited, try again later",
  needs_browser: "Scanned from the browser extension",
  unavailable: "Board unavailable",
  bad_payload: "Unexpected response",
  invalid_source: "Invalid board",
  needs_key: "No JSearch key: add yours in Settings",
  key_rejected: "JSearch refused the key: check it in Settings",
};

/** Plain-language label for a run error; unknown kinds get a generic label. */
export function errorKindLabel(kind: string | null | undefined): string {
  if (!kind) return "Error";
  return ERROR_KIND_LABELS[kind] ?? "Could not check this board";
}

/** "1 board", "2 boards". */
export function plural(count: number, singular: string, pluralForm?: string) {
  return `${count} ${count === 1 ? singular : (pluralForm ?? `${singular}s`)}`;
}

/** The sentence announced when a run finishes. */
export function runSummaryText(totals: {
  created: number;
  sources: number;
  errors: number;
}): string {
  const found = `Found ${plural(totals.created, "new job")} from ${plural(
    totals.sources,
    "board",
  )}`;
  if (totals.errors === 0) return `${found}.`;
  const errors =
    totals.errors === 1
      ? "1 board had an error"
      : `${totals.errors} boards had errors`;
  return `${found}; ${errors}.`;
}

/** Boards a board run leaves to the browser extension (Workday). */
export function browserBoards(run: Pick<DiscoveryRun, "source_results">): number {
  return run.source_results.filter((r) => r.error_kind === "needs_browser").length;
}

/**
 * What a board run found: new jobs, what the cap left for the next run, and
 * boards with real errors. Workday boards, which only the browser extension
 * can read, are not errors; ``workday`` says what the extension did with them.
 */
export function boardRunSummary(run: DiscoveryRun, workday: string | null): string {
  const inBrowser = browserBoards(run);
  if (run.source_results.length === 0) {
    return ["Every board was read in the last day, so none was read again.", workday].filter(Boolean).join(" ");
  }
  const parts = [
    runSummaryText({
      created: run.totals.created,
      sources: run.totals.sources - inBrowser,
      errors: run.totals.errors - inBrowser,
    }),
  ];
  if (run.totals.over_limit > 0) {
    parts.push(
      `${plural(run.totals.over_limit, "more matching job")} ${run.totals.over_limit === 1 ? "waits" : "wait"} for the next search. To add them all at once, raise the limit in Filters.`,
    );
  }
  if (workday) parts.push(workday);
  return parts.join(" ");
}

/** The sentence announced when an alert check finishes. */
export function alertCheckSummaryText(run: DiscoveryRun): string {
  const found = `Found ${plural(run.totals.created, "new job")} in job-alert emails`;
  const skipped = runSkipped(run);
  if (!skipped) return `${found}.`;
  const had =
    skipped === 1
      ? "1 job link had no title and was skipped"
      : `${skipped} job links had no title and were skipped`;
  return `${found}; ${had}.`;
}

/** What a person can start from the Discover page. */
export type DiscoveryAction = "boards" | "alerts";

export interface DiscoveryActionError {
  text: string;
  /** Where in the app the person can fix it, when there is such a place. */
  settingsLink?: { to: string; label: string };
}

export const GMAIL_NOT_SET_UP = "Gmail is not set up yet.";

export const UNREACHABLE_MESSAGE =
  "Could not reach the JobApplicator server. Check that it is running, then try again.";

function detailOf(err: ApiError): Record<string, unknown> | null {
  const body = err.body;
  if (!body || typeof body !== "object" || !("detail" in body)) return null;
  const detail = (body as { detail: unknown }).detail;
  return detail && typeof detail === "object" && !Array.isArray(detail)
    ? (detail as Record<string, unknown>)
    : null;
}

/**
 * What to show when starting a run fails. A request that never got an answer
 * gets a plain sentence rather than the browser's own text. For the alert
 * check, a 409 is a busy server when its detail has `run_id`, Gmail that is
 * not configured when it has `missing`, and otherwise Gmail that is not
 * connected.
 */
export function discoveryActionError(
  err: unknown,
  action: DiscoveryAction,
): DiscoveryActionError {
  if (!(err instanceof ApiError)) return { text: UNREACHABLE_MESSAGE };
  if (action === "alerts" && err.status === 409) {
    const detail = detailOf(err);
    if (detail && "run_id" in detail) return { text: extractApiDetail(err) };
    if (detail && "missing" in detail) {
      return {
        text: GMAIL_NOT_SET_UP,
        settingsLink: { to: "/settings", label: "Set up Gmail in Settings" },
      };
    }
    return {
      text: "Gmail is not connected.",
      settingsLink: { to: "/settings", label: "Connect Gmail in Settings" },
    };
  }
  return { text: extractApiDetail(err) };
}

/** Name of a posting for accessible labels: "Senior Engineer at Example Corp". */
export function jobLabel(
  capture: Pick<JobCapture, "title" | "company">,
): string {
  const title = capture.title?.trim() || "Untitled job";
  const company = capture.company?.trim();
  return company ? `${title} at ${company}` : title;
}

/** The posting page to link to; only http(s) URLs are ever linked. */
export function postingUrl(capture: JobCapture): string | null {
  for (const candidate of [
    capture.canonical_url,
    capture.external_url,
    capture.source_url,
  ]) {
    if (candidate && /^https?:\/\//i.test(candidate.trim())) {
      return candidate.trim();
    }
  }
  return null;
}

export function hasDescription(capture: JobCapture): boolean {
  return Boolean(capture.description_text?.trim());
}

export function formatWhen(when: Date): string {
  return when.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export function enabledSources(sources: DiscoverySource[]): DiscoverySource[] {
  return sources.filter((s) => s.enabled);
}

/** Read by the browser extension, because the site turns programs away. */
export const readByBrowser = (source: DiscoverySource): boolean =>
  source.browser ?? source.provider === "workday";

/** How many switched-on sources a run reads, and by which route. */
export interface RunScope {
  /** Company boards the backend reads itself. */
  boards: number;
  /** Workday and Microsoft boards, read through the browser extension. */
  workday: number;
  /** JSearch searches, one request each (ADR-016). */
  searches: number;
}

export function runScope(sources: DiscoverySource[]): RunScope {
  const enabled = enabledSources(sources);
  const workday = enabled.filter(readByBrowser).length;
  const searches = enabled.filter((s) => s.provider === "jsearch").length;
  return { boards: enabled.length - workday - searches, workday, searches };
}

/** "105 boards, 2 JSearch searches and 10 boards through the browser extension", leaving out zeros. */
export function scopeText(scope: RunScope): string {
  const parts = [
    scope.boards ? plural(scope.boards, "company board") : "",
    scope.searches ? plural(scope.searches, "JSearch search", "JSearch searches") : "",
    scope.workday ? `${plural(scope.workday, "board")} through the browser extension` : "",
  ].filter(Boolean);
  return parts.length <= 1
    ? (parts[0] ?? "")
    : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
}

export function isErrored(result: DiscoverySourceResult): boolean {
  return Boolean(result.error_kind || result.error);
}

export interface BoardProblem {
  source: DiscoverySource;
  /** The HTTP code the site answered with, when it answered at all. */
  code: number | null;
  hint: string;
}

function problemHint(code: number | null, provider: string): string {
  if (code === 404 || code === 410) {
    return "Nothing is at this address any more. Remove the board, or add the company's new one.";
  }
  if (code === 429) return "The site asked us to slow down. Try again tomorrow.";
  if (code !== null && code >= 500) return "The site itself had a problem. Try again later.";
  if (code !== null && provider !== "jsearch") {
    return "The site refused what is saved for this board. Remove it, then add the company's careers page again.";
  }
  return "";
}

/**
 * The switched-on boards whose last reading failed, and those the browser
 * extension has yet to read: a search notes the second kind as an error too.
 */
export function boardProblems(sources: DiscoverySource[]): { failed: BoardProblem[]; waiting: DiscoverySource[] } {
  const failed: BoardProblem[] = [];
  const waiting: DiscoverySource[] = [];
  for (const source of sources) {
    if (!source.enabled || !source.last_error) continue;
    if (source.browser && source.last_error.includes("turns programs away")) {
      waiting.push(source);
      continue;
    }
    const found = /HTTP (\d{3})/.exec(source.last_error);
    const code = found ? Number(found[1]) : null;
    failed.push({ source, code, hint: problemHint(code, source.provider) });
  }
  return { failed, waiting };
}
