import { describe, it, expect } from "vitest";
import {
  detectJobPlatform,
  extractBoardJobId,
  isCapturableUrl,
} from "../src/ats_urls.js";

const UUID = "11111111-aaaa-4000-8000-000000000001";

describe("detectJobPlatform", () => {
  it("recognises each supported hosted board", () => {
    expect(detectJobPlatform("https://boards.greenhouse.io/example-co/jobs/4012345")).toBe("greenhouse");
    expect(detectJobPlatform("https://job-boards.greenhouse.io/example-co/jobs/4012345")).toBe("greenhouse");
    expect(detectJobPlatform(`https://jobs.lever.co/example-co/${UUID}`)).toBe("lever");
    expect(detectJobPlatform(`https://jobs.ashbyhq.com/example-co/${UUID}`)).toBe("ashby");
  });

  it("compares the host case-insensitively", () => {
    expect(detectJobPlatform(`HTTPS://JOBS.LEVER.CO/example-co/${UUID}`)).toBe("lever");
  });

  it("treats any other http(s) page as a company site", () => {
    expect(detectJobPlatform("https://careers.example.com/jobs/1")).toBe("company_site");
    expect(detectJobPlatform("http://example.com/")).toBe("company_site");
    expect(detectJobPlatform("https://boards.greenhouse.io.example.com/x")).toBe("company_site");
  });

  it("returns null for non-http(s) or unparseable input", () => {
    expect(detectJobPlatform("chrome://extensions")).toBeNull();
    expect(detectJobPlatform("about:addons")).toBeNull();
    expect(detectJobPlatform("")).toBeNull();
    expect(detectJobPlatform(null)).toBeNull();
    expect(detectJobPlatform("not a url")).toBeNull();
  });
});

describe("extractBoardJobId - Greenhouse", () => {
  it("builds <token>:<id> from the classic and job-boards URLs", () => {
    expect(extractBoardJobId("https://boards.greenhouse.io/example-co/jobs/4012345")).toBe("example-co:4012345");
    expect(extractBoardJobId("https://job-boards.greenhouse.io/example-co/jobs/4012345")).toBe("example-co:4012345");
  });

  it("ignores query, hash and trailing slash", () => {
    expect(extractBoardJobId("https://boards.greenhouse.io/example-co/jobs/4012345/?gh_src=abc#apply")).toBe("example-co:4012345");
  });

  it("reads the embed form", () => {
    expect(extractBoardJobId("https://boards.greenhouse.io/embed/job_app?for=example-co&token=4012345")).toBe("example-co:4012345");
  });

  it("returns null for board index pages", () => {
    expect(extractBoardJobId("https://boards.greenhouse.io/example-co")).toBeNull();
    expect(extractBoardJobId("https://boards.greenhouse.io/example-co/")).toBeNull();
    expect(extractBoardJobId("https://boards.greenhouse.io/embed/job_board?for=example-co")).toBeNull();
  });
});

describe("extractBoardJobId - Lever", () => {
  it("builds <token>:<uuid> with and without /apply", () => {
    expect(extractBoardJobId(`https://jobs.lever.co/example-co/${UUID}`)).toBe(`example-co:${UUID}`);
    expect(extractBoardJobId(`https://jobs.lever.co/example-co/${UUID}/apply`)).toBe(`example-co:${UUID}`);
    expect(extractBoardJobId(`https://jobs.lever.co/example-co/${UUID}/?lever-source=x`)).toBe(`example-co:${UUID}`);
  });

  it("returns null for the board index", () => {
    expect(extractBoardJobId("https://jobs.lever.co/example-co")).toBeNull();
    expect(extractBoardJobId("https://jobs.lever.co/example-co/")).toBeNull();
  });
});

describe("extractBoardJobId - Ashby", () => {
  it("uses the whole path, matching the backend id form", () => {
    expect(extractBoardJobId(`https://jobs.ashbyhq.com/example-co/${UUID}`)).toBe(`example-co:example-co/${UUID}`);
    expect(extractBoardJobId(`https://jobs.ashbyhq.com/example-co/${UUID}/application`)).toBe(`example-co:example-co/${UUID}`);
  });

  it("matches the backend parity case", () => {
    expect(extractBoardJobId("https://jobs.ashbyhq.com/example-co/abc-123/")).toBe("example-co:example-co/abc-123");
  });

  it("returns null for the board index", () => {
    expect(extractBoardJobId("https://jobs.ashbyhq.com/example-co")).toBeNull();
  });
});

describe("extractBoardJobId - other", () => {
  it("decodes a percent-encoded token and keeps its case", () => {
    expect(extractBoardJobId("https://boards.greenhouse.io/Example%20Co/jobs/77")).toBe("Example Co:77");
  });

  it("returns null for non-board hosts and bad input", () => {
    expect(extractBoardJobId("https://careers.example.com/jobs/1")).toBeNull();
    expect(extractBoardJobId("https://boards.greenhouse.io/bad%E0%A4%A/jobs/1")).toBe("bad%E0%A4%A:1");
    expect(extractBoardJobId(undefined)).toBeNull();
  });
});

describe("isCapturableUrl", () => {
  it("accepts http and https only", () => {
    expect(isCapturableUrl("https://example.com/a")).toBe(true);
    expect(isCapturableUrl("http://example.com/a")).toBe(true);
    expect(isCapturableUrl("chrome://extensions")).toBe(false);
    expect(isCapturableUrl("about:addons")).toBe(false);
    expect(isCapturableUrl("file:///tmp/a.html")).toBe(false);
    expect(isCapturableUrl("moz-extension://abc/popup.html")).toBe(false);
    expect(isCapturableUrl("")).toBe(false);
    expect(isCapturableUrl(null)).toBe(false);
  });
});
