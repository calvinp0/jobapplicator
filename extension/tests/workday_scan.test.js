import { describe, expect, it } from "vitest";
import { isPlaceFilter, locationFacet, scanAll, scanSource, titleExcluded } from "../src/workday_scan.js";

const SOURCE = {
  id: "s1",
  company_name: "Acme",
  site_url: "https://acme.wd1.myworkdayjobs.com/External",
  api_url: "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/External",
};
const FACETS = [
  { facetParameter: "jobFamilyGroup", values: [{ descriptor: "Israel Sales", id: "x" }] },
  {
    facetParameter: "locationMainGroup",
    values: [
      { facetParameter: "locations", values: [{ descriptor: "Israel, Haifa", id: "il1" }, { descriptor: "India", id: "in" }] },
    ],
  },
  { facetParameter: "Location_Country", values: [{ descriptor: "Israel", id: "il" }] },
];
const job = (n) => ({
  title: `Engineer ${n}`,
  externalPath: `/job/Israel-Haifa/Engineer_JR${n}`,
  locationsText: "Israel, Haifa",
  postedOn: "Posted Today",
  bulletFields: [`JR${n}`],
});

function site({ jobsFor = () => [], status = 200, calls = [] } = {}) {
  const fetchImpl = async (url, init) => {
    calls.push({ url, body: init.body ? JSON.parse(init.body) : null });
    if (status !== 200) return { status, ok: false, json: async () => ({}) };
    if (init.method === "GET") {
      return { status: 200, ok: true, json: async () => ({ jobPostingInfo: { jobDescription: `<p>About ${url.split("_").pop()}</p>` } }) };
    }
    const body = JSON.parse(init.body);
    const jobs = jobsFor(body);
    return { status: 200, ok: true, json: async () => ({ total: jobs.length, jobPostings: jobs, facets: FACETS }) };
  };
  return { fetchImpl, calls };
}
const noWait = async () => {};

describe("the Workday scan", () => {
  it("recognises a place filter under the names sites give it", () => {
    for (const name of ["locations", "Location_Country", "Country", "CF_-_Country_from_Job_Posting_Location_Extended"]) {
      expect(isPlaceFilter(name)).toBe(true);
    }
    expect(isPlaceFilter("jobFamilyGroup")).toBe(false);
    expect(locationFacet(FACETS, ["israel"])).toEqual({ name: "locations", ids: ["il1"], labels: ["Israel, Haifa"] });
    expect(locationFacet(FACETS, ["norway"])).toBe(null);
  });

  it("narrows by place, searches each keyword, and reads only new descriptions", async () => {
    const { fetchImpl, calls } = site({
      jobsFor: (body) => (body.searchText === "python" ? [job(1), job(2)] : body.searchText === "hpc" ? [job(2), job(3)] : []),
    });
    const result = await scanSource(SOURCE, { locations: ["Israel"], keywords: ["python", "hpc"], known_ids: ["JR2"] }, { fetchImpl, sleep: noWait });

    expect(result.stopped).toBe(0);
    expect(result.listed).toBe(3);
    expect(result.labels).toEqual(["Israel, Haifa"]);
    expect(result.jobs.map((j) => j.bulletFields[0])).toEqual(["JR1", "JR3"]);
    expect(result.jobs[0].description).toContain("JR1");
    const lists = calls.filter((c) => c.body);
    expect(lists[0].body.appliedFacets).toEqual({});
    expect(lists[1].body).toMatchObject({ appliedFacets: { locations: ["il1"] }, searchText: "python", limit: 20 });
    expect(calls.filter((c) => !c.body).map((c) => c.url)).toEqual([
      `${SOURCE.api_url}/job/Israel-Haifa/Engineer_JR1`,
      `${SOURCE.api_url}/job/Israel-Haifa/Engineer_JR3`,
    ]);
  });

  it("gives every search a page before any gets a second, titles first, and says when pages are left", async () => {
    const calls = [];
    const fetchImpl = async (url, init) => {
      const body = init.body ? JSON.parse(init.body) : null;
      if (!body) return { status: 200, ok: true, json: async () => ({}) };
      calls.push(body);
      const big = body.searchText === "python";
      const jobPostings = big ? Array.from({ length: 20 }, (_, i) => job(1000 + body.offset + i)) : [job(1)];
      // The site says how many there are on the first page only.
      return { status: 200, ok: true, json: async () => ({ total: big && !body.offset ? 5000 : big ? 0 : 1, jobPostings, facets: FACETS }) };
    };
    const plan = { locations: ["Israel"], keywords: ["python", "hpc", "test engineer"], max_details: 0 };
    const result = await scanSource(SOURCE, plan, { fetchImpl, sleep: noWait });

    expect(calls.slice(1, 5).map((c) => [c.searchText, c.offset])).toEqual([["test engineer", 0], ["python", 0], ["hpc", 0], ["python", 20]]);
    expect(calls).toHaveLength(30);
    expect(result.unfinished).toBe(true);

    const small = await scanSource(SOURCE, { ...plan, keywords: ["hpc", "test engineer"] }, { fetchImpl, sleep: noWait });
    expect(small.unfinished).toBe(false);

    const summary = await scanAll({ ...plan, sources: [SOURCE] }, { fetchImpl, sleep: noWait, report: async () => ({}) });
    expect(summary.unfinished).toEqual(["Acme"]);
  });

  it("screens titles like the backend: short words whole, longer ones as a word start", () => {
    expect(titleExcluded("Senior IC System Level Test Engineer", ["ic"])).toBe(true);
    expect(titleExcluded("Iconic Platform Engineer", ["ic"])).toBe(false);
    expect(titleExcluded("Senior Recruiter", ["recruit"])).toBe(true);
    expect(titleExcluded("Physical Design Backend Engineer", ["physical design"])).toBe(true);
    expect(titleExcluded("Senior SRE Engineer", ["ic", "hardware"])).toBe(false);
    expect(titleExcluded("Q&R Lab Engineer", ["q&r"])).toBe(true);
  });

  it("for a company scan: no keyword search, every role listed, descriptions only for kept titles", async () => {
    const chip = { ...job(4), title: "Physical Design Engineer", bulletFields: ["JR4"], externalPath: "/job/Israel-Haifa/PD_JR4" };
    const { fetchImpl, calls } = site({ jobsFor: () => [job(1), job(2), chip] });
    const result = await scanSource(
      SOURCE,
      { locations: ["Israel"], keywords: [], known_ids: ["JR2"], title_exclude: ["physical design"], max_details: 150, report_all: true },
      { fetchImpl, sleep: noWait },
    );

    expect(result.jobs.map((j) => j.bulletFields[0])).toEqual(["JR1"]);
    expect(result.all.map((j) => j.bulletFields[0])).toEqual(["JR1", "JR2", "JR4"]);
    expect(result.all[0]).not.toHaveProperty("description");
    expect(calls.filter((c) => c.body).every((c) => c.body.searchText === "")).toBe(true);
    expect(calls.filter((c) => !c.body)).toHaveLength(1);
  });

  it("keeps the detail limit within bounds", async () => {
    const many = Array.from({ length: 5 }, (_, i) => job(i + 1));
    const { fetchImpl } = site({ jobsFor: () => many });
    const none = await scanSource(SOURCE, { locations: ["Israel"], keywords: [], max_details: -3 }, { fetchImpl, sleep: noWait });
    expect(none.jobs).toHaveLength(0);
    expect(none.all).toBeUndefined();
    const two = await scanSource(SOURCE, { locations: ["Israel"], keywords: [], max_details: 2 }, { fetchImpl, sleep: noWait });
    expect(two.jobs).toHaveLength(2);
  });

  it("asks nothing more when the employer lists no job in a wanted place", async () => {
    const { fetchImpl, calls } = site({ jobsFor: () => [job(1)] });
    const result = await scanSource(SOURCE, { locations: ["norway"], keywords: ["python"] }, { fetchImpl, sleep: noWait });
    expect(result.jobs).toEqual([]);
    expect(calls).toHaveLength(1);
  });

  it("stops at the first sign the site is turning it away, and asks no other host", async () => {
    const { fetchImpl, calls } = site({ status: 429 });
    const result = await scanSource(SOURCE, { locations: ["israel"], keywords: ["a", "b"] }, { fetchImpl, sleep: noWait });
    expect(result).toMatchObject({ jobs: [], stopped: 429 });
    expect(calls).toHaveLength(1);

    const elsewhere = site();
    const none = await scanSource({ ...SOURCE, api_url: "https://evil.example/wday/cxs/a/b" }, { keywords: [] }, { fetchImpl: elsewhere.fetchImpl, sleep: noWait });
    expect(none.jobs).toEqual([]);
    expect(elsewhere.calls).toHaveLength(0);
  });

  it("reports every source and adds up what the app filed", async () => {
    const reported = [];
    const scan = async (source) =>
      source.id === "bad"
        ? { jobs: [], labels: [], stopped: 429, listed: 0 }
        : { jobs: [{ ...job(1), description: "x" }], labels: ["Israel"], stopped: 0, listed: 4 };
    const summary = await scanAll(
      { sources: [SOURCE, { id: "bad", company_name: "Blocked" }], known_ids: [] },
      { scan, sleep: noWait, report: async (r) => (reported.push(r), { result: { created: r.jobs.length } }) }
    );
    expect(summary).toMatchObject({ sources: 2, created: 1, listed: 4, stopped: ["Blocked"], errors: [] });
    expect(reported.map((r) => [r.source_id, r.stopped])).toEqual([["s1", null], ["bad", 429]]);
  });
});
