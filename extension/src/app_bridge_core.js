// Lets the app's own page ask this extension for the one thing only a browser
// can do for it: read Workday, which turns programs away, for new jobs and for
// whether postings are still up. The page posts a
// message to its own window; this script, which runs on the app's address
// only, passes allowed requests to the background and posts the answer back.
// Nothing else crosses: a request of any other type gets no answer.

export const FROM_APP = "jobapply-app";
export const FROM_EXTENSION = "jobapply-extension";

/**
 * The app's port. The manifest cannot name it: Firefox never matches an
 * address pattern that has a port, so the bridge loads on every local port
 * and answers only this one. A public address (``appOrigin``) has no port and
 * is matched whole.
 */
export const APP_PORT = "5173";

/** What the page may ask for. PING says the extension is installed. */
export const ALLOWED = new Set(["PING", "SCAN_WORKDAY_SOURCES", "SCAN_COMPANY_ROLES", "CHECK_WORKDAY_POSTINGS"]);

/** The one value a request may carry: which company to scan, as plain text. */
function companyOf(data) {
  return typeof data.company === "string" ? data.company.slice(0, 200) : undefined;
}

/** The browser's error when no background part was there to take the message. */
const NOBODY = /Receiving end does not exist/i;
const RETRY_MS = [500, 1500, 3000, 5000];

/** Send, and again when nobody was there: then no work was started. */
async function sendUntilHeard(send, message, sleep) {
  for (const wait of RETRY_MS) {
    try {
      return await send(message);
    } catch (err) {
      if (!NOBODY.test(String(err && err.message))) throw err;
      await sleep(wait);
    }
  }
  try {
    return await send(message);
  } catch (err) {
    if (!NOBODY.test(String(err && err.message))) throw err;
    throw new Error("Its background part is not running. Restart the browser and try again.");
  }
}

/**
 * Handle one window message. ``send`` passes a request to the background and
 * resolves to its ``{ok, data, error}``; ``post`` answers the page.
 * Returns whether the message was taken.
 */
export function handleAppMessage(event, { window: win, send, post, version, appOrigin = "", sleep = (ms) => new Promise((done) => setTimeout(done, ms)) }) {
  const data = event && event.data;
  // Only the page itself, on its own address, can ask.
  if (event.source !== win || event.origin !== win.location.origin) return false;
  // An extension built for a public address answers there alone, so a local
  // copy of the app cannot start work whose results go to the other one.
  if (appOrigin ? win.location.origin !== appOrigin : win.location.port !== APP_PORT) return false;
  if (!data || data.source !== FROM_APP || typeof data.id !== "string" || !ALLOWED.has(data.type)) {
    return false;
  }
  const reply = (body) => post({ source: FROM_EXTENSION, id: data.id, ...body });
  if (data.type === "PING") {
    reply({ ok: true, data: { ready: true, version } });
    return true;
  }
  Promise.resolve()
    .then(() =>
      sendUntilHeard(
        send,
        data.type === "SCAN_COMPANY_ROLES" ? { type: data.type, company: companyOf(data) } : { type: data.type },
        sleep,
      ),
    )
    .then(
      (response) =>
        reply(
          response && response.ok
            ? { ok: true, data: response.data }
            : { ok: false, error: (response && response.error) || "The extension did not answer." },
        ),
      (err) => reply({ ok: false, error: err && err.message ? err.message : String(err) }),
    );
  return true;
}
