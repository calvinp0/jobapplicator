// Reading an Eightfold careers site (Microsoft) from the applicant's own
// browser. The site refuses the backend, so this asks the same search feed
// its own careers page reads, slowly, and hands back what it listed.
import { PAUSE_MS, readerFor, searchInTurns, Stopped, titleExcluded } from "./scan_common.js";

const PAGE_SIZE = 10; // what the site gives per request
const MAX_LIST_REQUESTS = 40;
const MAX_DETAILS = 40;
const MAX_DETAILS_LIMIT = 200;
/** The hosts the manifest lets this extension read. */
export const EIGHTFOLD_HOSTS = new Set(["apply.careers.microsoft.com"]);

/** The id the backend files a posting under (``_eightfold_posting``). */
export const eightfoldId = (job) => String((job && (job.displayJobId || job.atsJobId || job.id)) || "").trim();

function apiBase(source) {
  try {
    const url = new URL(String(source.api_url || ""));
    return url.protocol === "https:" && EIGHTFOLD_HOSTS.has(url.hostname) && url.pathname === "/api/pcsx" ? url.origin + url.pathname : null;
  } catch {
    return null;
  }
}

const item = (job) => ({
  id: job.id,
  name: job.name,
  displayJobId: job.displayJobId,
  atsJobId: job.atsJobId,
  locations: job.locations,
  postedTs: job.postedTs,
});

/** Read one site: ``{jobs, labels, stopped, listed, all}``, as the Workday scan does. */
export async function scanEightfold(source, plan, { fetchImpl = fetch, sleep, pause = PAUSE_MS } = {}) {
  const api = apiBase(source);
  const domain = String(source.domain || "");
  if (!api || !domain) return { jobs: [], labels: [], stopped: 0 };
  const read = readerFor({ fetchImpl, sleep, pause });
  const ask = async (path, params) => {
    const payload = await read(`${api}/${path}?${new URLSearchParams({ ...params, domain })}`);
    return payload && payload.data && typeof payload.data === "object" ? payload.data : payload;
  };
  const places = (plan.locations || []).map((p) => String(p).trim()).filter(Boolean);
  const searches = (plan.keywords || []).map((k) => String(k).trim()).filter(Boolean);
  if (!searches.length) searches.push("");
  const known = new Set(plan.known_ids || []);
  const found = new Map();
  let listRequests = 0;
  const page = (query, location, start) => {
    listRequests += 1;
    return ask("search", { query, location, start: String(start) });
  };

  try {
    let place = "";
    if (places.length) {
      // The wanted place with the most jobs is the one searched: the country,
      // as a rule, whose results hold its cities' too. A place the site does
      // not know is answered with jobs from anywhere, so it is skipped.
      let best = 0;
      for (const candidate of places) {
        if (listRequests >= MAX_LIST_REQUESTS / 2) break;
        const payload = await page("", candidate, 0);
        const shown = payload && Array.isArray(payload.positions) ? payload.positions : null;
        if (!shown) throw new Error("the careers site's answer could not be read");
        const named = shown.filter((job) => (job.locations || []).join(" ").toLowerCase().includes(candidate.toLowerCase())).length;
        if (!shown.length || named * 2 < shown.length) continue;
        const count = Number.isInteger(payload.count) ? payload.count : shown.length;
        if (count > best) [best, place] = [count, candidate];
      }
      if (!best) return { jobs: [], labels: [], stopped: 0, listed: 0, all: plan.report_all ? [] : undefined };
    }
    const totals = new Map();
    const unfinished = await searchInTurns(searches, {
      mayAsk: () => listRequests < MAX_LIST_REQUESTS,
      readPage: async (text, number) => {
        const payload = await page(text, place, number * PAGE_SIZE);
        const jobs = payload && Array.isArray(payload.positions) ? payload.positions : null;
        if (!jobs) throw new Error("the careers site's answer could not be read");
        if (!totals.has(text) && Number.isInteger(payload.count)) totals.set(text, payload.count);
        for (const job of jobs) {
          const id = eightfoldId(job);
          if (id && !found.has(id)) found.set(id, job);
        }
        return jobs.length === PAGE_SIZE && (number + 1) * PAGE_SIZE < (totals.get(text) ?? Infinity);
      },
    });
    const limit = Number.isInteger(plan.max_details) ? Math.max(0, Math.min(plan.max_details, MAX_DETAILS_LIMIT)) : MAX_DETAILS;
    const fresh = [...found].filter(([id, job]) => !known.has(id) && !titleExcluded(job.name, plan.title_exclude)).slice(0, limit);
    const jobs = [];
    for (const [, job] of fresh) {
      const detail = await ask("position_details", { position_id: String(job.id), hl: "en" });
      jobs.push({ ...item(job), description: detail && typeof detail.jobDescription === "string" ? detail.jobDescription : "" });
    }
    return { jobs, labels: [], stopped: 0, listed: found.size, all: plan.report_all ? [...found.values()].map(item) : undefined, unfinished };
  } catch (err) {
    if (!(err instanceof Stopped)) throw err;
    return { jobs: [], labels: [], stopped: err.status, listed: found.size, all: plan.report_all ? [] : undefined };
  }
}
