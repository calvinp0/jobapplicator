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

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const { method = "GET", body, signal } = options;
  const url = path.startsWith("http") ? path : `${API_BASE}${path}`;

  const init: RequestInit = {
    method,
    headers: { Accept: "application/json" },
    signal,
  };

  if (body !== undefined) {
    (init.headers as Record<string, string>)["Content-Type"] =
      "application/json";
    init.body = JSON.stringify(body);
  }

  const response = await fetch(url, init);
  const text = await response.text();
  const parsed = text ? safeParse(text) : null;

  if (!response.ok) {
    throw new ApiError(
      `Request to ${path} failed with status ${response.status}`,
      response.status,
      parsed,
    );
  }

  if (method !== "GET") announceDataChanged();
  return parsed as T;
}

export async function apiUpload<T>(
  path: string,
  formData: FormData,
  options: { signal?: AbortSignal } = {},
): Promise<T> {
  const url = path.startsWith("http") ? path : `${API_BASE}${path}`;
  // Intentionally do NOT set Content-Type: the browser sets the correct
  // multipart/form-data boundary header automatically for a FormData body.
  const response = await fetch(url, {
    method: "POST",
    headers: { Accept: "application/json" },
    body: formData,
    signal: options.signal,
  });
  const text = await response.text();
  const parsed = text ? safeParse(text) : null;

  if (!response.ok) {
    throw new ApiError(
      `Request to ${path} failed with status ${response.status}`,
      response.status,
      parsed,
    );
  }

  announceDataChanged();
  return parsed as T;
}

function safeParse(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}
