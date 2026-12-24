// Asking Workday, from the applicant's own browser, whether postings are
// still up. Workday answers a program with a security check, so the backend
// never asks it; the browser does, one posting at a time, and leaves a
// company's site at the first sign that it wants the browser to slow down.

const PAUSE_MS = 1500;
const STOP_AT = new Set([401, 403, 429, 503]);

const isWorkday = (url) => {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" && parsed.hostname.endsWith(".myworkdayjobs.com");
  } catch {
    return false;
  }
};

/** What the site answered for one posting: ``{status, has_posting, can_apply}``. */
export async function askSite(url, fetchImpl = fetch) {
  const response = await fetchImpl(url, { headers: { Accept: "application/json" }, credentials: "include" });
  let info = null;
  try {
    info = (await response.json()).jobPostingInfo || null;
  } catch {
    info = null;
  }
  return {
    status: response.status,
    has_posting: Boolean(info),
    can_apply: info && typeof info.canApply === "boolean" ? info.canApply : null,
  };
}

/**
 * Ask about each posting in turn and report each answer.
 *
 * ``postings`` is ``[{job_id, url}]``; ``report(job_id, answer)`` stores one.
 * Resolves to ``{asked, gone, stopped}``, ``stopped`` being the HTTP status
 * of the last site that turned the browser away, or 0. Each company has its
 * own site, so the others are still asked.
 */
export async function checkPostings(postings, { report, ask = askSite, pause = PAUSE_MS, sleep } = {}) {
  const wait = sleep || ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
  const result = { asked: 0, gone: 0, stopped: 0 };
  const refused = new Set();
  let sent = 0;
  for (const posting of postings) {
    if (!isWorkday(posting.url)) continue;
    const site = new URL(posting.url).hostname;
    if (refused.has(site)) continue;
    if (sent) await wait(pause);
    sent += 1;
    let answer;
    try {
      answer = await ask(posting.url);
    } catch {
      continue; // The network dropped for this one: leave the job as it was.
    }
    // The site is turning the browser away: more requests would make it worse.
    if (STOP_AT.has(answer.status)) {
      result.stopped = answer.status;
      refused.add(site);
      continue;
    }
    result.asked += 1;
    if (answer.status === 404 || answer.status === 410 || answer.can_apply === false) result.gone += 1;
    await report(posting.job_id, answer);
  }
  return result;
}
