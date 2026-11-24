import type {
  DiscoveryProvider,
  DiscoverySource,
  DiscoverySourceResult,
  JobCapture,
} from "../../api";
import { parseTimestamp } from "../../lib/workflow";

/** The `capture_method` the discovery run stamps on the captures it files. */
export const DISCOVERED_METHOD = "ats_board_poll";

function capturedTime(capture: JobCapture): number {
  const parsed = parseTimestamp(capture.captured_at ?? capture.created_at);
  return parsed ? parsed.getTime() : 0;
}

/**
 * Captures a discovery run filed that still wait for a decision: unconfirmed
 * and not dismissed, newest first.
 */
export function discoveredInbox(captures: JobCapture[]): JobCapture[] {
  return captures
    .filter(
      (c) =>
        c.capture_method === DISCOVERED_METHOD &&
        !c.user_confirmed &&
        !c.dismissed_at,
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
};

export function providerLabel(provider: string): string {
  return PROVIDER_LABELS[provider as DiscoveryProvider] ?? provider;
}

const ERROR_KIND_LABELS: Record<string, string> = {
  not_found: "Board not found",
  rate_limited: "Rate limited, try again later",
  unavailable: "Board unavailable",
  bad_payload: "Unexpected response",
  invalid_source: "Invalid board",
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

export function formatWhen(value: string | null | undefined): string | null {
  const parsed = parseTimestamp(value ?? null);
  if (!parsed) return null;
  return parsed.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export function enabledSources(sources: DiscoverySource[]): DiscoverySource[] {
  return sources.filter((s) => s.enabled);
}

export function isErrored(result: DiscoverySourceResult): boolean {
  return Boolean(result.error_kind || result.error);
}
