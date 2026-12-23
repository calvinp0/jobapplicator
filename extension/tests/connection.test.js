import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FROM_APP, handleAppMessage } from "../src/app_bridge_core.js";
import { defines, parseConnection, withAddress } from "../scripts/connection.mjs";

const SECRET = "s".repeat(40);
const good = { app_url: "https://jobs.example.com", client_id: "abc123.access", client_secret: SECRET };
const parse = (over = {}) => parseConnection(JSON.stringify({ ...good, ...over }));

describe("local.json", () => {
  it("is read, with or without a slash at the end", () => {
    expect(parse()).toEqual({ origin: "https://jobs.example.com", id: "abc123.access", secret: SECRET });
    expect(parse({ app_url: "https://jobs.example.com/" }).origin).toBe("https://jobs.example.com");
  });

  it.each([
    [{ app_url: "http://jobs.example.com" }, /app_url/],
    [{ app_url: "https://jobs.example.com/jobs" }, /app_url/],
    [{ app_url: "https://jobs.example.com:8443" }, /app_url/],
    [{ app_url: "jobs.example.com" }, /app_url/],
    [{ client_id: "abc123" }, /client_id/],
    [{ client_secret: "short" }, /client_secret/],
  ])("is refused when wrong: %o", (over, message) => {
    expect(() => parse(over)).toThrow(message);
  });

  it("adds only the app's own address to a manifest", () => {
    const script = { matches: ["http://localhost/*"], js: ["app_bridge.js"] };
    const pattern = "https://jobs.example.com/*";
    const chrome = withAddress({ permissions: ["storage"], host_permissions: ["a"], content_scripts: [script] }, parse());
    expect(chrome.host_permissions).toEqual(["a", pattern]);
    expect(chrome.permissions).toEqual(["storage"]);
    expect(chrome.content_scripts[0].matches).toEqual(["http://localhost/*", pattern]);
    const firefox = withAddress({ permissions: ["storage"], content_scripts: [script] }, parse());
    expect(firefox.permissions).toEqual(["storage", pattern]);
    expect(withAddress(chrome, null)).toBe(chrome);
  });
});

describe("requests to a public app", () => {
  let api;
  let connection;
  beforeEach(async () => {
    for (const [name, value] of Object.entries(defines(parse()))) vi.stubGlobal(name, JSON.parse(value));
    vi.resetModules();
    connection = await import("../src/connection.js");
    api = await import("../src/api.js");
  });
  afterEach(() => vi.unstubAllGlobals());

  it("carry the key, without the browser's cookies", async () => {
    const fetch = vi.fn(async () => new Response("[]", { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    await api.postCapture({ title: "x" });
    const [url, options] = fetch.mock.calls[0];
    expect(url).toBe("https://jobs.example.com/api/captures");
    expect(options.credentials).toBe("omit");
    expect(options.headers).toMatchObject({
      "Content-Type": "application/json",
      "CF-Access-Client-Id": "abc123.access",
      "CF-Access-Client-Secret": SECRET,
    });
    expect(connection.DEFAULT_FRONTEND_BASE).toBe("https://jobs.example.com");
    expect(api.jobWorkspaceUrl("7")).toBe("https://jobs.example.com/jobs/7");
  });

  it("never send the key anywhere else", async () => {
    const fetch = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    for (const url of ["http://localhost:8000/health", "https://jobs.example.com.evil.test/api", "http://jobs.example.com/api"]) {
      await api.request(url);
    }
    expect(JSON.stringify(fetch.mock.calls)).not.toContain(SECRET);
  });

  it("say so when Cloudflare refuses the key", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ type: "opaqueredirect", status: 0, ok: false })));
    await expect(api.workdayScanPlan()).rejects.toThrow(/did not accept the extension's key/);
    expect((await api.checkBackendHealth()).error).toMatch(/Cloudflare/);
  });
});

describe("the bridge of an extension built for a public address", () => {
  it("answers there and not on a local copy", () => {
    const ask = (origin, port) => {
      const win = { location: { origin, port } };
      const post = vi.fn();
      handleAppMessage(
        { source: win, origin, data: { source: FROM_APP, type: "PING", id: "1" } },
        { window: win, send: vi.fn(), post, appOrigin: "https://jobs.example.com" },
      );
      return post.mock.calls.length;
    };
    expect(ask("https://jobs.example.com", "")).toBe(1);
    expect(ask("http://localhost:5173", "5173")).toBe(0);
    expect(ask("https://other.example.com", "")).toBe(0);
  });
});
