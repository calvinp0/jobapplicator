// Put into a jobify360.co.il tab only when the popup's button is pressed. The
// work is done here, so it finishes even when the popup is closed.
import { browserApi } from "./browser_api.js";
import { readJobify } from "./jobify_jobs.js";

const ask = async (message) => {
  const response = await browserApi.runtime.sendMessage(message);
  if (!response || !response.ok) throw new Error((response && response.error) || "The extension did not answer.");
  return response.data;
};

const NOTHING = { created: 0, duplicate: 0, filtered_out: 0, over_limit: 0, closed: 0, unreadable: 0, already: 0, left: 0, turnedAway: [] };

async function run() {
  const page = await readJobify(document, location.href, { unseen: (urls) => ask({ type: "UNSEEN_JOBS", urls }) });
  const { jobs, ...rest } = page;
  const sent = jobs.length ? await ask({ type: "SEND_CHAT_JOBS", jobs, source: "jobify" }) : NOTHING;
  return { page: rest, result: { ...sent, already: sent.already + page.already, closed: sent.closed + page.gone } };
}

if (!globalThis.__jobapplyJobifyReader) {
  globalThis.__jobapplyJobifyReader = true;
  let running = null;
  browserApi.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message || message.type !== "READ_JOBIFY_PAGE") return false;
    running = running || run().finally(() => (running = null));
    running.then(
      (data) => sendResponse({ ok: true, data }),
      (err) => sendResponse({ ok: false, error: err && err.message ? err.message : String(err) })
    );
    return true;
  });
}
