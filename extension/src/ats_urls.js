// URL helpers for hosted applicant-tracking-system job pages.
//
// The external job id form matches the one the backend discovery run files
// (backend/app/job_boards.py): "<board_token>:<posting id>". For Ashby the
// posting id is the whole URL path, so the id reads "<token>:<token>/<id>".

const GREENHOUSE_HOSTS = new Set(["boards.greenhouse.io", "job-boards.greenhouse.io"]);
const LEVER_HOSTS = new Set(["jobs.lever.co", "jobs.eu.lever.co"]);
const ASHBY_HOSTS = new Set(["jobs.ashbyhq.com"]);

const LEVER_ID_RE = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const DIGITS_RE = /^\d+$/;

function parseHttpUrl(url) {
  if (typeof url !== "string" || url.length === 0) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed : null;
  } catch {
    return null;
  }
}

function decodeSegment(segment) {
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

function pathSegments(parsed) {
  return parsed.pathname.split("/").filter(Boolean);
}

/**
 * Only http(s) pages can be captured.
 * @param {unknown} url
 * @returns {boolean}
 */
export function isCapturableUrl(url) {
  return parseHttpUrl(url) !== null;
}

/**
 * @param {unknown} url
 * @returns {"greenhouse" | "lever" | "ashby" | "company_site" | null}
 */
export function detectJobPlatform(url) {
  const parsed = parseHttpUrl(url);
  if (!parsed) return null;
  const host = parsed.hostname.toLowerCase();
  if (GREENHOUSE_HOSTS.has(host)) return "greenhouse";
  if (LEVER_HOSTS.has(host)) return "lever";
  if (ASHBY_HOSTS.has(host)) return "ashby";
  return "company_site";
}

function greenhouseId(parsed, segments) {
  if (segments[0] === "embed" && segments[1] === "job_app") {
    const token = (parsed.searchParams.get("for") || "").trim();
    const id = parsed.searchParams.get("token") || "";
    return token && DIGITS_RE.test(id) ? `${token}:${id}` : null;
  }
  if (segments.length >= 3 && segments[1] === "jobs" && DIGITS_RE.test(segments[2])) {
    return `${decodeSegment(segments[0]).trim()}:${segments[2]}`;
  }
  return null;
}

function leverId(segments) {
  if (segments.length < 2 || !LEVER_ID_RE.test(segments[1])) return null;
  if (segments.length > 3 || (segments.length === 3 && segments[2] !== "apply")) return null;
  return `${decodeSegment(segments[0]).trim()}:${segments[1]}`;
}

function ashbyId(segments) {
  let parts = segments;
  if (parts.length === 3 && parts[2] === "application") parts = parts.slice(0, 2);
  if (parts.length !== 2) return null;
  const token = decodeSegment(parts[0]).trim();
  return token ? `${token}:${parts.join("/")}` : null;
}

/**
 * Derive the external job id for a hosted Greenhouse, Lever or Ashby posting.
 * Returns null for board index pages and for any other host.
 *
 * @param {unknown} url
 * @returns {string | null}
 */
export function extractBoardJobId(url) {
  const parsed = parseHttpUrl(url);
  if (!parsed) return null;
  const platform = detectJobPlatform(url);
  const segments = pathSegments(parsed);
  if (platform === "greenhouse") return greenhouseId(parsed, segments);
  if (platform === "lever") return leverId(segments);
  if (platform === "ashby") return ashbyId(segments);
  return null;
}
