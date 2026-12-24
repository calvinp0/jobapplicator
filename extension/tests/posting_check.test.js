import { describe, expect, it, vi } from "vitest";

import { askSite, checkPostings } from "../src/posting_check.js";

const API = "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Site/job/City/";
const postings = (n) => Array.from({ length: n }, (_, i) => ({ job_id: `job-${i}`, url: `${API}Engineer_JR${i}` }));
const response = (status, body) => ({ status, json: async () => body });

describe("askSite", () => {
  it("reads whether the posting is there and takes applications", async () => {
    const fetchImpl = vi.fn(async () => response(200, { jobPostingInfo: { title: "Engineer", canApply: false } }));
    expect(await askSite(`${API}x`, fetchImpl)).toEqual({ status: 200, has_posting: true, can_apply: false });
    expect(fetchImpl.mock.calls[0][1].credentials).toBe("include");
  });

  it("reports a missing posting, and an answer that is not JSON", async () => {
    expect(await askSite(`${API}x`, async () => response(404, { errorCode: "x" }))).toEqual({
      status: 404,
      has_posting: false,
      can_apply: null,
    });
    const page = { status: 429, json: async () => { throw new Error("not json"); } };
    expect((await askSite(`${API}x`, async () => page)).status).toBe(429);
  });
});

describe("checkPostings", () => {
  it("asks one at a time with a pause and reports each answer", async () => {
    const answers = [
      { status: 200, has_posting: true, can_apply: true },
      { status: 404, has_posting: false, can_apply: null },
      { status: 200, has_posting: true, can_apply: false },
    ];
    const ask = vi.fn(async () => answers.shift());
    const report = vi.fn(async () => {});
    const sleep = vi.fn(async () => {});
    expect(await checkPostings(postings(3), { report, ask, sleep })).toEqual({ asked: 3, gone: 2, stopped: 0 });
    expect(report.mock.calls.map((c) => [c[0], c[1].status])).toEqual([["job-0", 200], ["job-1", 404], ["job-2", 200]]);
    expect(sleep).toHaveBeenCalledTimes(2);
  });

  it("stops at the site's security check and reports nothing for it", async () => {
    const ask = vi
      .fn()
      .mockResolvedValueOnce({ status: 200, has_posting: true, can_apply: true })
      .mockResolvedValueOnce({ status: 429, has_posting: false, can_apply: null });
    const report = vi.fn(async () => {});
    const result = await checkPostings(postings(5), { report, ask, sleep: async () => {} });
    expect(result).toEqual({ asked: 1, gone: 0, stopped: 429 });
    expect(ask).toHaveBeenCalledTimes(2);
    expect(report).toHaveBeenCalledTimes(1);
  });

  it("leaves a site that refuses, and still asks the other companies", async () => {
    const other = { job_id: "other", url: API.replaceAll("acme", "globex") + "Engineer_JR9" };
    const ask = vi.fn(async (url) =>
      url.includes("globex")
        ? { status: 200, has_posting: true, can_apply: true }
        : { status: 429, has_posting: false, can_apply: null },
    );
    const report = vi.fn(async () => {});
    const result = await checkPostings([...postings(3), other], { report, ask, sleep: async () => {} });
    expect(result).toEqual({ asked: 1, gone: 0, stopped: 429 });
    expect(ask).toHaveBeenCalledTimes(2);
    expect(report.mock.calls.map((c) => c[0])).toEqual(["other"]);
  });

  it("asks only Workday, and carries on past a dropped connection", async () => {
    const ask = vi
      .fn()
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce({ status: 404, has_posting: false, can_apply: null });
    const report = vi.fn(async () => {});
    const list = [{ job_id: "evil", url: "https://example.com/wday/cxs/x" }, { job_id: "http", url: API.replace("https", "http") }, ...postings(2)];
    expect(await checkPostings(list, { report, ask, sleep: async () => {} })).toEqual({ asked: 1, gone: 1, stopped: 0 });
    expect(ask.mock.calls.map((c) => c[0])).toEqual(postings(2).map((p) => p.url));
    expect(report.mock.calls[0][0]).toBe("job-1");
  });
});
