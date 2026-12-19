// Content script: fill the application form on the current page.
//
// Injected when the user presses "Fill this application page" in the popup.
// It gets its data from the background script, fills the page through
// workday_form.js, and shows what it did in a panel on the page. The popup
// can close as soon as the fill has started.
//
// Asked to do the whole application, it saves each finished page with the
// page's own "Save and Continue" and goes on to the next. It never presses
// Submit: it stops on the last page, and on any page that needs the applicant.

import { browserApi } from "./browser_api.js";
import {
  STATUS,
  applyAnswers,
  continueButton,
  currentStep,
  employerName,
  fillKnownFields,
  formReady,
  applyButton,
  careersJobApiPath,
  isWorkdayApplication,
  isWorkdayPosting,
  lastApplicationButton,
  openQuestions,
  pageErrors,
  settled,
  submitButton,
  postingApiPath,
  postingSearchPath,
  postingText,
  sleep,
  waitFor,
} from "./workday_form.js";
import { parseJobPage } from "./parser.js";
import * as board from "./simple_form.js";

const PANEL_ID = "jobapply-fill-panel";
const POLL_MS = 2000;
const SLOW_TIMEOUT_MS = 6 * 60 * 1000;
const RESUME_TIMEOUT_MS = 50 * 60 * 1000;
const STEP_TIMEOUT_MS = 45 * 1000;
const MAX_PAGES = 8;

async function ask(type, payload = {}) {
  const response = await browserApi.runtime.sendMessage({ type, ...payload });
  if (!response || !response.ok) {
    throw new Error((response && response.error) || "The extension's background script did not answer.");
  }
  return response.data;
}

function panel() {
  let el = document.getElementById(PANEL_ID);
  if (el) return el;
  el = document.createElement("div");
  el.id = PANEL_ID;
  el.setAttribute("role", "status");
  el.style.cssText = [
    "position:fixed",
    "right:16px",
    "bottom:16px",
    "z-index:2147483647",
    "width:380px",
    "max-height:60vh",
    "overflow:auto",
    "background:#fff",
    "color:#111",
    "border:1px solid #888",
    "border-radius:8px",
    "box-shadow:0 4px 16px rgba(0,0,0,.25)",
    "padding:12px 14px",
    "font:13px/1.45 system-ui,sans-serif",
  ].join(";");
  document.body.appendChild(el);
  return el;
}

function line(text, colour) {
  const p = document.createElement("div");
  p.textContent = text;
  if (colour) p.style.color = colour;
  p.style.margin = "2px 0";
  return p;
}

function show(title, rows = []) {
  const el = panel();
  el.replaceChildren();
  const head = document.createElement("div");
  head.style.cssText = "display:flex;justify-content:space-between;font-weight:600;margin-bottom:6px";
  const name = document.createElement("span");
  name.textContent = title;
  const close = document.createElement("button");
  close.textContent = "Close";
  close.style.cssText = "border:0;background:none;color:#555;cursor:pointer;font:inherit";
  close.addEventListener("click", () => el.remove());
  head.append(name, close);
  el.append(head, ...rows);
}

const COLOUR = { resume: "#2e7d32", model: "#1565c0", attention: "#e65100" };

const isOpen = (r) => r.status === STATUS.FAILED || r.status === STATUS.NEEDS_YOU;

function pageRows(page) {
  const { step, report, warnings } = page;
  const filled = report.filter((r) => r.status === STATUS.FILLED);
  const fromModel = filled.filter((r) => r.source === "model");
  const unchanged = report.filter((r) => r.status === STATUS.UNCHANGED);
  const open = report.filter(isOpen);
  const head = line(
    `${step || "This page"}: ${filled.length} filled (${fromModel.length} by Claude), ` +
      `${unchanged.length} already right, ${open.length} left for you` +
      (page.saved ? ". Saved." : ".")
  );
  head.style.fontWeight = "600";
  head.style.marginTop = "8px";
  const rows = [head];
  for (const item of open) rows.push(line(`• ${item.field}: ${item.note || "not filled"}`, COLOUR.attention));
  for (const item of fromModel) {
    rows.push(line(`• ${item.field} → ${item.value} (${item.note || "no reason given"})`, COLOUR.model));
  }
  for (const item of filled.filter((r) => r.source !== "model")) {
    rows.push(line(`• ${item.field}`, COLOUR.resume));
  }
  for (const warning of warnings) rows.push(line(`Note: ${warning}`, COLOUR.attention));
  return rows;
}

// What the app is told, from the panel's own title: the panel is the one
// place every outcome passes through.
function fillState(title) {
  if (/^(Filling|Starting)/.test(title)) return "filling";
  if (/^Ready for you/.test(title)) return "ready";
  if (/^Could not/.test(title)) return "error";
  return "needs_you";
}

let lastTold = "";

function tellApp(title, pages, closing) {
  const state = fillState(title);
  const step = (pages[pages.length - 1] || {}).step || currentStep(document) || "";
  // While filling, the text changes every moment: say it once per page.
  const key = state === "filling" ? `${state}|${step}` : `${state}|${step}|${closing}`;
  if (key === lastTold) return;
  lastTold = key;
  const detail = state === "filling" ? "" : closing || title;
  ask("APPLICATION_FILL_PROGRESS", { url: window.location.href, state, step, detail }).catch(() => {});
}

function render(title, pages, closing, colour) {
  tellApp(title, pages, closing);
  const rows = pages.flatMap(pageRows);
  if (closing) {
    const last = line(closing, colour);
    last.style.marginTop = "8px";
    rows.push(last);
  }
  show(title, rows);
}

/** Start a slow backend job and poll until it is done. */
async function slowResult(startType, pollType, payload, key, { timeout = SLOW_TIMEOUT_MS, onStage } = {}) {
  const { request_id: requestId } = await ask(startType, payload);
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    const result = await ask(pollType, { requestId });
    if (result.status === "done") return result[key];
    if (onStage && result.stage) onStage(result.stage);
    if (result.status === "error") throw new Error(result.error || "The backend failed.");
    await sleep(POLL_MS);
  }
  throw new Error("It took too long.");
}

const answersFor = (url, questions, step) =>
  slowResult(
    "APPLICATION_FORM_ANSWERS_START",
    "APPLICATION_FORM_ANSWERS_POLL",
    { url, fields: questions, step },
    "answers"
  );

// Firefox resolves a content script's relative address against the extension,
// not the page, so the site's own address is spelled out.
async function siteJson(path, body) {
  const response = await fetch(new URL(path, window.location.origin).href, {
    method: body ? "POST" : "GET",
    headers: body ? { Accept: "application/json", "Content-Type": "application/json" } : { Accept: "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) throw new Error(`The site answered ${response.status}.`);
  return response.json();
}

/** The posting as the site serves it, by its address or else by its id. */
async function postingInfo(url) {
  try {
    const info = (await siteJson(postingApiPath(url))).jobPostingInfo;
    if (info && info.jobDescription) return info;
  } catch {
    // An application reached another way has an address the site does not serve.
  }
  const id = (url.match(/[A-Z]{1,4}-?\d{4,}/g) || []).pop();
  const search = postingSearchPath(url);
  if (!id || !search) return {};
  const found = await siteJson(search, { appliedFacets: {}, limit: 20, offset: 0, searchText: id });
  const hit = (found.jobPostings || []).find((p) => (p.bulletFields || []).includes(id) || String(p.externalPath).includes(id));
  if (!hit) return {};
  return (await siteJson(search.replace(/\/jobs$/, "") + hit.externalPath)).jobPostingInfo || {};
}

/** The posting, read from the employer's own site. Empty fields when unreadable. */
async function posting(url) {
  const found = { title: "", location: "", company: employerName(url), description: "" };
  if (!postingApiPath(url)) return found;
  try {
    const info = await postingInfo(url);
    found.title = clip(info.title);
    found.location = clip(info.location);
    found.description = postingText(document, info.jobDescription);
  } catch {
    // Left empty: the backend says what it could not do without it.
  }
  return found;
}

const clip = (value) => String(value || "").replace(/\s+/g, " ").trim().slice(0, 300);

// The resume being tailored for this job, if any: one per page load. It is
// started early and waited for on the page that uploads it.
let resumeWork = null;
let resumeStage = "";

function startResumeWork(url, known) {
  if (resumeWork) return;
  resumeWork = (known ? Promise.resolve(known) : posting(url))
    .then((found) =>
      slowResult("APPLICATION_FORM_RESUME_START", "APPLICATION_FORM_RESUME_POLL", { url, posting: found }, "result", {
        timeout: RESUME_TIMEOUT_MS,
        onStage: (text) => {
          resumeStage = text;
        },
      })
    )
    .then(
      (result) => ({ result }),
      (err) => ({ error: err && err.message ? err.message : String(err) })
    );
}

/** Wait for the resume; returns notes for the panel. */
async function awaitResume(progress) {
  const tick = setInterval(
    () => progress(`Creating a resume for this job. This takes about ten minutes. ${resumeStage}`),
    POLL_MS
  );
  let outcome;
  try {
    outcome = await resumeWork;
  } finally {
    clearInterval(tick);
  }
  resumeWork = null;
  if (outcome.error) return [`A resume was not created: ${outcome.error}`];
  const { result } = outcome;
  if (!result.created) return [];
  const quality = result.quality || {};
  const notes = [
    `A resume was created for this job and attached: ${result.resume_file}` +
      (quality.pages ? ` (${quality.pages} page${quality.pages === 1 ? "" : "s"})` : "") +
      ". Nobody has read it yet: open it in the app before you submit.",
  ];
  for (const finding of quality.findings || []) notes.push(`Resume check: ${finding}`);
  return notes;
}

let running = false;
let stopRequested = false;

/** Fill the page now on screen. Throws when the data cannot be read. */
async function fillOnePage(url, progress, all) {
  progress("Waiting for the page to load.");
  const unloaded = "The form did not finish loading. Press the fill button again once you can see it.";
  if (!(await formReady(document))) throw new Error(unloaded);
  await settled(document);
  // Workday can redraw the form once more after it first appears.
  if (!(await formReady(document))) throw new Error(unloaded);
  progress("Reading your resume and profile.");
  let data = await ask("APPLICATION_FORM_DATA", { url });
  const uploadsHere = Boolean(document.querySelector('[data-automation-id="attachments-FileUpload"]'));
  const resumeNotes = [];
  if (!data.resume_file && (all || uploadsHere)) startResumeWork(url);
  if (resumeWork && uploadsHere) {
    resumeNotes.push(...(await awaitResume(progress)));
    data = await ask("APPLICATION_FORM_DATA", { url });
  }
  const wanted = [data.resume_file, ...(data.attachments || [])].filter(Boolean);
  const files = [];
  // Notes about the resume belong on the page that uses it.
  const experienceHere = Boolean(document.querySelector('[aria-labelledby="Work-Experience-section"]'));
  const warnings = [...resumeNotes, ...(uploadsHere || experienceHere ? data.warnings || [] : [])];
  if (document.querySelector('[data-automation-id="attachments-FileUpload"]')) {
    for (const item of wanted) {
      try {
        files.push(await ask("APPLICATION_FORM_FILE", { url, name: item.name }));
      } catch (err) {
        warnings.push(err.message);
      }
    }
  }
  progress("Filling fields from your resume and profile.");
  const known = await fillKnownFields(document, data, files);
  const report = [...known.report];

  // An application must not be saved past the upload page without its resume.
  const uploads = document.querySelector('[data-automation-id="attachments-FileUpload"]');
  if (uploads && !data.resume_file) {
    report.push({
      field: "Resume",
      status: STATUS.NEEDS_YOU,
      note: `No exported resume has ${data.external_job_id || "this job's id"} in its file name. Export one, or attach it yourself.`,
    });
  }

  const questions = await openQuestions(document, known.handled);
  if (questions.length) {
    progress(`Answering ${questions.length} question(s). This can take a minute.`);
    try {
      const answers = await answersFor(url, questions, known.step || currentStep(document));
      report.push(...(await applyAnswers(document, questions, answers)));
    } catch (err) {
      warnings.push(`Questions were not answered: ${err.message}`);
    }
  }
  return { step: known.step || currentStep(document), report, warnings, saved: false };
}

async function stepChanged(from) {
  const deadline = Date.now() + STEP_TIMEOUT_MS;
  while (Date.now() < deadline) {
    await sleep(500);
    const now = currentStep(document);
    if (now && now !== from) return true; // the next fill waits for the page to settle
  }
  return false;
}

/**
 * From the job posting, start the application: read the posting (its text is
 * what a resume is tailored to), press Apply and "Use My Last Application",
 * and wait for the form. Returns what stopped it, or null.
 */
async function openApplication(url, progress, pressApply) {
  if (pressApply) {
    progress("Reading the job posting.");
    const data = await ask("APPLICATION_FORM_DATA", { url });
    if (!data.resume_file) startResumeWork(url);
    const apply = applyButton(document);
    if (!apply) return "The Apply button was not found. Press it yourself, then press the fill button again. (A resume for this job is being prepared meanwhile if it had none.)";
    // Workday may load the form as a new page, which ends this script: the
    // background script then starts the fill again on the form.
    await ask("APPLICATION_FILL_CONTINUE").catch(() => {});
    apply.click();
  }
  progress("Opening the application.");
  const deadline = Date.now() + STEP_TIMEOUT_MS;
  let chosen = false;
  while (Date.now() < deadline) {
    await sleep(500);
    if (currentStep(document)) {
      await ask("APPLICATION_FILL_ARRIVED").catch(() => {});
      return null;
    }
    const last = !chosen && lastApplicationButton(document);
    if (last) {
      chosen = true;
      last.click();
    }
  }
  return chosen
    ? "The application form did not open. If Workday asks you to sign in, sign in, then press the fill button again."
    : "\"Use My Last Application\" was not offered. Choose how to apply (and sign in if asked), then press the fill button again.";
}

/**
 * From a careers site that sends applicants on to Workday: read the job there,
 * start its resume if it has none, and go to the Workday application. This
 * script ends with the page; the background script starts it again there.
 */
async function leaveCareersSite(path, progress) {
  progress("Reading the job posting.");
  const info = await siteJson(path);
  const applyUrl = String(info.apply_redirect_url || "");
  if (!isWorkdayApplication(applyUrl) && !isWorkdayPosting(applyUrl)) {
    return "This job does not lead to a Workday application. Open the application yourself, then press the fill button again.";
  }
  const data = await ask("APPLICATION_FORM_DATA", { url: applyUrl });
  if (!data.resume_file) {
    const found = {
      title: clip(info.name),
      location: clip(info.location),
      company: employerName(applyUrl),
      description: postingText(document, info.job_description),
    };
    await ask("APPLICATION_FORM_RESUME_START", { url: applyUrl, posting: found });
  }
  await ask("APPLICATION_FILL_CONTINUE").catch(() => {});
  progress("Opening the application on Workday. If filling does not start there by itself, press the fill button again.");
  window.location.assign(applyUrl);
  return null;
}

// ---------------------------------------------------------------------------
// Greenhouse and Lever: the whole application is one page.

/** The posting's text. Greenhouse shows it above the form; Lever on the page before. */
async function boardPosting(url, doc = document) {
  const found = { title: "", location: "", company: board.boardName(url), description: "" };
  try {
    let at = url;
    let page = doc;
    const lever = board.leverPostingUrl(url);
    if (lever && board.formPlatform(url) === "lever") {
      const html = await (await fetch(lever)).text();
      page = new DOMParser().parseFromString(html, "text/html");
      at = lever;
    }
    const job = parseJobPage({ document: page, url: at, selectedText: "" });
    found.title = clip(job.title);
    found.location = clip(job.location);
    found.company = clip(job.company) || found.company;
    found.description = String(job.description_text || "");
  } catch {
    // Left empty: the backend says what it could not do without it.
  }
  return found;
}

/** A Lever posting: start the resume from its text, then open its form. */
async function leaveLeverPosting(url, progress) {
  progress("Reading the job posting.");
  const data = await ask("APPLICATION_FORM_DATA", { url });
  if (!data.resume_file) {
    await ask("APPLICATION_FORM_RESUME_START", { url, posting: await boardPosting(url) });
  }
  progress("Opening the application form. Press the fill button again there.");
  window.location.assign(`${board.leverPostingUrl(url)}/apply`);
}

async function runBoardForm(url) {
  running = true;
  const pages = [];
  const working = (text) => render("Filling this application…", pages, text);
  try {
    working("Waiting for the form to load.");
    if (!(await waitFor(() => board.listFields(document).length, { timeout: 20000, interval: 200 }))) {
      throw new Error("No application form was found on this page.");
    }
    working("Reading your resume and profile.");
    let data = await ask("APPLICATION_FORM_DATA", { url });
    const notes = [];
    if (!data.resume_file) {
      startResumeWork(url, await boardPosting(url));
      notes.push(...(await awaitResume(working)));
      data = await ask("APPLICATION_FORM_DATA", { url });
    }
    let resume = null;
    if (data.resume_file) {
      try {
        resume = await ask("APPLICATION_FORM_FILE", { url, name: data.resume_file.name });
      } catch (err) {
        notes.push(err.message);
      }
    }
    working("Filling fields from your resume and profile.");
    const known = await board.fillKnown(document, data, resume);
    const report = [...known.report];
    for (const lot of await board.openQuestions(document, known.handled)) {
      working(`Answering ${lot.questions.length} question(s). This can take a minute.`);
      try {
        const answers = await answersFor(url, lot.questions, lot.step || "Application");
        report.push(...(await board.applyAnswers(document, lot.questions, answers)));
      } catch (err) {
        notes.push(`Questions were not answered: ${err.message}`);
      }
    }
    pages.push({ step: "Application", report, warnings: notes, saved: false });
    const open = report.filter(isOpen).length;
    const written = report.filter((r) => r.status === STATUS.FILLED && r.source === "model").length;
    const parts = [];
    if (open) parts.push(`${open} item(s) need you.`);
    if (written) parts.push(`Claude answered ${written} question(s) (outlined in blue): read them and change what is wrong.`);
    parts.push("Read the form through and press Submit yourself. Nothing has been submitted.");
    render(open ? "Stopped: the application needs you" : "Ready for you: the application", pages, parts.join(" "), open ? COLOUR.attention : undefined);
  } catch (err) {
    render("Could not fill this page", pages, err && err.message ? err.message : String(err), COLOUR.attention);
  } finally {
    running = false;
  }
}

/**
 * Fill the page, and with ``all`` keep going: save each finished page with
 * the page's own "Save and Continue" and fill the next, until something needs
 * the applicant or the last page is reached. Never submits.
 */
async function run(all) {
  if (running) return;
  let url = window.location.href;
  if (board.formPlatform(url)) return runBoardForm(url);
  if (board.leverPostingUrl(url)) {
    return leaveLeverPosting(url, (text) => render("Starting this application…", [], text)).catch((err) =>
      render("Could not start this application", [], err && err.message ? err.message : String(err), COLOUR.attention)
    );
  }
  const onPosting = isWorkdayPosting(url);
  const careersPath = careersJobApiPath(url);
  const startable = onPosting || Boolean(careersPath);
  if (!isWorkdayApplication(url) && !(all && startable)) {
    show("Could not fill this page", [
      line(
        startable
          ? "This is the job posting. Use \"Fill the application up to review\" here, or press Apply first."
          : "This is not a job posting or a Workday application page.",
        COLOUR.attention
      ),
    ]);
    return;
  }
  running = true;
  stopRequested = false;
  const pages = [];
  const working = (text) => {
    render("Filling this application…", pages, text);
    const stop = document.createElement("button");
    stop.textContent = "Stop after this page";
    stop.style.cssText = "margin-top:8px;cursor:pointer;font:inherit";
    stop.addEventListener("click", () => {
      stopRequested = true;
      stop.disabled = true;
    });
    if (all) panel().append(stop);
  };
  try {
    if (careersPath) {
      const problem = await leaveCareersSite(careersPath, working);
      if (problem) render("Stopped at: the job posting", pages, problem, COLOUR.attention);
      return;
    }
    if (onPosting || !currentStep(document)) {
      const problem = await openApplication(url, working, onPosting);
      if (problem) {
        render("Stopped at: the job posting", pages, problem, COLOUR.attention);
        return;
      }
      url = window.location.href;
    }
    for (let i = 0; i < MAX_PAGES; i++) {
      const page = await fillOnePage(url, working, all);
      pages.push(page);
      const open = page.report.filter(isOpen).length;
      if (!all) {
        render(`Filled: ${page.step}`, pages, "Check the page, then press its Save and Continue button yourself.");
        return;
      }
      const written = page.report.filter((r) => r.status === STATUS.FILLED && r.source === "model").length;
      if (written && !open) {
        // Nothing Claude wrote is saved unread: the page waits for the applicant.
        render(
          `Stopped at: ${page.step}`,
          pages,
          `Claude answered ${written} question(s) on this page (outlined in blue). Read them and change what is ` +
            "wrong; the page is not saved. Then press the fill button again to carry on.",
          COLOUR.model
        );
        return;
      }
      if (open) {
        render(
          `Stopped at: ${page.step}`,
          pages,
          `${open} item(s) on this page need you. Finish them, then press the fill button again to carry on.`,
          COLOUR.attention
        );
        return;
      }
      const next = continueButton(document);
      if (!next && !submitButton(document)) {
        render(
          `Stopped at: ${page.step}`,
          pages,
          "The page's Save and Continue button was not found or is switched off. Press it yourself, then press the fill button again.",
          COLOUR.attention
        );
        return;
      }
      if (!next) {
        render(
          `Ready for you: ${page.step}`,
          pages,
          "This is the last page. Read it through and press Submit yourself. Nothing has been submitted."
        );
        return;
      }
      if (stopRequested) {
        render(`Stopped at: ${page.step}`, pages, "Stopped as you asked. This page is filled but not saved.");
        return;
      }
      working(`Saving ${page.step}.`);
      next.click();
      if (!(await stepChanged(page.step))) {
        const errors = pageErrors(document);
        render(
          `Stopped at: ${page.step}`,
          pages,
          errors.length
            ? `Workday did not accept this page: ${errors.join(" ")}`
            : "Workday did not move to the next page. Look for its error message on the page.",
          COLOUR.attention
        );
        return;
      }
      page.saved = true;
    }
  } catch (err) {
    const message = err && err.message ? err.message : String(err);
    render("Could not fill this page", pages, message, COLOUR.attention);
  } finally {
    running = false;
  }
}

// The popup injects this file each time the button is pressed; register the
// listener once per page.
if (!globalThis.__jobapplyFillListener) {
  globalThis.__jobapplyFillListener = true;
  browserApi.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (message && message.type === "FILL_APPLICATION_PAGE") {
      // Answer at once so the popup can close; progress is shown on the page.
      sendResponse({ ok: true, started: true });
      run(Boolean(message.all));
    }
    return false;
  });
}
