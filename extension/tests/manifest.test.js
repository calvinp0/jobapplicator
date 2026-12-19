import { describe, it, expect } from "vitest";
import { readFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");

async function manifest(name) {
  return JSON.parse(await readFile(resolve(root, name), "utf8"));
}

// Application forms span several page loads, and Firefox drops the one-press
// grant on each, so the fill has standing access to Workday's job sites only.
const WORKDAY = "https://*.myworkdayjobs.com/*";
// The app's "Apply" starts a fill on these too, with no button press there.
const BOARDS = ["https://job-boards.greenhouse.io/*", "https://boards.greenhouse.io/*", "https://jobs.lever.co/*"];
const LOCAL_BACKEND = ["http://127.0.0.1:8000/*", "http://localhost:8000/*"];

describe("manifest permissions", () => {
  it("chrome manifest keeps narrow access and declares no content scripts", async () => {
    const m = await manifest("manifest.json");
    expect(m.permissions).toEqual(["activeTab", "scripting", "storage"]);
    expect(m.host_permissions).toEqual(["https://www.linkedin.com/jobs/*", WORKDAY, ...BOARDS, ...LOCAL_BACKEND]);
    expect(m.content_scripts).toBeUndefined();
  });

  it("firefox manifest keeps narrow access and declares no content scripts", async () => {
    const m = await manifest("manifest.firefox.json");
    expect(m.permissions).toEqual([
      "activeTab",
      "storage",
      "https://www.linkedin.com/jobs/*",
      WORKDAY,
      ...BOARDS,
      ...LOCAL_BACKEND,
    ]);
    expect(m.content_scripts).toBeUndefined();
  });

  it("never requests wildcard hosts", async () => {
    for (const name of ["manifest.json", "manifest.firefox.json"]) {
      const text = await readFile(resolve(root, name), "utf8");
      expect(text).not.toContain("<all_urls>");
      expect(text).not.toContain("*://*/*");
    }
  });
});
