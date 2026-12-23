import { describe, expect, it } from "vitest";
import { scanEightfold } from "../src/eightfold_scan.js";
import { scanAll } from "../src/workday_scan.js";

const SOURCE = { id: "m", company_name: "Microsoft", kind: "eightfold", domain: "microsoft.com", api_url: "https://apply.careers.microsoft.com/api/pcsx" };
const job = (n, place = "Israel, Haifa") => ({ id: n, displayJobId: `2000${n}`, name: `Engineer ${n}`, locations: [place], postedTs: 1 });
const sleep = async () => {};

function site(answer, status = 200) {
  const calls = [];
  const fetchImpl = async (address) => {
    const url = new URL(address);
    calls.push(url);
    const q = Object.fromEntries(url.searchParams);
    const data = url.pathname.endsWith("position_details") ? { jobDescription: `<p>${q.position_id}</p>` } : answer(q);
    return { status, ok: status === 200, json: async () => ({ data }) };
  };
  return { fetchImpl, calls };
}

describe("the Microsoft scan", () => {
  it("searches the place that lists most jobs, and reads only new descriptions", async () => {
    const { fetchImpl, calls } = site((q) => {
      if (q.location === "worldwide") return { positions: [job(9, "Redmond"), job(8, "Paris")], count: 5000 };
      if (q.location === "haifa") return { positions: [job(1)], count: 1 };
      return { positions: [job(1), job(2)], count: 2 };
    });
    const result = await scanEightfold(SOURCE, { locations: ["worldwide", "haifa", "israel"], keywords: ["python"], known_ids: ["20001"] }, { fetchImpl, sleep });
    expect(result).toMatchObject({ stopped: 0, listed: 2 });
    expect(result.jobs).toHaveLength(1);
    expect(result.jobs[0]).toMatchObject({ displayJobId: "20002", description: "<p>2</p>" });
    const keyword = calls.find((u) => u.searchParams.get("query") === "python");
    expect(keyword.searchParams.get("location")).toBe("israel");
    expect(keyword.searchParams.get("domain")).toBe("microsoft.com");
  });

  it("reads page after page", async () => {
    const all = Array.from({ length: 13 }, (_, i) => job(i + 1));
    const { fetchImpl } = site((q) => ({ positions: all.slice(+q.start, +q.start + 10), count: 13 }));
    const result = await scanEightfold(SOURCE, { keywords: [], report_all: true, max_details: 0 }, { fetchImpl, sleep });
    expect(result.all).toHaveLength(13);
  });

  it("stops when turned away, and says when the answer cannot be read", async () => {
    const away = site(() => ({}), 429);
    expect(await scanEightfold(SOURCE, { locations: ["israel"] }, { fetchImpl: away.fetchImpl, sleep })).toMatchObject({ jobs: [], stopped: 429 });
    expect(away.calls).toHaveLength(1);
    const odd = site(() => ({ nothing: true }));
    await expect(scanEightfold(SOURCE, {}, { fetchImpl: odd.fetchImpl, sleep })).rejects.toThrow("could not be read");
  });

  it("asks no host the extension has no business with", async () => {
    const { fetchImpl, calls } = site(() => ({}));
    await scanEightfold({ ...SOURCE, api_url: "https://evil.example/api/pcsx" }, {}, { fetchImpl, sleep });
    expect(calls).toHaveLength(0);
  });

  it("is chosen by the source's kind, and reports like the others", async () => {
    const { fetchImpl } = site(() => ({ positions: [job(1)], count: 1 }));
    const reports = [];
    const plan = { sources: [SOURCE], keywords: ["python"], known_ids: [] };
    const summary = await scanAll(plan, { fetchImpl, sleep, report: async (r) => (reports.push(r), { result: { created: 1 } }) });
    expect(summary).toMatchObject({ sources: 1, created: 1, stopped: [], errors: [] });
    expect(reports[0]).toMatchObject({ source_id: "m", stopped: null });
    expect(plan.known_ids).toEqual(["20001"]);
  });
});
