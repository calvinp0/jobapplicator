import type { Introduction, IntroductionStatus } from "../../api/introductions";

export const STATUS_OPTIONS: { value: IntroductionStatus; label: string }[] = [
  { value: "to_ask", label: "To ask" },
  { value: "asked", label: "Asked" },
  { value: "introduced", label: "Introduced" },
  { value: "no", label: "No luck" },
];

/** The most people to ask one connection about in one message. */
export const ASK_AT_ONCE = 5;

/** After this many days without an answer, a reminder is fair. */
export const NUDGE_AFTER_DAYS = 7;

const FIELDS: [RegExp, string][] = [
  [/\b(ml|ai|machine learning|deep learning|algorithm\w*|computer vision|llm|mlops)\b/i, "machine learning"],
  [/\b(devops|sre|infrastructure|platform|cloud|reliability)\b/i, "devops"],
  [/\bdata\b/i, "data"],
];

/** The word to search people by, from the job's title. */
export function searchField(jobTitle: string): string {
  return FIELDS.find(([pattern]) => pattern.test(jobTitle))?.[1] ?? "software";
}

/** Quoted, because LinkedIn otherwise shows people who match any other word. */
const exactly = (company: string) => `"${company.replace(/"/g, " ").trim()}"`;

/**
 * LinkedIn's own people search: second-degree connections who mention the
 * company and the field. It opens in the user's browser; the app never
 * requests it (ADR-014, ADR-019). `connectionOf` limits it to the connections
 * of one person, by LinkedIn's id for them, and leaves the field out: they are
 * few, and a common word like "software" crowds out the company.
 */
export function peopleSearchUrl(company: string, jobTitle: string, connectionOf?: string): string {
  const query = new URLSearchParams({
    keywords: connectionOf ? exactly(company) : `${exactly(company)} ${searchField(jobTitle)}`,
    network: '["S"]',
    ...(connectionOf ? { origin: "FACETED_SEARCH", connectionOf: JSON.stringify([connectionOf]) } : {}),
  });
  return `https://www.linkedin.com/search/results/people/?${query}`;
}

const firstName = (name: string) => name.trim().split(/\s+/)[0] ?? "";

const listed = (items: string[]) =>
  items.length <= 1 ? (items[0] ?? "") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;

const roleLines = (rows: Introduction[]) => {
  const seen = new Set<string>();
  return rows.flatMap((row) => {
    if (!row.job_title || seen.has(row.job_id ?? "")) return [];
    seen.add(row.job_id ?? "");
    return [`${row.job_title} at ${row.company}${row.job_url ? `\n${row.job_url}` : ""}`];
  });
};

/** The same search for the user's own connections, in any job there. */
export function ownPeopleSearchUrl(company: string): string {
  const query = new URLSearchParams({ keywords: exactly(company), network: '["F"]' });
  return `https://www.linkedin.com/search/results/people/?${query}`;
}

/** A message to one connection about everything you want to ask them. */
export function askMessage(rows: Introduction[]): string {
  if (!rows.length) return "";
  const own = rows.filter((r) => r.direct);
  const named = rows.filter((r) => !r.direct && r.employee_name);
  const open = [...new Set(rows.filter((r) => !r.direct && !r.employee_name).map((r) => r.company))];
  const parts = [`Hi ${firstName(rows[0].connector_name)}, hope you're doing well.`];
  if (own.length) {
    parts.push(`I'm looking at a role at ${listed([...new Set(own.map((r) => r.company))])}, where you work. Would you be open to a quick chat about it, or to referring me if you think it fits?`);
  }
  if (named.length) {
    parts.push(
      `I saw you're connected to ${listed(named.map((r) => `${r.employee_name} at ${r.company}`))}. Would you be comfortable introducing me?`,
    );
  }
  if (open.length) {
    const start = named.length || own.length ? "Do you also know" : "I'm interested in working at " + listed(open) + ". Do you know";
    parts.push(named.length || own.length ? `${start} anyone in software or machine learning at ${listed(open)}?` : `${start} anyone there in software or machine learning who you could introduce me to?`);
  }
  const roles = roleLines(rows);
  if (roles.length) parts.push(`${roles.length === 1 ? "This is the role" : "These are the roles"}:\n${roles.join("\n")}`);
  parts.push("I can send my resume and a short note you can forward. No problem at all if not. Thank you!");
  return parts.join("\n\n");
}

export function daysSince(iso: string, now = Date.now()): number {
  const at = new Date(iso).getTime();
  return Number.isNaN(at) ? 0 : Math.max(0, Math.floor((now - at) / 86_400_000));
}

export const needsNudge = (row: Introduction, now = Date.now()) =>
  row.status === "asked" && daysSince(row.status_at, now) >= NUDGE_AFTER_DAYS;

export interface Connector {
  name: string;
  rows: Introduction[];
  /** Companies this person can help with, "No luck" ones left out. */
  companies: string[];
  /** What the next message covers: named people first, a few at a time. */
  toAsk: Introduction[];
  /** How many more wait for a later message. */
  waiting: number;
}

/** Your asks grouped by the person you write to, most companies first. */
export function connectors(rows: Introduction[]): Connector[] {
  const people = new Map<string, Introduction[]>();
  for (const row of rows) {
    const key = row.connector_name.trim().toLowerCase();
    people.set(key, [...(people.get(key) ?? []), row]);
  }
  return [...people.values()]
    .map((mine) => {
      const open = mine.filter((r) => r.status === "to_ask");
      const byName = [...open.filter((r) => r.employee_name), ...open.filter((r) => !r.employee_name)];
      return {
        name: mine[0].connector_name,
        rows: mine,
        companies: [...new Set(mine.filter((r) => r.status !== "no").map((r) => r.company))],
        toAsk: byName.slice(0, ASK_AT_ONCE),
        waiting: Math.max(0, byName.length - ASK_AT_ONCE),
      };
    })
    .sort((a, b) => b.companies.length - a.companies.length || a.name.localeCompare(b.name));
}
