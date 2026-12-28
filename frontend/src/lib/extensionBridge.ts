/**
 * Asks the browser extension for work only a browser can do, through its
 * bridge script on this page (extension/src/app_bridge_core.js). The page
 * posts a request to its own window and waits for the answer with the same id.
 */

const FROM_APP = "jobapply-app";
const FROM_EXTENSION = "jobapply-extension";

export type ExtensionRequest =
  | "PING"
  | "SCAN_WORKDAY_SOURCES"
  | "SCAN_COMPANY_ROLES"
  | "CHECK_WORKDAY_POSTINGS";

export class ExtensionMissing extends Error {
  constructor() {
    super("The browser extension did not answer.");
    this.name = "ExtensionMissing";
  }
}

let counter = 0;

/** ``extra`` is sent along; the bridge passes on only the fields it knows. */
export function askExtension<T>(
  type: ExtensionRequest,
  timeoutMs: number,
  extra: Record<string, string> = {},
): Promise<T> {
  const id = `${Date.now()}-${++counter}`;
  return new Promise<T>((resolve, reject) => {
    const done = () => {
      window.clearTimeout(timer);
      window.removeEventListener("message", onMessage);
    };
    const timer = window.setTimeout(() => {
      done();
      reject(new ExtensionMissing());
    }, timeoutMs);
    function onMessage(event: MessageEvent) {
      const data = event.data as {
        source?: string;
        id?: string;
        ok?: boolean;
        data?: T;
        error?: string;
      } | null;
      if (event.source !== window || !data || data.source !== FROM_EXTENSION || data.id !== id) return;
      done();
      if (data.ok) resolve(data.data as T);
      else reject(new Error(data.error || "The extension could not do it."));
    }
    window.addEventListener("message", onMessage);
    window.postMessage({ ...extra, source: FROM_APP, type, id }, window.location.origin);
  });
}

/** The installed extension's version, or null when there is none. */
export async function extensionVersion(): Promise<string | null> {
  try {
    // Builds before 0.2 do not say, and all called themselves 0.1.0.
    return (await askExtension<{ version?: string }>("PING", 600)).version ?? "0.1.0";
  } catch {
    return null;
  }
}

/** Below zero when `a` is older than `b`. */
export function compareVersions(a: string, b: string): number {
  const [x, y] = [a, b].map((version) => version.split(".").map(Number));
  for (let i = 0; i < 3; i += 1) if (x[i] !== y[i]) return (x[i] || 0) - (y[i] || 0);
  return 0;
}

/** Whether the extension, with its bridge, is installed in this browser. */
export async function extensionIsThere(): Promise<boolean> {
  try {
    await askExtension("PING", 600);
    return true;
  } catch {
    return false;
  }
}

export interface WorkdayCheckResult {
  asked: number;
  gone: number;
  /** The HTTP status that made the extension stop early, or 0. */
  stopped: number;
  total: number;
}

/** About 1.5 s per posting in the extension, so allow plenty. */
export const checkWorkdayPostings = () =>
  askExtension<WorkdayCheckResult>("CHECK_WORKDAY_POSTINGS", 10 * 60 * 1000);

export interface WorkdayScanResult {
  /** Workday boards on the watchlist. */
  total: number;
  listed: number;
  created: number;
  /** Companies whose site turned the browser away. */
  stopped: string[];
  /** Companies with more results than a scan reads; not sent before 0.2.1. */
  unfinished?: string[];
  errors: string[];
}

/** Reads each Workday board slowly on purpose: minutes for ten companies. */
export const scanWorkdayBoards = () =>
  askExtension<WorkdayScanResult>("SCAN_WORKDAY_SOURCES", 30 * 60 * 1000);

/** Reads one company's Workday boards for its referral shortlist. */
export const scanCompanyWorkday = (company: string) =>
  askExtension<WorkdayScanResult>("SCAN_COMPANY_ROLES", 30 * 60 * 1000, { company });
