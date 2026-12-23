// What the careers-site scans share: slow requests that stop at the first sign
// of being turned away, and the title screen.

export const PAUSE_MS = 1500;
const STOP_AT = new Set([401, 403, 429, 503]);

export class Stopped extends Error {
  constructor(status) {
    super(`HTTP ${status}`);
    this.status = status;
  }
}

/** A function that asks one address at a time: its JSON, or ``null``. */
export function readerFor({ fetchImpl = fetch, sleep, pause = PAUSE_MS } = {}) {
  const wait = sleep || ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
  let requests = 0;
  return async (url, body) => {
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
