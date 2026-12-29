import { JSDOM } from "jsdom";
import { describe, expect, it, vi } from "vitest";

import { isJobify, jobLink, jobifyNotes, listedJobs, readJobPage, readJobify } from "../src/jobify_jobs.js";

const LIST = "https://jobify360.co.il/jobs/ai-software-engineer";
const page = (html, url = LIST) => new JSDOM(`<body>${html}</body>`, { url }).window.document;
const card = (id, title, place, company) =>
  `<div class="c"><a href="https://jobify360.co.il"><i></i></a><a href="https://jobify360.co.il/jobs/${id}"><img alt="${company}" src="x"></a>
   <a href="https://jobify360.co.il/jobs/${id}"><h3>${title}</h3></a><span>${place}</span><span>${company}</span></div>`;
const CARDS = card("da05ab-id", "מפתח AI", "תל אביב - יפו", "Example Ltd") + card("4400000001-in", "LLM Engineer", "חיפה", "Acme") + card("279-jk", "Analyst", "רעננה", "Beta");
const list = () => page(`<h1>משרות</h1><div class="list">${CARDS}</div><a href="/jobs/Ai Software Engineer?page=2">2</a>`);

const POSTING = `<h1>LLM Engineer</h1><p>Acme</p><p>18,000-24,000 ₪ שכר משוער (AI)</p><p>השכר המצוין אינו פרסום של המעסיק</p>
  <h2>Description</h2><p>Build Python services.</p><ul><li>SQL</li></ul>
  <div>במקום לעבור לבד על אלפי מודעות, Jobify</div><h2>שאלות ותשובות עבור משרת LLM Engineer</h2><p>made up</p>
  <h2>משרות נוספות מומלצות עבורך</h2>${card("999-id", "Other", "אילת", "Else")}`;
const JSONLD = `<script type="application/ld+json">${JSON.stringify({
  "@type": "JobPosting", title: "LLM Engineer", description: "<p>From the data</p>", hiringOrganization: { name: "Acme" }, jobLocation: { address: { addressLocality: "חיפה", addressCountry: "IL" } },
})}</script>`;

describe("links", () => {
  it("knows a job from a list, and keeps LinkedIn's jobs under LinkedIn", () => {
    expect(jobLink("/jobs/4400000001-in", LIST).url).toBe("https://www.linkedin.com/jobs/view/4400000001");
    expect(jobLink("/jobs/da05ab-id?x=1", LIST).url).toBe("https://jobify360.co.il/jobs/da05ab-id");
    expect(["/jobs/ai-software-engineer", "/training/x-12", "https://example.com/jobs/12-in", "/jobs/Ai Software Engineer?page=2"].map((l) => jobLink(l, LIST))).toEqual([null, null, null, null]);
    expect([LIST, "https://jobify360.co.il.example.com/", ""].map(isJobify)).toEqual([true, false, false]);
  });
});

describe("a list", () => {
  it("reads each card once, with its own title, place and company", () => {
    expect(listedJobs(list(), LIST).map(({ title, location, company }) => [title, location, company])).toEqual([
      ["מפתח AI", "תל אביב - יפו", "Example Ltd"],
      ["LLM Engineer", "חיפה", "Acme"],
      ["Analyst", "רעננה", "Beta"],
    ]);
  });

  it("opens only new jobs, with a pause between, and reports one that is gone", async () => {
    const sleep = vi.fn(async () => {});
    const fetchImpl = vi.fn(async (url) => (url.includes("279") ? { status: 404 } : { status: 200, ok: true, text: async () => `<body>${POSTING}</body>` }));
    const unseen = vi.fn(async (urls) => urls.slice(1));
    const result = await readJobify(list(), LIST, { unseen, fetchImpl, sleep });
    expect(fetchImpl.mock.calls.map(([url]) => url)).toEqual(["https://jobify360.co.il/jobs/4400000001-in", "https://jobify360.co.il/jobs/279-jk"]);
    expect(sleep).toHaveBeenCalledTimes(1);
    expect(result).toMatchObject({ listed: 3, already: 1, gone: 1, bare: 0, stopped: 0 });
    expect(result.jobs).toEqual([
      { url: "https://www.linkedin.com/jobs/view/4400000001", title: "LLM Engineer", company: "Acme", location: "חיפה, Israel", description: expect.stringContaining("Build Python services.") },
    ]);
  });

  it("asks for nothing more after a refusal, and keeps what the list shows", async () => {
    const fetchImpl = vi.fn(async () => ({ status: 429 }));
    const result = await readJobify(list(), LIST, { unseen: async (urls) => urls, fetchImpl, sleep: async () => {} });
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(result).toMatchObject({ stopped: 429, bare: 3 });
    expect(result.jobs).toHaveLength(3);
    expect(jobifyNotes(result)).toContain("HTTP 429");
  });

  it("finds nothing on a page without jobs", async () => {
    const unseen = vi.fn();
    expect(await readJobify(page("<p>Hello</p>"), LIST, { unseen })).toMatchObject({ listed: 0, jobs: [] });
    expect(unseen).not.toHaveBeenCalled();
  });
});

describe("a job's page", () => {
  it("leaves out Jobify's salary guess, questions and other jobs", () => {
    const { description } = readJobPage(page(POSTING));
    expect(description).toContain("SQL");
    expect(description).not.toMatch(/24,000|במקום|made up|Other/);
  });

  it("prefers the page's own job data", () => {
    expect(readJobPage(page(JSONLD + POSTING))).toEqual({ title: "LLM Engineer", company: "Acme", location: "חיפה, IL", description: "From the data" });
  });

  it("reads the open job itself without asking for any page", async () => {
    const url = "https://jobify360.co.il/jobs/4400000001-in";
    const fetchImpl = vi.fn();
    const result = await readJobify(page(JSONLD + POSTING, url), url, { fetchImpl });
    expect(fetchImpl).not.toHaveBeenCalled();
    expect(result.jobs).toMatchObject([{ location: "חיפה, Israel", description: "From the data" }]);
  });
});
