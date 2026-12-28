import { afterEach, describe, expect, it } from "vitest";
import { summarizePostingCheck, workdayToAsk } from "../lib/postingCheck";
import latest from "../lib/extensionVersion.json";
import { askExtension, compareVersions, extensionVersion, extensionIsThere, ExtensionMissing } from "../lib/extensionBridge";

const NOW = Date.parse("2026-12-20T12:00:00Z");
const HOUR = 60 * 60 * 1000;
const WD = "https://acme.wd5.myworkdayjobs.com/en-US/Careers/job/Tel-Aviv/Engineer_JR1";
const row = (over: Record<string, unknown> = {}) => ({
  external_url: "https://boards.greenhouse.io/acme/jobs/1",
  applied_at: null,
  posting_state: "open" as const,
  posting_checked_at: new Date(NOW - HOUR).toISOString(),
  ...over,
});

describe("summarizePostingCheck", () => {
  it("counts the extension's Workday answers like any other site", () => {
    const rows = [
      row(),
      row({ external_url: WD, posting_state: "closed" }),
      row({ external_url: WD, posting_state: "open" }),
      row({ applied_at: "2026-12-01T00:00:00Z", posting_state: "closed" }),
    ];
    expect(summarizePostingCheck(rows, { now: NOW })).toBe("2 postings are still open and 1 gone.");
  });

  it("says LinkedIn is never checked, and why, instead of calling it a failure", () => {
    const rows = [row(), row({ external_url: "https://www.linkedin.com/jobs/view/1", posting_state: "unknown" })];
    const text = summarizePostingCheck(rows, { now: NOW });
    expect(text).toContain("1 LinkedIn job is never checked, because the app does not contact LinkedIn.");
    expect(text).not.toContain("did not answer");
  });

  it("asks about Workday only when the browser's answer is missing or old, and never once it is gone", () => {
    const fresh = row({ external_url: WD });
    const old = row({ external_url: WD, posting_checked_at: new Date(NOW - 73 * HOUR).toISOString() });
    const never = row({ external_url: WD, posting_checked_at: null, posting_state: "unknown" });
    const gone = row({ external_url: WD, posting_state: "closed", posting_checked_at: null });
    expect(workdayToAsk([fresh, old, never, gone, row()], NOW)).toEqual([old, never]);
    const text = summarizePostingCheck([fresh, old, never], { now: NOW, workdayHint: "Try later." });
    // The old answer still counts as open; both stale jobs are named.
    expect(text).toBe("2 postings are still open and 0 gone. 2 Workday jobs have no answer from the last 3 days. Try later.");
  });

  it("reports sites that did not answer", () => {
    const text = summarizePostingCheck([row({ posting_state: "unknown" })], { now: NOW });
    expect(text).toContain("1 site did not answer");
  });
});

describe("extension bridge", () => {
  it("compares versions by number, and finds none when nothing answers", async () => {
    expect(compareVersions("0.2.10", "0.2.9")).toBeGreaterThan(0);
    expect(compareVersions("0.1.0", latest.version)).toBeLessThan(0);
    expect(compareVersions(latest.version, latest.version)).toBe(0);
    expect(await extensionVersion()).toBeNull();
  });

  const listeners: Array<(e: MessageEvent) => void> = [];
  afterEach(() => {
    listeners.splice(0).forEach((l) => window.removeEventListener("message", l));
  });

  // A stand-in for the extension's bridge script, answering on this window.
  const fakeExtension = (answer: (type: string) => Record<string, unknown>) => {
    const listener = (event: MessageEvent) => {
      const data = event.data as { source?: string; type: string; id: string };
      if (data?.source !== "jobapply-app") return;
      window.dispatchEvent(
        new MessageEvent("message", {
          data: { source: "jobapply-extension", id: data.id, ...answer(data.type) },
          source: window,
        }),
      );
    };
    window.addEventListener("message", listener);
    listeners.push(listener);
  };

  it("finds no extension when nothing answers", async () => {
    expect(await extensionIsThere()).toBe(false);
    await expect(askExtension("PING", 10)).rejects.toBeInstanceOf(ExtensionMissing);
  });

  it("returns the extension's answer to the matching request", async () => {
    fakeExtension((type) =>
      type === "PING" ? { ok: true, data: { ready: true } } : { ok: true, data: { asked: 2, gone: 1, stopped: 0, total: 2 } },
    );
    expect(await extensionIsThere()).toBe(true);
    expect(await askExtension("CHECK_WORKDAY_POSTINGS", 1000)).toEqual({ asked: 2, gone: 1, stopped: 0, total: 2 });
  });

  it("passes on the extension's error", async () => {
    fakeExtension(() => ({ ok: false, error: "backend is off" }));
    await expect(askExtension("CHECK_WORKDAY_POSTINGS", 1000)).rejects.toThrow("backend is off");
  });

  it("counts a LinkedIn job marked as gone as gone", () => {
    const linkedIn = { external_url: "https://www.linkedin.com/jobs/view/1" };
    const text = summarizePostingCheck([row({ ...linkedIn, posting_state: "closed" }), row({ ...linkedIn, posting_state: "unknown" })], { now: NOW });
    expect(text).toMatch(/^0 postings are still open and 1 gone\. 1 LinkedIn job is never checked/);
  });
});
