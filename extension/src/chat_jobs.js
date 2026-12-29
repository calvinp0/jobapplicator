// Jobs in the WhatsApp Web chat the user has open. Nothing here clicks,
// scrolls or sends anything there: it reads the messages already on the page,
// on a press of the popup's button, and keeps a title and a link per job.
// Senders, phone numbers and the rest of the messages stay on the page.
import { readerFor, Stopped, PAUSE_MS } from "./scan_common.js";

const JOB_HOST = /(^|\.)(greenhouse\.io|lever\.co|ashbyhq\.com|comeet\.com|myworkdayjobs\.com|smartrecruiters\.com|workable\.com|bamboohr\.com|teamtailor\.com)$/i;
const JOB_WORD = /job|career|position|vacanc|opening|requisition/i;
const PHONE = /\+?\d[\d\s().-]{7,}\d/;
const LINK = /https?:\/\/[^\s<>"']+/g;

const parse = (url) => {
  try {
    return new URL(url);
  } catch {
    return null;
  }
};

/** ``"job"``, ``"open"`` (only the user can read it) or ``""`` (no job). */
export function linkKind(url) {
  const at = parse(url);
  if (!at) return "";
  const host = at.hostname.toLowerCase();
  if (host === "lnkd.in") return "open";
  if (host === "linkedin.com" || host.endsWith(".linkedin.com")) return /^\/jobs\/view\//.test(at.pathname) ? "job" : "open";
  const depth = at.pathname.split("/").filter(Boolean).length;
  if (JOB_HOST.test(host)) return depth >= 2 ? "job" : "";
  // A careers page as a whole is not one job.
  return JOB_WORD.test(host + at.pathname) && (depth >= 2 || at.search.length > 1) ? "job" : "";
}

/** A message's text as shown, with each link's full address in its place. */
export function messageText(root) {
  let text = "";
  const walk = (node) => {
    if (node.nodeType === 3) {
      text += node.nodeValue;
      return;
    }
    if (node.nodeType !== 1) return;
    const tag = node.tagName;
    if (tag === "BR") text += "\n";
    else if (tag === "A" && /^https?:/i.test(node.getAttribute("href") || "")) {
      text += ` ${node.getAttribute("href")}${/…\s*$/.test(node.textContent) ? "…" : ""} `;
    } else {
      const block = /^(DIV|P|LI|UL|OL)$/.test(tag);
      if (block) text += "\n";
      node.childNodes.forEach(walk);
      if (block) text += "\n";
    }
  };
  walk(root);
  return text;
}

const cleanTitle = (line) => {
  const title = line
    .replace(/^[^\p{L}\p{N}]+/u, "")
    // The time WhatsApp prints beside a message is not part of it.
    .replace(/(^|\s)\d{1,2}:\d{2}(\s*[ap]m)?$/i, "")
    .replace(/[\s:|*_~\-–—>👇]+$/u, "")
    .replace(/\s+/g, " ")
    .trim();
  // Nor is the site's name, which a link's preview shows on a line of its own.
  const site = /^[a-z0-9-]+(\.[a-z0-9-]+)+$/i.test(title);
  return title.length > 200 || site || PHONE.test(title) ? "" : title;
};

const slug = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "");

/** The line the address spells out: ".../senior-ai-researcher/2B" names its job. */
function titleNamed(lines, url) {
  let path = parse(url)?.pathname || "";
  try {
    path = decodeURI(path);
  } catch {
    // Badly escaped: compared as it is.
  }
  path = slug(path);
  return lines.map(cleanTitle).find((line) => /\s/.test(line) && `-${path}-`.includes(`-${slug(line)}-`)) || "";
}

/** The company of those the message names whose name is in the address. */
function companyNamed(lines, url) {
  const address = url.toLowerCase().replace(/[^a-z0-9/.]/g, "");
  const job = titleNamed(lines, url);
  const names = lines.filter((line) => cleanTitle(line) !== job).flatMap((line) => line.match(/[A-Za-z][A-Za-z0-9&.']*(?: [A-Z][A-Za-z0-9&.']*)*/g) || []);
  const hit = names.filter((n) => {
    const word = n.toLowerCase().replace(/[^a-z0-9]/g, "");
    return word.length >= 2 && new RegExp(`(^|[/.])${word}`).test(address.replace(/^https?:\/\//, ""));
  });
  return hit.sort((a, b) => b.length - a.length)[0] || "";
}

/** ``{jobs: [{title, url, company}], open: [url], cut}`` from one message. */
export function jobsInMessage(text) {
  const jobs = [];
  const open = [];
  const plain = [];
  let before = "";
  // WhatsApp shortens a long message and ends it with "…".
  const cut = /…\s*(read more)?\s*$/i.test(text);
  for (const line of text.split("\n")) {
    const links = [...line.matchAll(LINK)].map((m) => m[0].replace(/[),.;]+$/, ""));
    const words = cleanTitle(line.replace(LINK, " "));
    if (!links.length) {
      if (words) {
        before = words;
        plain.push(line);
      }
      continue;
    }
    for (const url of links) {
      if (url.endsWith("…") || (cut && new RegExp(`${url.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*…`).test(text))) continue;
      const kind = linkKind(url);
      if (kind === "job") jobs.push({ title: words || titleNamed(plain, url) || before, url, company: companyNamed(plain, url) });
      else if (kind === "open") open.push(url);
    }
    before = "";
  }
  return { jobs, open, cut };
}

/** Everything in the open chat: ``{messages, jobs, open, cut}``. */
export function readChat(doc) {
  const found = [...doc.querySelectorAll("#main [data-pre-plain-text]")];
  const jobs = new Map();
  const open = new Set();
  let cut = 0;
  for (const message of found) {
    const result = jobsInMessage(messageText(message));
    for (const job of result.jobs) if (!jobs.has(job.url)) jobs.set(job.url, job);
    result.open.forEach((url) => open.add(url));
    if (result.cut && /https?:/.test(messageText(message))) cut += 1;
  }
  return { messages: found.length, jobs: [...jobs.values()], open: [...open], cut };
}

/** Most jobs handed over per press; the app takes no more than 200. */
const MOST = 100;

/** The address Workday's own page asks for one posting, or ``""``. */
export function workdayApi(url) {
  const at = parse(url);
  if (!at || at.protocol !== "https:" || !/^[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com$/i.test(at.hostname)) return "";
  const path = at.pathname.split("/").filter(Boolean);
  if (/^[a-z]{2}-[a-z]{2}$/i.test(path[0] || "")) path.shift();
  if (path.length < 3 || path[1] !== "job") return "";
  return `https://${at.hostname}/wday/cxs/${at.hostname.split(".")[0]}/${path[0]}/${path.slice(1).join("/")}`;
}

/**
 * Hand the new jobs to the app. Workday refuses the app, so this browser reads
 * those first, slowly, and leaves a site at the first refusal. ``seen`` are
 * addresses handed over before. Resolves to the app's counts, with ``already``,
 * ``turnedAway`` (sites) and ``seen``, the list to keep.
 */
export async function sendChatJobs(jobs, { seen = [], report, fetchImpl, sleep, pause = PAUSE_MS } = {}) {
  const known = new Set(seen);
  const unseen = jobs.filter((job) => !known.has(job.url));
  const already = jobs.length - unseen.length;
  const fresh = unseen.slice(-MOST); // the newest messages are last
  const ask = readerFor({ fetchImpl, sleep, pause });
  const turnedAway = new Set();
  const ready = [];
  let gone = 0;
  for (const job of fresh) {
    const api = workdayApi(job.url);
    const site = api && new URL(api).hostname;
    let full = job;
    if (api && !turnedAway.has(site)) {
      try {
        const info = (await ask(api))?.jobPostingInfo;
        if (!info) {
          gone += 1;
          known.add(job.url);
          continue;
        }
        full = {
          ...job,
          title: String(info.title || job.title || ""),
          external_job_id: String(info.jobReqId || ""),
          location: [info.location, info.country?.descriptor].filter(Boolean).join(", "),
          description: String(info.jobDescription || "").slice(0, 100000),
        };
      } catch (err) {
        if (err instanceof Stopped) turnedAway.add(site);
        // Otherwise the network dropped for this one: its title is still sent.
      }
    }
    ready.push(full);
  }
  const counts = { created: 0, duplicate: 0, filtered_out: 0, over_limit: 0, closed: 0, unreadable: 0 };
  if (ready.length) {
    const filed = await report(ready);
    if (filed.status !== "completed") throw new Error("The app could not save the jobs. Try again.");
    for (const key of Object.keys(counts)) counts[key] = filed[key] || 0;
    // What the limit left out is offered again next time.
    if (!counts.over_limit) ready.forEach((job) => known.add(job.url));
  }
  counts.closed += gone;
  return { ...counts, already, left: unseen.length - fresh.length, turnedAway: [...turnedAway], seen: [...known].slice(-3000) };
}

const n = (count, one, many) => `${count} ${count === 1 ? one : many}`;

/** What happened, for the popup. */
export function chatSummary(result, cut) {
  const parts = [`${n(result.created, "new job is", "new jobs are")} in the app's Discover page.`];
  const known = result.already + result.duplicate;
  if (known) parts.push(`${known} you already had.`);
  if (result.filtered_out) parts.push(`${n(result.filtered_out, "does", "do")} not match your filters.`);
  if (result.closed) parts.push(`${n(result.closed, "is", "are")} no longer open.`);
  if (result.over_limit) parts.push(`${result.over_limit} did not fit your limit per search: press again to add them.`);
  if (result.left) parts.push(`${n(result.left, "older job is", "older jobs are")} still to read: press again.`);
  if (result.unreadable) parts.push(`${n(result.unreadable, "link has", "links have")} no job title.`);
  if (result.turnedAway.length) parts.push(`No description from ${result.turnedAway.join(", ")}: it asked the browser to slow down.`);
  if (cut) parts.push(`WhatsApp cut ${n(cut, "long message", "long messages")} short: click "Read more" on ${cut === 1 ? "it" : "them"}, then press the button again.`);
  return parts.join(" ");
}
