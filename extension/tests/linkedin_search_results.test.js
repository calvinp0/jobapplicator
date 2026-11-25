import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

import { JSDOM } from "jsdom";
import { beforeAll, describe, expect, it } from "vitest";

import { parseJobPage, parseLinkedInJob } from "../src/parser.js";

const here = path.dirname(fileURLToPath(import.meta.url));

async function loadFixtureDocument(name) {
  const html = await readFile(path.join(here, "..", "fixtures", name), "utf8");
  return new JSDOM(html).window.document;
}

const SEARCH_URL =
  "https://www.linkedin.com/jobs/search-results/?currentJobId=4100000001&keywords=platform%20engineer";

describe("parseLinkedInJob — /jobs/search-results/ hashed-class layout", () => {
  let document;
  let payload;

  beforeAll(async () => {
    document = await loadFixtureDocument("linkedin_job_search_results.html");
    payload = parseLinkedInJob({ document, url: SEARCH_URL });
  });

  it("reads title, company and location from the detail pane", () => {
    expect(payload.title).toBe("Platform Engineer");
    expect(payload.company).toBe("Example Corp");
    expect(payload.location).toBe("Springfield, Example State, Exampleland");
    expect(payload.external_job_id).toBe("4100000001");
    expect(payload.source_platform).toBe("linkedin");
  });

  it("reports which fields matched", () => {
    expect(payload.diagnostics.selectors_matched).toMatchObject({
      title: true,
      company: true,
      location: true,
      description: true,
    });
  });

  it("keeps the description and the apply method", () => {
    expect(payload.description_text).toContain("Example Corp builds tools");
    expect(payload.application_method).toBe("external");
  });

  it("never reads another job from the results list", () => {
    const text = [payload.title, payload.company, payload.location].join(" ");
    expect(text).not.toContain("Data Analyst");
    expect(text).not.toContain("Other Example Ltd");
    expect(text).not.toContain("Shelbyville");
  });

  it("does not take the promoted line for a location", () => {
    expect(payload.location).not.toMatch(/promoted|responses managed/i);
  });

  it("goes through the page dispatcher the same way", () => {
    const viaDispatch = parseJobPage({ document, url: SEARCH_URL });
    expect(viaDispatch.title).toBe("Platform Engineer");
    expect(viaDispatch.location).toBe("Springfield, Example State, Exampleland");
  });

  it("ignores a detail link that points at a different job than the URL", () => {
    const other = parseLinkedInJob({
      document,
      url: "https://www.linkedin.com/jobs/search-results/?currentJobId=4199999999",
    });
    expect(other.company).toBeNull();
    expect(other.location).toBeNull();
    expect(other.title).not.toBe("Platform Engineer");
  });

  it("still finds the open job when the URL carries no job id", () => {
    const noId = parseLinkedInJob({
      document,
      url: "https://www.linkedin.com/jobs/search-results/?keywords=platform%20engineer",
    });
    expect(noId.title).toBe("Platform Engineer");
    expect(noId.company).toBe("Example Corp");
  });

  it("leaves location empty when the metadata line is missing", async () => {
    const doc = await loadFixtureDocument("linkedin_job_search_results.html");
    for (const p of doc.querySelectorAll("p")) {
      if (/clicked apply/.test(p.textContent)) p.remove();
    }
    const result = parseLinkedInJob({ document: doc, url: SEARCH_URL });
    expect(result.title).toBe("Platform Engineer");
    expect(result.location).toBeNull();
  });
});
