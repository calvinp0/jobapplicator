// Tiny helper used by the popup to POST captures to the local backend.
// Kept separate from the parser so the parser stays free of fetch/chrome deps.

import {
  DEFAULT_BACKEND_BASE_URL,
  getBackendBaseUrl,
  normalizeBaseUrl,
} from "./storage.js";

// Frontend lives on Vite's default dev port.
export const DEFAULT_FRONTEND_BASE = "http://localhost:5173";

// Default capture endpoint, derived from DEFAULT_BACKEND_BASE_URL. Exposed
// for tests / docs; runtime code should prefer captureEndpoint() which
// honors the user's configured backend base URL.
export const DEFAULT_CAPTURE_ENDPOINT = `${DEFAULT_BACKEND_BASE_URL}/captures`;

/**
 * Build the frontend URL for a job workspace.
 *
 * @param {string} jobId
 * @param {string} [base=DEFAULT_FRONTEND_BASE]
 * @returns {string}
 */
export function jobWorkspaceUrl(jobId, base = DEFAULT_FRONTEND_BASE) {
  return `${base}/jobs/${jobId}`;
}

/**
 * Resolve the capture endpoint from the configured backend base URL.
 *
 * @returns {Promise<string>}
 */
export async function captureEndpoint() {
  const base = await getBackendBaseUrl();
  return `${normalizeBaseUrl(base)}/captures`;
}

/**
 * Health-probe the configured backend so the popup can tell the user
 * whether the local cockpit is reachable before they attempt a capture.
 *
 * @param {string} [base] Override the configured base URL (used by the
 *   options page to test a value the user hasn't saved yet).
 * @returns {Promise<{ ok: boolean, status?: number, error?: string, base: string }>}
 */
export async function checkBackendHealth(base) {
  const resolved = normalizeBaseUrl(base ?? (await getBackendBaseUrl()));
  try {
    const response = await fetch(`${resolved}/health`, { method: "GET" });
    return { ok: response.ok, status: response.status, base: resolved };
  } catch (err) {
    return {
      ok: false,
      error: err && err.message ? err.message : String(err),
      base: resolved,
    };
  }
}

/**
 * POST a normalized capture payload to the local backend.
 *
 * @param {object} payload  Normalized capture payload (see parser.js).
 * @param {string} [endpoint]  Optional override; defaults to the
 *   configured backend base URL + "/captures".
 * @returns {Promise<{ status: number, body: any }>}
 */
export async function postCapture(payload, endpoint) {
  const target = endpoint ?? (await captureEndpoint());
  const response = await fetch(target, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ...payload,
      captured_at: new Date().toISOString(),
    }),
  });
  let body = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  return { status: response.status, body };
}

// --- Application form filling ---------------------------------------------
//
// These run in the background script. A content script's fetch carries the
// page's origin, which the backend's CORS policy refuses on purpose: the
// employer's page must not be able to read the applicant's data.

async function backendUrl(path, params) {
  const base = normalizeBaseUrl(await getBackendBaseUrl());
  const query = params ? `?${new URLSearchParams(params)}` : "";
  return `${base}${path}${query}`;
}

async function readJson(response) {
  let body = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (!response.ok) {
    const detail = body && body.detail ? body.detail : `HTTP ${response.status}`;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return body;
}

/** Work experience, education, contact details and file names for a job. */
export async function getApplicationFormData(url) {
  return readJson(await fetch(await backendUrl("/application-form", { url })));
}

/** One file to upload, as ``{name, type, base64}`` (messages cannot carry a Blob). */
export async function getApplicationFile(url, name) {
  const response = await fetch(await backendUrl("/application-form/file", { url, name }));
  if (!response.ok) throw new Error(`Could not read ${name} (HTTP ${response.status}).`);
  const bytes = new Uint8Array(await response.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return {
    name,
    type: response.headers.get("content-type") || "application/octet-stream",
    base64: btoa(binary),
  };
}

/** Start answering questions; resolves to ``{request_id}``. */
export async function startApplicationAnswers(url, fields, step) {
  const response = await fetch(await backendUrl("/application-form/answers"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, fields, step: step || "" }),
  });
  return readJson(response);
}

/** ``{status: "pending" | "done" | "error", answers?, error?}`` */
export async function pollApplicationAnswers(requestId) {
  return readJson(
    await fetch(await backendUrl(`/application-form/answers/${encodeURIComponent(requestId)}`))
  );
}

/** Make sure the job has a resume, tailoring one if not; resolves to ``{request_id}``. */
export async function startResume(url, posting) {
  const response = await fetch(await backendUrl("/application-form/resume"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      url,
      title: posting.title || "",
      company: posting.company || "",
      location: posting.location || "",
      job_description: posting.description || "",
    }),
  });
  return readJson(response);
}

/** ``{status: "pending" | "done" | "error", stage?, result?, error?}`` */
export async function pollResume(requestId) {
  return readJson(await fetch(await backendUrl(`/application-form/resume/${encodeURIComponent(requestId)}`)));
}

/** Whether the app asked for the application at ``url`` to be filled: ``{start}``. */
export async function claimFill(url) {
  const response = await fetch(await backendUrl("/application-form/launch/claim"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  });
  return readJson(response);
}

/** Tell the app how far a fill got. */
export async function reportFill(url, state, step, detail) {
  const response = await fetch(await backendUrl("/application-form/progress"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, state, step: step || "", detail: detail || "" }),
  });
  return readJson(response);
}

/** The postings only a browser can ask about: ``[{job_id, title, url}]``. */
export async function postingsForBrowser() {
  return readJson(await fetch(await backendUrl("/jobs/browser-check/postings")));
}

/** Store what a job's site answered the browser for its posting. */
export async function reportPostingAnswer(jobId, answer) {
  const response = await fetch(await backendUrl(`/jobs/${encodeURIComponent(jobId)}/posting-answer`), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(answer),
  });
  return readJson(response);
}

/** The Workday sources and filter the browser should read (see workday_scan.js). */
export async function workdayScanPlan() {
  return readJson(await fetch(await backendUrl("/discovery/browser-scan/plan")));
}

/** What to read for one company's referral scan (its Workday boards). */
export async function companyScanPlan(company) {
  const query = new URLSearchParams({ company: String(company || "") });
  return readJson(await fetch(await backendUrl(`/company-roles/browser-plan?${query}`)));
}

/** Hand what was read of one Workday board to the company's shortlist. */
export async function reportCompanyScan(result) {
  const response = await fetch(await backendUrl("/company-roles/browser-results"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(result),
  });
  return readJson(response);
}

/** Hand one Workday source's postings to the backend to be filtered and filed. */
export async function reportWorkdayScan(result) {
  const response = await fetch(await backendUrl("/discovery/browser-scan/results"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(result),
  });
  return readJson(response);
}
