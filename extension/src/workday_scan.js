// Reading Workday careers sites for new jobs, from the applicant's own
// browser. Workday answers a program with a security check, so the backend
// never asks it; the plan of what to read comes from the backend, the browser
// reads it slowly, and the result goes back to be filtered and filed.

const PAUSE_MS = 1500;
const PAGE_SIZE = 20; // the most the site gives per request
const MAX_LIST_REQUESTS = 30; // per company
const MAX_DETAILS = 40; // descriptions read per company
const MAX_DETAILS_LIMIT = 200; // the most a plan may ask for
const STOP_AT = new Set([401, 403, 429, 503]);

class Stopped extends Error {
  constructor(status) {
    super(`HTTP ${status}`);
    this.status = status;
  }
}

/** True for a site filter that is about where the job is. */
export const isPlaceFilter = (name) => /location|country/i.test(String(name || ""));

/**
 * The site's place filter that matches most of the wanted places:
 * ``{name, ids, labels}``, or ``null`` when none of them is listed.
 */
export function locationFacet(facets, wanted) {
  const hits = new Map();
  const walk = (node, depth) => {
    if (!node || typeof node !== "object" || depth > 4) return;
    const name = node.facetParameter;
    for (const value of Array.isArray(node.values) ? node.values : []) {
      if (!value || typeof value !== "object") continue;
      if (Array.isArray(value.values)) {
        walk(value, depth + 1);
        continue;
      }
      const label = value.descriptor;
      if (
        typeof name === "string" &&
        isPlaceFilter(name) &&
        typeof label === "string" &&
        typeof value.id === "string" &&
        wanted.some((place) => label.toLowerCase().includes(place))
      ) {
        if (!hits.has(name)) hits.set(name, []);
        hits.get(name).push([value.id, label]);
      }
    }
  };
  for (const facet of Array.isArray(facets) ? facets : []) walk(facet, 0);
  let best = null;
  for (const [name, found] of hits) if (!best || found.length > best[1].length) best = [name, found];
  return best ? { name: best[0], ids: best[1].map((h) => h[0]), labels: best[1].map((h) => h[1]) } : null;
}

/**
 * True when a title starts a word with one of ``words`` (lower case), as the
 * backend's title screen does: words of four letters or fewer match only
 * whole ("ic", not "icon").
 */
export function titleExcluded(title, words) {
  const text = String(title || "").toLowerCase();
  return (Array.isArray(words) ? words : []).some((w) => {
    const word = String(w || "").toLowerCase();
    if (!word) return false;
    const escaped = word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const end = word.length <= 4 ? "(?![a-z0-9])" : "";
    return new RegExp(`(?<![a-z0-9])${escaped}${end}`).test(text);
  });
}

const reqId = (job) => (Array.isArray(job.bulletFields) && typeof job.bulletFields[0] === "string" ? job.bulletFields[0].trim() : "");

/**
 * Read one company's site: ``{jobs, labels, stopped}``.
 *
 * ``source`` is ``{site_url, api_url}`` from the plan. ``jobs`` are the
 * site's list items, each new one with its ``description``.
 */
export async function scanSource(source, plan, { fetchImpl = fetch, sleep, pause = PAUSE_MS } = {}) {
  const wait = sleep || ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
  const api = String(source.api_url || "");
  if (!/^https:\/\/[a-z0-9-]+\.wd\d+\.myworkdayjobs\.com\/wday\/cxs\//i.test(api)) {
    return { jobs: [], labels: [], stopped: 0 };
  }
  const wanted = (plan.locations || []).map((p) => String(p).trim().toLowerCase()).filter(Boolean);
  const searches = (plan.keywords || []).map((k) => String(k).trim()).filter(Boolean);
  if (!searches.length) searches.push("");
  const known = new Set(plan.known_ids || []);
  let requests = 0;

  const ask = async (url, body) => {
    if (requests) await wait(pause);
    requests += 1;
    const response = await fetchImpl(url, {
      method: body ? "POST" : "GET",
      headers: body ? { Accept: "application/json", "Content-Type": "application/json" } : { Accept: "application/json" },
      body: body ? JSON.stringify(body) : undefined,
      credentials: "include",
    });
    if (STOP_AT.has(response.status)) throw new Stopped(response.status);
    if (!response.ok) return null;
    try {
      return await response.json();
    } catch {
      return null;
    }
  };
  const page = (applied, text, offset) =>
    ask(`${api}/jobs`, { appliedFacets: applied, limit: PAGE_SIZE, offset, searchText: text });

  const found = new Map();
  let labels = [];
  try {
    let applied = {};
    let listRequests = 0;
    if (wanted.length) {
      const probe = await page({}, "", 0);
      listRequests += 1;
      const facet = probe && locationFacet(probe.facets, wanted);
      // None of the wanted places is one this employer lists jobs in.
      if (!facet) return { jobs: [], labels: [], stopped: 0 };
      applied = { [facet.name]: facet.ids };
      labels = facet.labels;
    }
    for (const text of searches) {
      let offset = 0;
      let total = null;
      while (listRequests < MAX_LIST_REQUESTS) {
        const payload = await page(applied, text, offset);
        listRequests += 1;
        const jobs = payload && Array.isArray(payload.jobPostings) ? payload.jobPostings : null;
        if (!jobs) break;
        if (total === null && Number.isInteger(payload.total)) total = payload.total;
        for (const job of jobs) {
          const id = job && typeof job === "object" ? reqId(job) : "";
          if (id && typeof job.externalPath === "string" && !found.has(id)) found.set(id, job);
        }
        offset += PAGE_SIZE;
        if (jobs.length < PAGE_SIZE || (total !== null && offset >= total)) break;
      }
    }
    const limit = Number.isInteger(plan.max_details)
      ? Math.max(0, Math.min(plan.max_details, MAX_DETAILS_LIMIT))
      : MAX_DETAILS;
    const fresh = [...found.entries()]
      .filter(([id, job]) => !known.has(id) && !titleExcluded(job.title, plan.title_exclude))
      .slice(0, limit);
    const jobs = [];
    for (const [, job] of fresh) {
      if (!/^\/job\/[^?#]+$/.test(job.externalPath) || job.externalPath.includes("..")) continue;
      const detail = await ask(api + encodeURI(job.externalPath));
      const info = detail && detail.jobPostingInfo;
      jobs.push({
        title: job.title,
        externalPath: job.externalPath,
        locationsText: job.locationsText,
        postedOn: job.postedOn,
        bulletFields: job.bulletFields,
        description: info && typeof info.jobDescription === "string" ? info.jobDescription : "",
      });
    }
    const all = plan.report_all ? listItems(found) : undefined;
    return { jobs, labels, stopped: 0, listed: found.size, all };
  } catch (err) {
    if (err instanceof Stopped) {
      return { jobs: [], labels, stopped: err.status, listed: found.size, all: plan.report_all ? [] : undefined };
    }
    throw err;
  }
}

/** Every listed role, without descriptions, for a company scan's full list. */
function listItems(found) {
  return [...found.values()].map((job) => ({
    title: job.title,
    externalPath: job.externalPath,
    locationsText: job.locationsText,
    postedOn: job.postedOn,
    bulletFields: job.bulletFields,
  }));
}

/**
 * Read every source of the plan in turn and hand each result to ``report``.
 * Resolves to ``{sources, created, listed, stopped, errors}``.
 */
export async function scanAll(plan, { report, scan = scanSource, sleep, pause = PAUSE_MS, fetchImpl } = {}) {
  const wait = sleep || ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
  const summary = { sources: 0, created: 0, listed: 0, stopped: [], errors: [] };
  const sources = Array.isArray(plan.sources) ? plan.sources : [];
  for (const source of sources) {
    if (summary.sources) await wait(pause);
    summary.sources += 1;
    try {
      const result = await scan(source, plan, { fetchImpl, sleep, pause });
      summary.listed += result.listed || 0;
      if (result.stopped) summary.stopped.push(source.company_name || source.id);
      const filed = await report({
        source_id: source.id,
        jobs: result.jobs,
        labels: result.labels,
        stopped: result.stopped || null,
        ...(result.all ? { listed: result.all } : {}),
      });
      const row = filed && filed.result;
      if (row && Number.isInteger(row.created)) summary.created += row.created;
      // New ones are known from here on, for a company listed twice.
      for (const job of result.jobs) (plan.known_ids = plan.known_ids || []).push(reqId(job));
    } catch (err) {
      summary.errors.push(`${source.company_name || source.id}: ${err && err.message ? err.message : err}`);
    }
  }
  return summary;
}
