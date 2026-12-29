// Background script.
//
// MV3 service workers (Chrome) and MV3 event pages (Firefox) are
// event-driven and short-lived. This worker does no autonomous work. It
// logs install/activation and answers the application-fill content script,
// which cannot call the local backend itself: its requests would carry the
// employer page's origin, and the backend refuses those on purpose.
//
// Every handler is one short request. Chrome stops a worker whose fetch
// takes over 30 seconds, so slow work (a model answering questions) is
// started with one message and polled with others.

import {
  claimFill,
  getApplicationFile,
  getApplicationFormData,
  pollApplicationAnswers,
  pollResume,
  postingsForBrowser,
  reportChatJobs,
  reportFill,
  reportPostingAnswer,
  startResume,
  startApplicationAnswers,
} from "./api.js";
import { browserApi, injectContentScript } from "./browser_api.js";
import { sendChatJobs } from "./chat_jobs.js";
import { checkPostings } from "./posting_check.js";
import { scanAll } from "./workday_scan.js";
import { companyScanPlan, reportCompanyScan, reportWorkdayScan, workdayScanPlan } from "./api.js";
import { formPlatform, leverPostingUrl } from "./simple_form.js";
import { isWorkdayApplication, isWorkdayPosting } from "./workday_form.js";

browserApi.runtime.onInstalled.addListener(() => {
  console.log("[jobapply] extension installed");
});

const CHAT_JOBS_SEEN = "chat_jobs_seen";

async function jobsSeen() {
  const stored = (await browserApi.storage.local.get(CHAT_JOBS_SEEN))[CHAT_JOBS_SEEN];
  return Array.isArray(stored) ? stored : [];
}

const HANDLERS = {
  // Which of these addresses were not handed to the app before.
  UNSEEN_JOBS: async (m) => {
    const seen = new Set(await jobsSeen());
    return (m.urls || []).filter((url) => !seen.has(url));
  },
  // "Get jobs from this chat", or from a Jobify page, which was read there.
  SEND_CHAT_JOBS: async (m) => {
    const { seen, ...result } = await sendChatJobs(m.jobs || [], {
      seen: await jobsSeen(),
      report: (jobs) => reportChatJobs(jobs, m.source),
    });
    await browserApi.storage.local.set({ [CHAT_JOBS_SEEN]: seen });
    return result;
  },
  APPLICATION_FORM_DATA: (m) => getApplicationFormData(m.url),
  APPLICATION_FORM_FILE: (m) => getApplicationFile(m.url, m.name),
  APPLICATION_FORM_ANSWERS_START: (m) => startApplicationAnswers(m.url, m.fields, m.step),
  APPLICATION_FORM_ANSWERS_POLL: (m) => pollApplicationAnswers(m.requestId),
  APPLICATION_FORM_RESUME_START: (m) => startResume(m.url, m.posting || {}),
  APPLICATION_FORM_RESUME_POLL: (m) => pollResume(m.requestId),
  APPLICATION_FILL_PROGRESS: (m) => reportFill(m.url, m.state, m.step, m.detail),
  // "Check Workday postings" in the popup: asked from here because Workday
  // turns programs away and this is the applicant's own browser.
  // "Scan Workday companies" in the popup: the same reason, for new jobs.
  SCAN_WORKDAY_SOURCES: async () => {
    const plan = await workdayScanPlan();
    const summary = await scanAll(plan, { report: reportWorkdayScan });
    return { ...summary, total: (plan.sources || []).length };
  },
  // A company's referral scan: every role it lists in your places, from its
  // Workday boards, kept on the shortlist rather than filed for review.
  SCAN_COMPANY_ROLES: async (m) => {
    const plan = await companyScanPlan(m.company);
    const summary = await scanAll(plan, { report: reportCompanyScan });
    return { ...summary, total: (plan.sources || []).length };
  },
  CHECK_WORKDAY_POSTINGS: async () => {
    const postings = await postingsForBrowser();
    const result = await checkPostings(postings, { report: reportPostingAnswer });
    return { ...result, total: postings.length };
  },
};

// A fill that began on a careers site goes on in the same tab once it has
// reached Workday. Kept for two minutes: long enough for the page to load.
const CONTINUE_MS = 2 * 60 * 1000;
const continuing = new Map();

browserApi.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message && message.type === "APPLICATION_FILL_ARRIVED") {
    if (sender.tab) continuing.delete(sender.tab.id);
    sendResponse({ ok: true, data: null });
    return false;
  }
  if (message && message.type === "APPLICATION_FILL_CONTINUE") {
    if (sender.tab) continuing.set(sender.tab.id, Date.now() + CONTINUE_MS);
    sendResponse({ ok: true, data: null });
    return false;
  }
  const handler = message && HANDLERS[message.type];
  if (!handler) return false;
  handler(message).then(
    (data) => sendResponse({ ok: true, data }),
    (err) => sendResponse({ ok: false, error: err && err.message ? err.message : String(err) })
  );
  return true;
});

const fillable = (url) =>
  isWorkdayApplication(url) || isWorkdayPosting(url) || Boolean(formPlatform(url)) || Boolean(leverPostingUrl(url));

async function startFill(tabId) {
  await injectContentScript(tabId, "application_fill.js");
  await browserApi.tabs.sendMessage(tabId, { type: "FILL_APPLICATION_PAGE", all: true });
}

// A page of a site the extension may read has finished loading. Start the
// fill when one was begun on the page before, or when the app asked for this
// job's application to be filled ("Apply" on the job's page in the app).
browserApi.tabs.onUpdated.addListener(async (tabId, change, tab) => {
  const url = tab.url || "";
  if (change.status !== "complete" || !fillable(url)) return;
  try {
    const carried = continuing.get(tabId);
    continuing.delete(tabId);
    if (carried && Date.now() <= carried) {
      await startFill(tabId);
    } else if ((await claimFill(url)).start) {
      await startFill(tabId);
    }
  } catch {
    // The backend is off, or the page cannot be reached: the applicant can
    // still press the button there.
  }
});
