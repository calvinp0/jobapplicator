import { describe, it, expect } from "vitest";
import { readFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { JSDOM } from "jsdom";

import { parseJobPage, parseLinkedInJob } from "../src/parser.js";

const fixturesDir = resolve(dirname(fileURLToPath(import.meta.url)), "..", "fixtures");

async function load(name) {
  const html = await readFile(resolve(fixturesDir, name), "utf8");
  return new JSDOM(html).window.document;
}

const UUID = "11111111-aaaa-4000-8000-000000000001";
const PAYLOAD_KEYS = [
  "application_method",
  "capture_method",
  "company",
  "description_text",
  "diagnostics",
  "external_job_id",
  "external_url",
  "location",
  "page_text",
  "page_title",
  "raw_text",
  "selected_text",
  "source_platform",
  "title",
];

describe("parseJobPage - Greenhouse DOM", () => {
  const url = "https://boards.greenhouse.io/example-co/jobs/4012345";

  it("parses the classic layout", async () => {
    const p = parseJobPage({ document: await load("greenhouse_job.html"), url });
    expect(Object.keys(p).sort()).toEqual(PAYLOAD_KEYS);
    expect(p.source_platform).toBe("greenhouse");
    expect(p.capture_method).toBe("browser_extension_current_page");
    expect(p.external_url).toBe(url);
    expect(p.external_job_id).toBe("example-co:4012345");
    expect(p.title).toBe("Staff Platform Engineer");
    expect(p.company).toBe("Example Corp");
    expect(p.location).toBe("Toronto, Canada");
    expect(p.application_method).toBe("external");
    expect(p.description_text).toContain("Design the platform");
    expect(p.description_text).toContain("Responsibilities");
    expect(p.description_text).not.toContain("<");
    expect(p.diagnostics.extractor).toBe("greenhouse");
    expect(p.diagnostics.selectors_matched).toEqual({ title: true, company: true, location: true, description: true });
  });

  it("uses the DOM company when JSON-LD has none and records it", async () => {
    const document = await load("greenhouse_job.html");
    const s = document.createElement("script");
    s.type = "application/ld+json";
    s.textContent = JSON.stringify({
      "@type": "JobPosting",
      title: "Staff Platform Engineer",
      description: "<p>From JSON-LD</p>",
    });
    document.head.appendChild(s);
    const p = parseJobPage({ document, url });
    expect(p.company).toBe("Example Corp");
    expect(p.description_text).toBe("From JSON-LD");
    expect(p.diagnostics.matched_selectors.company).not.toBe("jsonld");
    expect(p.diagnostics.matched_selectors.description).toBe("jsonld");
    expect(p.diagnostics.jsonld.job_postings_found).toBe(1);
  });

  it("refuses the board index page", async () => {
    const document = await load("greenhouse_board_index.html");
    expect(() => parseJobPage({ document, url: "https://boards.greenhouse.io/example-co" })).toThrow(/Not a job page/);
  });
});

describe("parseJobPage - Lever DOM", () => {
  const url = `https://jobs.lever.co/example-co/${UUID}`;

  it("parses the posting layout", async () => {
    const p = parseJobPage({ document: await load("lever_job.html"), url });
    expect(Object.keys(p).sort()).toEqual(PAYLOAD_KEYS);
    expect(p.source_platform).toBe("lever");
    expect(p.external_job_id).toBe(`example-co:${UUID}`);
    expect(p.title).toBe("Senior Data Analyst");
    expect(p.company).toBe("Example Corp");
    expect(p.location).toBe("Montreal, Canada");
    expect(p.description_text).toContain("study invented metrics");
    expect(p.description_text).toContain("Build reports");
    expect(p.diagnostics.extractor).toBe("lever");
  });

  it("gives the same id for the /apply URL", async () => {
    const p = parseJobPage({ document: await load("lever_job.html"), url: `${url}/apply` });
    expect(p.external_job_id).toBe(`example-co:${UUID}`);
  });
});

describe("parseJobPage - literal tag names in visible text", () => {
  const url = "https://boards.greenhouse.io/example-co/jobs/4012345";
  const page = `<!doctype html><html><head><title>t</title></head><body>
    <div id="header">
      <h1 class="app-title">Frontend Engineer (&lt;canvas&gt; / WebGL)</h1>
    </div>
    <div id="content"><p>You know the &lt;svg&gt; element well and ship React daily.</p>
      <h3>Benefits</h3><ul><li>Remote work</li></ul></div>
  </body></html>`;

  it("keeps a DOM description after a literal <svg>", () => {
    const p = parseJobPage({ document: new JSDOM(page).window.document, url });
    expect(p.description_text).toContain("You know the <svg> element well and ship React daily.");
    expect(p.description_text).toContain("Benefits");
    expect(p.description_text).toContain("- Remote work");
  });

  it("keeps a DOM title that contains a literal <canvas>", () => {
    const p = parseJobPage({ document: new JSDOM(page).window.document, url });
    expect(p.title).toBe("Frontend Engineer (<canvas> / WebGL)");
  });

  it("keeps a JSON-LD description after a literal <svg>", () => {
    const ld = JSON.stringify({
      "@type": "JobPosting",
      title: "Web Engineer",
      description: "<p>You know the &lt;svg&gt; element well.</p><p>Benefits include time off.</p>",
    });
    const html = `<!doctype html><head><script type="application/ld+json">${ld}</script></head><body></body>`;
    const p = parseJobPage({
      document: new JSDOM(html).window.document,
      url: "https://careers.example.com/jobs/1",
    });
    expect(p.description_text).toContain("<svg> element well.");
    expect(p.description_text).toContain("Benefits include time off.");
  });
});

describe("parseJobPage - Ashby title fallback", () => {
  it("labels an og:title-only Ashby page like any other platform", () => {
    const html = `<!doctype html><head>
      <meta property="og:title" content="Data Engineer @ Example Corp">
      <meta property="og:description" content="Build invented pipelines."></head><body></body>`;
    const p = parseJobPage({
      document: new JSDOM(html).window.document,
      url: `https://jobs.ashbyhq.com/example-co/${UUID}`,
    });
    expect(p.title).toBe("Data Engineer");
    expect(p.company).toBe("Example Corp");
    expect(p.diagnostics.fallbacks_used.og_title).toBe(true);
    expect(p.diagnostics.selectors_matched.title).toBe(false);
  });
});

describe("parseJobPage - Ashby JSON-LD", () => {
  const url = `https://jobs.ashbyhq.com/example-co/${UUID}`;

  it("reads a JSON-LD-only SPA shell", async () => {
    const p = parseJobPage({ document: await load("ashby_job.html"), url });
    expect(Object.keys(p).sort()).toEqual(PAYLOAD_KEYS);
    expect(p.source_platform).toBe("ashby");
    expect(p.external_job_id).toBe(`example-co:example-co/${UUID}`);
    expect(p.title).toBe("Machine Learning Engineer");
    expect(p.company).toBe("Example Corp");
    expect(p.location).toBe("Vancouver, BC, CA");
    expect(p.description_text).toContain("Train and ship invented models.");
    expect(p.description_text).toContain("Own the training pipeline");
    expect(p.description_text).not.toContain("<");
    expect(p.application_method).toBe("external");
    expect(p.diagnostics.extractor).toBe("ashby");
  });

  it("marks title and description matched so the retry loop stops", async () => {
    const p = parseJobPage({ document: await load("ashby_job.html"), url });
    expect(p.diagnostics.selectors_matched.title).toBe(true);
    expect(p.diagnostics.selectors_matched.description).toBe(true);
  });
});

describe("parseJobPage - company site JobPosting", () => {
  const url = "https://careers.example.com/jobs/sre-1042";

  it("parses the posting past a malformed block", async () => {
    const document = await load("company_site_jobposting.html");
    const before = document.body.innerHTML;
    const p = parseJobPage({ document, url });
    expect(Object.keys(p).sort()).toEqual(PAYLOAD_KEYS);
    expect(p.source_platform).toBe("company_site");
    expect(p.capture_method).toBe("browser_extension_current_page");
    expect(p.title).toBe("Site Reliability Engineer");
    expect(p.company).toBe("Example Corp");
    expect(p.location).toBe("Ottawa, ON, CA; Halifax, NS, CA");
    expect(p.application_method).toBe("external");
    expect(p.diagnostics.extractor).toBe("jsonld");
    expect(p.diagnostics.jsonld.blocks_malformed).toBe(1);
    expect(p.diagnostics.jsonld.identifier).toBe("SRE-1042");
    expect(document.body.innerHTML).toBe(before);
  });

  it("returns plain text with no markup or script content", async () => {
    const p = parseJobPage({ document: await load("company_site_jobposting.html"), url });
    expect(p.description_text).not.toMatch(/[<>]/);
    expect(p.description_text).not.toContain("alert");
    expect(p.description_text).toContain("Keep the invented services running.");
    expect(p.description_text).toMatch(/Carry the pager\n.*Write runbooks/s);
    expect(p.description_text).toContain("Apply today & join us.");
  });

  it("does not use the JSON-LD identifier as the external job id", async () => {
    const p = parseJobPage({ document: await load("company_site_jobposting.html"), url });
    expect(p.external_job_id).toBeNull();
  });

  it("lets the URL id win over the JSON-LD identifier on an ATS host", async () => {
    const p = parseJobPage({
      document: await load("company_site_jobposting.html"),
      url: "https://boards.greenhouse.io/example-co/jobs/4012345",
    });
    expect(p.source_platform).toBe("greenhouse");
    expect(p.external_job_id).toBe("example-co:4012345");
    expect(p.diagnostics.jsonld.identifier).toBe("SRE-1042");
  });

  it("caps title, company and location at 512 and description at 20000", async () => {
    const document = new JSDOM(
      `<script type="application/ld+json">${JSON.stringify({
        "@type": "JobPosting",
        title: "T".repeat(900),
        hiringOrganization: { name: "C".repeat(900) },
        jobLocation: { address: "L".repeat(900) },
        description: "word ".repeat(10000),
      })}</script><body>x</body>`,
    ).window.document;
    const p = parseJobPage({ document, url });
    expect(p.title.length).toBe(512);
    expect(p.company.length).toBe(512);
    expect(p.location.length).toBe(512);
    expect(p.description_text.length).toBeLessThanOrEqual(20000);
  });
});

describe("parseJobPage - rejection", () => {
  it("throws for a random page", async () => {
    const document = await load("non_linkedin_page.html");
    expect(() => parseJobPage({ document, url: "https://example.com/random" })).toThrow(/Not a job page/);
  });

  it("throws for non-http(s) URLs", async () => {
    const document = await load("non_linkedin_page.html");
    expect(() => parseJobPage({ document, url: "chrome://extensions" })).toThrow(/Not a job page/);
    expect(() => parseJobPage({ document, url: "about:addons" })).toThrow(/Not a job page/);
  });
});

describe("parseJobPage - LinkedIn", () => {
  const cases = [
    ["linkedin_job_full.html", "https://www.linkedin.com/jobs/view/4012345678/"],
    ["linkedin_job_collections.html", "https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4012345678"],
    ["linkedin_job_sdui.html", "https://www.linkedin.com/jobs/view/4012345678/"],
  ];

  for (const [name, url] of cases) {
    it(`matches parseLinkedInJob for ${name}`, async () => {
      const a = parseJobPage({ document: await load(name), url, selectedText: "sel" });
      const b = parseLinkedInJob({ document: await load(name), url, selectedText: "sel" });
      expect(a).toEqual(b);
      expect(a.diagnostics.extractor).toBe("linkedin");
    });
  }

  it("ignores an injected JobPosting block on a LinkedIn page", async () => {
    const url = cases[0][1];
    const document = await load(cases[0][0]);
    const s = document.createElement("script");
    s.type = "application/ld+json";
    s.textContent = JSON.stringify({ "@type": "JobPosting", title: "Injected" });
    document.head.appendChild(s);
    const p = parseJobPage({ document, url });
    expect(p.diagnostics.extractor).toBe("linkedin");
    expect(p.title).not.toBe("Injected");
  });
});
