import { describe, expect, it, vi } from "vitest";

import { FROM_APP, FROM_EXTENSION, handleAppMessage } from "../src/app_bridge_core.js";

const win = { location: { origin: "http://localhost:5173", port: "5173" } };
const event = (data, over = {}) => ({ source: win, origin: win.location.origin, data, ...over });
const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("handleAppMessage", () => {
  it("ignores a page on any other local port", () => {
    const other = { location: { origin: "http://localhost:3000", port: "3000" } };
    const send = vi.fn();
    const post = vi.fn();
    const ping = { source: other, origin: other.location.origin, data: { source: FROM_APP, type: "PING", id: "1" } };
    expect(handleAppMessage(ping, { window: other, send, post })).toBe(false);
    expect(post).not.toHaveBeenCalled();
  });

  it("answers a ping without waking the background", () => {
    const send = vi.fn();
    const post = vi.fn();
    expect(handleAppMessage(event({ source: FROM_APP, type: "PING", id: "1" }), { window: win, send, post, version: "1.2.3" })).toBe(true);
    expect(send).not.toHaveBeenCalled();
    expect(post).toHaveBeenCalledWith({ source: FROM_EXTENSION, id: "1", ok: true, data: { ready: true, version: "1.2.3" } });
  });

  it("asks again when the background was not there, and only then", async () => {
    const nobody = new Error("Could not establish connection. Receiving end does not exist.");
    const sleep = vi.fn(async () => {});
    const run = async (send) => {
      const post = vi.fn();
      handleAppMessage(event({ source: FROM_APP, type: "SCAN_WORKDAY_SOURCES", id: "9" }), { window: win, send, post, sleep });
      await flush();
      return [send.mock.calls.length, post.mock.calls[0][0]];
    };
    expect(await run(vi.fn().mockRejectedValueOnce(nobody).mockRejectedValueOnce(nobody).mockResolvedValue({ ok: true, data: 1 }))).toEqual([
      3,
      { source: FROM_EXTENSION, id: "9", ok: true, data: 1 },
    ]);
    const [tries, answer] = await run(vi.fn().mockRejectedValue(nobody));
    expect(tries).toBe(5);
    expect(answer.error).toMatch(/Restart the browser/);
    // Any other failure may have come after the work began.
    expect((await run(vi.fn().mockRejectedValue(new Error("port closed"))))[0]).toBe(1);
  });

  it("passes the Workday check to the background and posts its answer", async () => {
    const send = vi.fn(async () => ({ ok: true, data: { asked: 3, gone: 1, stopped: 0, total: 3 } }));
    const post = vi.fn();
    handleAppMessage(event({ source: FROM_APP, type: "CHECK_WORKDAY_POSTINGS", id: "2" }), { window: win, send, post });
    await flush();
    expect(send).toHaveBeenCalledWith({ type: "CHECK_WORKDAY_POSTINGS" });
    expect(post).toHaveBeenCalledWith({
      source: FROM_EXTENSION,
      id: "2",
      ok: true,
      data: { asked: 3, gone: 1, stopped: 0, total: 3 },
    });
  });

  it("passes the Workday board scan to the background", async () => {
    const send = vi.fn(async () => ({ ok: true, data: { total: 2, created: 1, listed: 5, stopped: [], errors: [] } }));
    const post = vi.fn();
    handleAppMessage(event({ source: FROM_APP, type: "SCAN_WORKDAY_SOURCES", id: "9" }), { window: win, send, post });
    await flush();
    expect(send).toHaveBeenCalledWith({ type: "SCAN_WORKDAY_SOURCES" });
    expect(post.mock.calls[0][0]).toMatchObject({ id: "9", ok: true, data: { created: 1 } });
  });

  it("passes a company scan with the company name only", async () => {
    const send = vi.fn(async () => ({ ok: true, data: { total: 1, created: 0, listed: 30, stopped: [], errors: [] } }));
    const post = vi.fn();
    handleAppMessage(
      event({ source: FROM_APP, type: "SCAN_COMPANY_ROLES", id: "10", company: "nvidia", url: "https://evil.example" }),
      { window: win, send, post },
    );
    await flush();
    expect(send).toHaveBeenCalledWith({ type: "SCAN_COMPANY_ROLES", company: "nvidia" });
    expect(post.mock.calls[0][0]).toMatchObject({ id: "10", ok: true, data: { listed: 30 } });
  });

  it("reports a background failure", async () => {
    const post = vi.fn();
    handleAppMessage(event({ source: FROM_APP, type: "CHECK_WORKDAY_POSTINGS", id: "3" }), {
      window: win,
      send: async () => ({ ok: false, error: "backend is off" }),
      post,
    });
    await flush();
    expect(post).toHaveBeenCalledWith({ source: FROM_EXTENSION, id: "3", ok: false, error: "backend is off" });
  });

  it("ignores other types, other windows and other origins", () => {
    const send = vi.fn();
    const post = vi.fn();
    const deps = { window: win, send, post };
    expect(handleAppMessage(event({ source: FROM_APP, type: "CAPTURE_JOB", id: "4" }), deps)).toBe(false);
    expect(handleAppMessage(event({ source: FROM_APP, type: "PING", id: "5" }, { source: {} }), deps)).toBe(false);
    expect(handleAppMessage(event({ source: FROM_APP, type: "PING", id: "6" }, { origin: "https://evil.example" }), deps)).toBe(false);
    expect(handleAppMessage(event({ type: "PING", id: "7" }), deps)).toBe(false);
    expect(send).not.toHaveBeenCalled();
    expect(post).not.toHaveBeenCalled();
  });
});
