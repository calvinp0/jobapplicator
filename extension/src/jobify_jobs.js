// Jobs on the jobify360.co.il page the user has open (ADR-022). Runs on a
// press of the popup's button: it reads the jobs shown on that page and opens
// each new one, slowly, for its description. It does not go to the next page.
import { htmlToText, DESCRIPTION_MAX_CHARS } from "./html_text.js";
import { readJobPostingJsonLd } from "./jsonld.js";
import { PAUSE_MS } from "./scan_common.js";

const HOST = /^(www\.)?jobify360\.co\.il$/i;
const JOB_PATH = /^\/jobs\/([a-z0-9]*\d[a-z0-9]*)-([a-z]{2,4})\/?$/i;
const STOP_AT = new Set([401, 403, 429, 503]);
// Jobify's own text around a posting: its salary guess before, its offers after.
const BEFORE = ["השכר המצוין אינו פרסום של המעסיק", "Back to careers"];
const AFTER = ["במקום לעבור לבד על אלפי מודעות", "שאלות ותשובות עבור משרת", "משרות נוספות מומלצות עבורך", "הכשרות רלוונטיות"];

const parse = (url, base) => {
  try {
    return new URL(url, base);
  } catch {
    return null;
  }
};

export const isJobify = (url) => HOST.test(parse(url)?.hostname || "");

/** ``{page, url}`` of a job link: Jobify's page, and the address to keep. */
export function jobLink(href, base) {
  const at = parse(href, base);
  const match = at && HOST.test(at.hostname) && JOB_PATH.exec(at.pathname);
  if (!match) return null;
  const page = `https://jobify360.co.il/jobs/${match[1]}-${match[2]}`;
  // "-in" jobs carry LinkedIn's own number: kept under LinkedIn's address, so
  // that one already in the app is recognised.
  const linkedin = match[2].toLowerCase() === "in" && /^\d{8,}$/.test(match[1]);
  return { page, url: linkedin ? `https://www.linkedin.com/jobs/view/${match[1]}` : page };
}

const tidy = (text) => String(text || "").replace(/\s+/g, " ").trim();

function linesOf(node) {
  const lines = [];
  const walk = (at) => {
    if (at.nodeType === 3) {
      if (tidy(at.nodeValue)) lines.push(tidy(at.nodeValue));
    } else if (at.nodeType === 1 && !/^(SCRIPT|STYLE|SVG|NOSCRIPT|TEMPLATE)$/i.test(at.tagName)) {
      at.childNodes.forEach(walk);
    }
  };
  walk(node);
  return lines;
}

/** Title, company and place as a card shows them. */
function readCard(card) {
  const lines = linesOf(card);
  const title = tidy(card.querySelector("h1,h2,h3,h4,h5,h6")?.textContent) || lines[0] || "";
  const rest = lines.filter((line) => line !== title);
  const alt = [...card.querySelectorAll("img[alt]")].map((img) => tidy(img.getAttribute("alt"))).find((text) => rest.includes(text));
  const company = alt || rest[1] || "";
  return { title, company, location: rest.find((line) => line !== company) || "" };
}

/** The jobs listed on the page, once each: ``[{page, url, title, company, location}]``. */
export function listedJobs(doc, base) {
  const links = [...doc.querySelectorAll("a[href]")]
    .map((node) => ({ node, link: jobLink(node.getAttribute("href"), base) }))
    .filter(({ link }) => link);
  const jobs = new Map();
  for (const { node, link } of links) {
    if (jobs.has(link.page)) continue;
    // The card is the largest box around the link that holds no other job.
    let card = node;
    while (
      card.parentElement &&
      card.parentElement.tagName !== "BODY" &&
      links.every((other) => other.link.page === link.page || !card.parentElement.contains(other.node))
    ) {
      card = card.parentElement;
    }
    // A page with one job has no neighbour to stop at: keep to the link.
    const alone = links.every((other) => other.link.page === link.page);
    jobs.set(link.page, { ...link, ...readCard(alone ? node : card) });
  }
  return [...jobs.values()];
}

/** The employer's text on a job's page, without Jobify's own around it. */
function descriptionOn(doc) {
  const text = doc.body ? htmlToText(doc, doc.body.innerHTML, { maxChars: 200000 }) || "" : "";
  const from = Math.max(...BEFORE.map((mark) => {
    const at = text.indexOf(mark);
    return at < 0 ? -1 : at + mark.length;
  }));
  if (from < 0) return "";
  const ends = AFTER.map((mark) => text.indexOf(mark, from)).filter((at) => at >= 0);
  return ends.length ? text.slice(from, Math.min(...ends)).trim().slice(0, DESCRIPTION_MAX_CHARS) : "";
}

/** What a job's own page says; what it does not say is left out. */
export function readJobPage(doc) {
  const { posting } = readJobPostingJsonLd(doc);
  const found = {
    title: posting?.title || tidy(doc.querySelector("h1")?.textContent),
    company: posting?.company,
    location: posting?.location,
    description: posting?.description || descriptionOn(doc),
  };
  return Object.fromEntries(Object.entries(found).filter(([, value]) => value));
}

// Jobify lists jobs in Israel and names the town alone, mostly in Hebrew.
const inIsrael = (place) => (!place ? "Israel" : /israel|ישראל|\bIL\b/i.test(place) ? place.replace(/ישראל|\bIL\b/, "Israel") : `${place}, Israel`);

const asJob = ({ url, title, company, location, description }) => ({
  url,
  title: (title || "").slice(0, 500),
  company: (company || "").slice(0, 500),
  location: inIsrael(location).slice(0, 500),
  description: description || "",
});

/**
 * Read the open page. ``unseen(urls)`` resolves to the addresses not handed
 * over before; only those are opened. Resolves to ``{listed, jobs, already,
 * gone, bare, stopped}``: ``bare`` have no description, ``stopped`` is the
 * status Jobify refused with, after which no more pages are asked for.
 */
export async function readJobify(doc, base, { unseen, fetchImpl = fetch, sleep, pause = PAUSE_MS } = {}) {
  const wait = sleep || ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
  const own = jobLink(base);
  if (own) {
    const job = asJob({ ...own, ...readJobPage(doc) });
    return { listed: 1, jobs: job.title ? [job] : [], already: 0, gone: 0, bare: job.description ? 0 : 1, stopped: 0 };
  }
  const listed = listedJobs(doc, base);
  const wanted = new Set(listed.length ? await unseen(listed.map((job) => job.url)) : []);
  const fresh = listed.filter((job) => wanted.has(job.url));
  const jobs = [];
  let gone = 0;
  let stopped = 0;
  let asked = 0;
  for (const job of fresh) {
    let full = job;
    if (!stopped) {
      if (asked) await wait(pause);
      asked += 1;
      try {
        const response = await fetchImpl(new URL(new URL(job.page).pathname, base).href, { credentials: "same-origin" });
        if (STOP_AT.has(response.status)) stopped = response.status;
        else if (response.status === 404 || response.status === 410) {
          gone += 1;
          continue;
        } else if (response.ok) {
          const page = new (globalThis.DOMParser || doc.defaultView.DOMParser)().parseFromString(await response.text(), "text/html");
          full = { ...job, ...readJobPage(page) };
        }
      } catch {
        // The network dropped for this one: what the list shows is still kept.
      }
    }
    jobs.push(asJob(full));
  }
  return { listed: listed.length, jobs, already: listed.length - fresh.length, gone, bare: jobs.filter((j) => !j.description).length, stopped };
}

/** What the popup adds to the app's counts. */
export function jobifyNotes({ bare, stopped }) {
  const parts = [];
  if (stopped) parts.push(`Jobify stopped answering (HTTP ${stopped}): try again later.`);
  if (bare) parts.push(`${bare} came without a description.`);
  return parts.join(" ");
}
