// Popup UI for current-page capture.
//
// The extension does no work until the user opens this popup AND clicks
// "Capture this job page". This file is the only place we trigger DOM
// scraping (via the content script) and the only place we contact the
// local backend.

import { browserApi, injectContentScript } from "./browser_api.js";
import {
  captureEndpoint,
  checkBackendHealth,
  jobWorkspaceUrl,
  postCapture,
} from "./api.js";
import { DEFAULT_FRONTEND_BASE } from "./connection.js";
import { chatSummary } from "./chat_jobs.js";
import { isJobify, jobifyNotes } from "./jobify_jobs.js";
import { getBackendBaseUrl } from "./storage.js";
import { isCapturableUrl } from "./parser.js";
import { formPlatform, leverPostingUrl } from "./simple_form.js";
import { careersJobApiPath, isWorkdayApplication, isWorkdayPosting } from "./workday_form.js";

let lastPayload = null;

function $(id) {
  return document.getElementById(id);
}

function setStatus(text, kind) {
  const el = $("status");
  el.textContent = text;
  el.className = `status ${kind}`;
  el.hidden = false;
  hideJobLink();
}

function hideJobLink() {
  const el = $("job-link");
  if (!el) return;
  el.hidden = true;
  el.removeAttribute("href");
}

function showJobLink(jobId) {
  const el = $("job-link");
  if (!el) return;
  el.hidden = false;
  el.href = jobWorkspaceUrl(jobId);
  el.textContent = "Open job workspace";
}

function formatChars(n) {
  return n.toLocaleString("en-US");
}

function showPreview(payload) {
  $("preview").hidden = false;
  $("f-title").textContent = payload.title ?? "(missing)";
  $("f-company").textContent = payload.company ?? "(missing)";
  $("f-location").textContent = payload.location ?? "(missing)";
  $("f-apply").textContent = payload.application_method ?? "(unknown)";
  $("f-url").textContent = payload.external_url ?? "";

  const desc = payload.description_text || "";
  const descLabel = $("f-desc-label");
  const descPreview = $("f-desc");
  if (desc.length > 0) {
    descLabel.textContent = `Description captured — ${formatChars(desc.length)} chars`;
    descLabel.className = "label ok";
    descPreview.hidden = false;
    descPreview.textContent =
      desc.length > 600 ? desc.slice(0, 600) + "…" : desc;
  } else {
    descLabel.textContent = "Description missing";
    descLabel.className = "label err";
    descPreview.hidden = true;
    descPreview.textContent = "";
  }

  const summaryEl = $("f-summary");
  if (summaryEl) {
    const matched = payload.diagnostics?.selectors_matched ?? {};
    const yn = (v) => (v ? "yes" : "no");
    const pageTextLen = payload.page_text ? payload.page_text.length : 0;
    summaryEl.textContent =
      `Title detected: ${yn(matched.title || Boolean(payload.title))} · ` +
      `Company detected: ${yn(matched.company || Boolean(payload.company))} · ` +
      `Description detected: ${yn(matched.description || desc.length > 0)}` +
      (pageTextLen > 0 ? ` · Page text fallback: ${formatChars(pageTextLen)} chars` : "");
    summaryEl.hidden = false;

    const missingAny =
      !payload.title || !payload.company || desc.length === 0;
    summaryEl.className = missingAny ? "summary err" : "summary ok";
  }
}

async function getActiveTab() {
  const [tab] = await browserApi.tabs.query({
    active: true,
    currentWindow: true,
  });
  return tab ?? null;
}

async function runCapture() {
  $("send-btn").disabled = true;
  $("send-btn").hidden = true;
  $("preview").hidden = true;
  lastPayload = null;

  const tab = await getActiveTab();
  if (!tab || !tab.url) {
    setStatus("No active tab.", "err");
    return;
  }
  if (!isCapturableUrl(tab.url)) {
    setStatus("This page cannot be captured.", "err");
    return;
  }

  // Inject the content script on demand (activeTab grant only applies after
  // the user-initiated action that opened this popup). This makes the
  // extension a true no-op until the user explicitly clicks Capture.
  try {
    await injectContentScript(tab.id, "content.js");
  } catch (err) {
    setStatus(`Could not inject content script: ${err.message}`, "err");
    return;
  }

  let response;
  try {
    response = await browserApi.tabs.sendMessage(tab.id, {
      type: "CAPTURE_CURRENT_PAGE",
    });
  } catch (err) {
    setStatus(`Content script did not respond: ${err.message}`, "err");
    return;
  }
  if (!response || !response.ok) {
    setStatus(`Capture failed: ${response?.error ?? "unknown error"}`, "err");
    return;
  }

  lastPayload = response.payload;
  showPreview(lastPayload);
  setStatus("Captured. Review fields, then send.", "ok");
  $("send-btn").hidden = false;
  $("send-btn").disabled = false;
}

async function sendToBackend() {
  if (!lastPayload) return;
  $("send-btn").disabled = true;
  const endpoint = await captureEndpoint();
  setStatus(`Sending to ${endpoint}…`, "ok");
  try {
    const { status, body } = await postCapture(lastPayload, endpoint);
    if (status >= 200 && status < 300) {
      renderSendResult(body);
    } else {
      const safeError = typeof body?.detail === "string" ? body.detail : `HTTP ${status}`;
      setStatus(`Capture failed: ${safeError}`, "err");
      $("send-btn").disabled = false;
    }
  } catch (err) {
    setStatus(`Capture failed: ${err.message}`, "err");
    $("send-btn").disabled = false;
  }
}

function renderSendResult(body) {
  const jobId = body?.job_id ?? null;
  const autoConfirmed = body?.auto_confirmed === true;
  if (autoConfirmed && jobId) {
    const reused = body?.job_reused === true;
    setStatus(
      reused
        ? "Captured. Job already exists in JobApplicator."
        : "Captured. Open in JobApplicator.",
      "ok",
    );
    showJobLink(jobId);
  } else {
    setStatus("Captured. Review in Captures.", "ok");
  }
}

async function refreshBackendStatus() {
  const base = await getBackendBaseUrl();
  $("backend-url").textContent = base;
  $("frontend-link").href = DEFAULT_FRONTEND_BASE;
  const healthEl = $("backend-health");
  healthEl.textContent = "checking…";
  healthEl.className = "health";
  const result = await checkBackendHealth(base);
  if (result.ok) {
    healthEl.textContent = "Connected to backend";
    healthEl.className = "health ok";
  } else {
    healthEl.textContent =
      result.error && result.error.startsWith("Cloudflare")
        ? result.error
        : `Could not reach backend at ${result.base}`;
    healthEl.className = "health err";
  }
}

// Shown only on an application form. The work happens in the page: the
// content script reports there, so this popup may close straight away.
async function runFill(all) {
  hideJobLink();
  let tab;
  try {
    tab = await getActiveTab();
  } catch (err) {
    setStatus(`Could not read active tab: ${err.message}`, "error");
    return;
  }
  try {
    await injectContentScript(tab.id, "application_fill.js");
    const response = await browserApi.tabs.sendMessage(tab.id, { type: "FILL_APPLICATION_PAGE", all });
    if (!response || !response.ok) throw new Error((response && response.error) || "No response.");
    setStatus(
      all
        ? "Filling. Progress is shown on the page. Pages are saved as they are finished; nothing is submitted."
        : "Filling. Progress is shown on the page; nothing is saved or submitted.",
      "ok"
    );
  } catch (err) {
    setStatus(`Could not start filling: ${err.message}`, "error");
  }
}

// New jobs at the Workday companies, and Microsoft, on the app's watchlist, read by this
// browser for the same reason. Slow on purpose: a few minutes for ten companies.
async function runWorkdayScan() {
  const button = $("scan-workday-btn");
  button.disabled = true;
  setStatus("Reading each careers site, slowly. Leave this open; it can take several minutes.", "ok");
  try {
    const response = await browserApi.runtime.sendMessage({ type: "SCAN_WORKDAY_SOURCES" });
    if (!response || !response.ok) throw new Error((response && response.error) || "No response.");
    const { total, created, listed, stopped, unfinished, errors } = response.data;
    if (!total) {
      setStatus("The app's watchlist has no Workday or Microsoft boards. Add one on the Discover page.", "ok");
    } else {
      const parts = [`Read ${total} ${total === 1 ? "company" : "companies"}: ${listed} matching jobs listed, ${created} new in the app's Discover page.`];
      if (stopped.length) parts.push(`Turned away by: ${stopped.join(", ")}. Open one of their job pages, pass its check if shown, and try again later.`);
      if (unfinished.length) parts.push(`Not read to the end: ${unfinished.join(", ")}. Look there for more jobs.`);
      if (errors.length) parts.push(`Failed: ${errors.join("; ")}`);
      setStatus(parts.join(" "), stopped.length || errors.length ? "error" : "ok");
    }
  } catch (err) {
    setStatus(`Could not scan: ${err && err.message ? err.message : err}`, "error");
  } finally {
    button.disabled = false;
  }
}

// The jobs in the WhatsApp chat open in this tab. The page is read once, on
// this press; only titles and links leave it.
async function runChatJobs() {
  const button = $("chat-jobs-btn");
  button.disabled = true;
  $("chat-links").hidden = true;
  setStatus("Reading the messages on the page…", "ok");
  try {
    const tab = await getActiveTab();
    await injectContentScript(tab.id, "chat_page.js");
    const page = await browserApi.tabs.sendMessage(tab.id, { type: "READ_OPEN_CHAT" });
    if (!page || !page.ok) throw new Error((page && page.error) || "The page did not answer.");
    const { messages, jobs, open, cut } = page.data;
    if (!messages) throw new Error("No messages found. Open the group first, then press this again.");
    setStatus(`Found ${jobs.length} job ${jobs.length === 1 ? "link" : "links"}. Reading the postings; leave this open.`, "ok");
    const response = await browserApi.runtime.sendMessage({ type: "SEND_CHAT_JOBS", jobs });
    if (!response || !response.ok) throw new Error((response && response.error) || "No response.");
    setStatus(chatSummary(response.data, cut), "ok");
    showChatLinks(open.slice(-10).reverse());
  } catch (err) {
    setStatus(`Could not get the jobs: ${err && err.message ? err.message : err}`, "err");
  } finally {
    button.disabled = false;
  }
}

// The jobs on the Jobify page open in this tab: ten on a list, or the one job.
async function runJobify() {
  const button = $("jobify-btn");
  button.disabled = true;
  setStatus("Reading the jobs on this page, one at a time. This takes about 20 seconds.", "ok");
  try {
    const tab = await getActiveTab();
    await injectContentScript(tab.id, "jobify_page.js");
    const answer = await browserApi.tabs.sendMessage(tab.id, { type: "READ_JOBIFY_PAGE" });
    if (!answer || !answer.ok) throw new Error((answer && answer.error) || "The page did not answer.");
    const { page, result } = answer.data;
    if (!page.listed) throw new Error("No jobs found on this page. Open a list of jobs or one job, then press this again.");
    setStatus([chatSummary(result, 0), jobifyNotes(page)].filter(Boolean).join(" "), page.stopped ? "error" : "ok");
  } catch (err) {
    setStatus(`Could not get the jobs: ${err && err.message ? err.message : err}`, "error");
  } finally {
    button.disabled = false;
  }
}

/** Links only the user can open (LinkedIn posts), newest first. */
function showChatLinks(urls) {
  const box = $("chat-links");
  box.replaceChildren();
  box.hidden = !urls.length;
  if (!urls.length) return;
  box.append("LinkedIn links to open yourself, newest first:");
  for (const url of urls) {
    const link = document.createElement("a");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = url;
    const row = document.createElement("div");
    row.append(link);
    box.append(row);
  }
}

// Workday turns programs away, so the app cannot ask it which postings are
// still up. This browser can: it asks one posting at a time.
async function runPostingCheck() {
  const button = $("check-postings-btn");
  button.disabled = true;
  setStatus("Asking Workday about each posting, one at a time. This takes a couple of seconds per job.", "ok");
  try {
    const response = await browserApi.runtime.sendMessage({ type: "CHECK_WORKDAY_POSTINGS" });
    if (!response || !response.ok) throw new Error((response && response.error) || "No response.");
    const { asked, gone, stopped, total } = response.data;
    if (!total) {
      setStatus("The app has no Workday jobs to check.", "ok");
    } else if (stopped) {
      setStatus(
        `Workday stopped answering (HTTP ${stopped}) after ${asked} of ${total}. ` +
          "Open any Workday job page in this browser, pass its check if it shows one, and try again later.",
        "error"
      );
    } else {
      setStatus(
        `Checked ${asked} of ${total}: ${gone} ${gone === 1 ? "posting is" : "postings are"} gone. Reload the Jobs page in the app.`,
        "ok"
      );
    }
  } catch (err) {
    setStatus(`Could not check: ${err.message}`, "error");
  } finally {
    button.disabled = false;
  }
}

async function showFillButton() {
  try {
    const tab = await getActiveTab();
    const url = tab.url || "";
    $("jobify-btn").hidden = !isJobify(url);
    $("chat-jobs-btn").hidden = !url.startsWith("https://web.whatsapp.com/");
    // From the posting only the whole run makes sense: it presses Apply first.
    $("fill-btn").hidden = !isWorkdayApplication(url);
    $("fill-all-btn").hidden =
      !isWorkdayApplication(url) &&
      !isWorkdayPosting(url) &&
      !careersJobApiPath(url) &&
      !formPlatform(url) &&
      !leverPostingUrl(url);
  } catch {
    $("fill-btn").hidden = true;
    $("fill-all-btn").hidden = true;
  }
}

function openOptionsPage(event) {
  event.preventDefault();
  if (typeof browserApi.runtime.openOptionsPage === "function") {
    browserApi.runtime.openOptionsPage();
  } else {
    // Older browsers: open the options page in a new tab as a fallback.
    const url = browserApi.runtime.getURL("options.html");
    browserApi.tabs.create({ url });
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("capture-btn").addEventListener("click", runCapture);
  $("send-btn").addEventListener("click", sendToBackend);
  $("fill-btn").addEventListener("click", () => runFill(false));
  $("fill-all-btn").addEventListener("click", () => runFill(true));
  $("chat-jobs-btn").addEventListener("click", runChatJobs);
  $("jobify-btn").addEventListener("click", runJobify);
  $("check-postings-btn").addEventListener("click", runPostingCheck);
  $("scan-workday-btn").addEventListener("click", runWorkdayScan);
  $("version").textContent = browserApi.runtime.getManifest().version;
  showFillButton();
  $("options-link").addEventListener("click", openOptionsPage);
  refreshBackendStatus();
});
