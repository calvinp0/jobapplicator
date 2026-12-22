const DEFAULT_BASE = "http://127.0.0.1:8000";

/**
 * Fired on ``window`` after any successful write (POST/PUT/PATCH/DELETE or
 * upload), so shell surfaces such as the sidebar stage counts can refetch
 * without every page wiring a callback.
 */
export const DATA_CHANGED_EVENT = "jobapply:data-changed";

function announceDataChanged(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(DATA_CHANGED_EVENT));
  }
}

export const API_BASE: string =
  (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, "") ??
  DEFAULT_BASE;

export class ApiError extends Error {
  status: number;
  body: unknown;

  constructor(message: string, status: number, body: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

/** Fired when the server says the sign-in has ended. */
export const SIGNED_OUT_EVENT = "jobapply:signed-out";

/**
 * Whether the site and the API share one address (``VITE_API_BASE=/api``), as
 * they do when the app runs on another computer than the one you look at.
 */
export const SERVED_TOGETHER = API_BASE.startsWith("/");

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
}

const PENDING_HEADER = "x-background-request";
/** Failed attempts in a row, about a minute, before giving up on a result. */
const MAX_POLL_FAILURES = 12;

/** Headers every request carries. */
export function apiHeaders(accept = "application/json"): Record<string, string> {
  const headers: Record<string, string> = { Accept: accept };
  // Cloudflare then answers an ended sign-in with 401 and not with a redirect
  // to its login page, which a script cannot follow.
  if (SERVED_TOGETHER) headers["X-Requested-With"] = "XMLHttpRequest";
  return headers;
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const { method = "GET", body, signal } = options;
  const headers = apiHeaders();
  const init: RequestInit = { method, headers, signal };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  return send<T>(path, init, method !== "GET");
}

export async function apiUpload<T>(
  path: string,
  formData: FormData,
  options: { signal?: AbortSignal } = {},
): Promise<T> {
  // Intentionally do NOT set Content-Type: the browser sets the correct
  // multipart/form-data boundary header automatically for a FormData body.
  return send<T>(
    path,
    { method: "POST", headers: apiHeaders(), body: formData, signal: options.signal },
    true,
  );
}

async function send<T>(
  path: string,
  init: RequestInit,
  isWrite: boolean,
): Promise<T> {
  const url = path.startsWith("http") ? path : `${API_BASE}${path}`;
  if (isWrite) {
    // Slow work then carries on without this connection, and its result is
    // asked for: see backend/app/background_requests.py.
    (init.headers as Record<string, string>).Prefer = "respond-async";
  }
  let response = await fetch(url, init);
  const pending = isWrite && response.status === 202
    ? response.headers?.get(PENDING_HEADER)
    : null;
  if (pending) response = await waitForResult(pending, init.signal);

  const text = await response.text();
  const parsed = text ? safeParse(text) : null;
  if (!response.ok) {
    if (response.status === 401 && SERVED_TOGETHER) {
      window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
    }
    throw new ApiError(
      `Request to ${path} failed with status ${response.status}`,
      response.status,
      parsed,
    );
  }

  if (isWrite) announceDataChanged();
  return parsed as T;
}

/**
 * Ask for the result of work the server is still doing. The server holds each
 * question open for a while, so this does not ask often. A phone that slept,
 * or a gap in the connection, only delays the answer.
 */
async function waitForResult(
  id: string,
  signal: AbortSignal | null | undefined,
): Promise<Response> {
  const url = `${API_BASE}/background-requests/${id}`;
  let failures = 0;
  for (;;) {
    let retryable: Response | null = null;
    try {
      const response = await fetch(url, { headers: apiHeaders(), signal });
      if (response.status === 202 && response.headers.get(PENDING_HEADER) === id) {
        failures = 0;
        continue;
      }
      // The proxy's own errors, sent while the server could not be reached.
      if (![502, 503, 504, 520, 522, 523, 524, 530].includes(response.status)) {
        return response;
      }
      retryable = response;
    } catch (error) {
      if (signal?.aborted) throw error;
      if (failures + 1 >= MAX_POLL_FAILURES) throw error;
    }
    failures += 1;
    if (retryable && failures >= MAX_POLL_FAILURES) return retryable;
    await new Promise((resolve) => setTimeout(resolve, 5000));
  }
}

function safeParse(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}
