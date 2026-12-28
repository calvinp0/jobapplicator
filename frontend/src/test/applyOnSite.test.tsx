import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { onPhone } from "./phoneScreen";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApplyOnSite } from "../components/jobs/ApplyOnSite";
import { canFillOnSite, fillStateLabel, jobIsDone, jobStandingLabel } from "../lib/applicationFill";
import type { ApplicationFill, Job } from "../api";

const URL_ = "https://acme.wd5.myworkdayjobs.com/Site/job/City/Engineer_JR7001";

const fill = (over: Partial<ApplicationFill> = {}): ApplicationFill => ({
  external_job_id: "JR7001",
  job_id: "job-1",
  url: URL_,
  state: "requested",
  step: null,
  detail: null,
  requested_at: null,
  updated_at: null,
  ...over,
});

const job = (over: Partial<Job> = {}): Job => ({
  id: "job-1",
  source_platform: "workday",
  external_url: URL_,
  external_job_id: "JR7001",
  company: "Acme",
  title: "Engineer",
  location: null,
  description_text: "",
  application_method: null,
  created_from_capture_id: null,
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T00:00:00Z",
  ...over,
});

function respond(routes: Record<string, unknown>) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push(`${init?.method ?? "GET"} ${url.replace(/^https?:\/\/[^/]+/, "")}`);
      const key = Object.keys(routes).find((k) => url.includes(k));
      const body = key ? routes[key] : null;
      const failed = body && typeof body === "object" && "__status" in (body as object);
      return new Response(JSON.stringify(failed ? (body as { body: unknown }).body : body), {
        status: failed ? (body as { __status: number }).__status : 200,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return calls;
}

describe("which jobs can be filled", () => {
  it("knows the sites the extension fills", () => {
    expect(canFillOnSite(URL_)).toBe(true);
    expect(canFillOnSite("https://job-boards.greenhouse.io/acme/jobs/1")).toBe(true);
    expect(canFillOnSite("https://jobs.lever.co/acme/abc")).toBe(true);
    expect(canFillOnSite("https://www.linkedin.com/jobs/view/1")).toBe(false);
    expect(canFillOnSite(null)).toBe(false);
    expect(canFillOnSite("not a url")).toBe(false);
  });

  it("never calls a filled form submitted", () => {
    expect(fillStateLabel(fill({ state: "ready", step: "Review" }))).toMatch(/submit it yourself/);
    expect(fillStateLabel(fill({ state: "needs_you", step: "My Experience" }))).toBe(
      "Stopped: needs you (My Experience)",
    );
  });
});

describe("jobs with nothing left to do", () => {
  it("are the ones applied to and the ones whose posting is gone", () => {
    expect(jobIsDone(job())).toBe(false);
    expect(jobIsDone(job({ posting_state: "unknown" }))).toBe(false);
    expect(jobIsDone(job({ posting_state: "closed" }))).toBe(true);
    expect(jobIsDone(job({ applied_at: "2026-12-15T09:00:00Z" }))).toBe(true);
    expect(jobStandingLabel(job({ posting_state: "closed" }))).toBe("Posting closed");
    expect(jobStandingLabel(job({ applied_at: "2026-12-15T09:00:00Z", posting_state: "closed" }))).toMatch(/^Applied /);
    expect(jobStandingLabel(job())).toBeNull();
  });
});

describe("ApplyOnSite", () => {
  let opened: { location: { href: string }; close: () => void };

  beforeEach(() => {
    opened = { location: { href: "about:blank" }, close: vi.fn() };
    vi.stubGlobal("open", vi.fn(() => opened));
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("offers only the applied mark for a job on a site it cannot fill", () => {
    respond({ "/application-form/fills": [] });
    render(<ApplyOnSite job={job({ external_url: "https://www.linkedin.com/jobs/view/1" })} onJobChange={vi.fn()} />, { wrapper: MemoryRouter });
    expect(screen.queryByRole("button", { name: /fill the application/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Mark as applied" })).toBeInTheDocument();
  });

  it("asks the site, records the request, opens the posting and shows the state", async () => {
    const calls = respond({
      "/application-form/fills": [],
      "/check-posting": job({ posting_state: "open" }),
      "/application-form/launch": fill(),
    });
    const changed = vi.fn();
    render(<ApplyOnSite job={job()} onJobChange={changed} />, { wrapper: MemoryRouter });
    await userEvent.click(screen.getByRole("button", { name: "Apply: fill the application" }));
    await waitFor(() => expect(opened.location.href).toBe(URL_));
    expect(calls.indexOf("POST /jobs/job-1/check-posting")).toBeGreaterThan(-1);
    expect(calls.indexOf("POST /jobs/job-1/check-posting")).toBeLessThan(calls.indexOf("POST /application-form/launch"));
    expect(changed).toHaveBeenCalledWith(expect.objectContaining({ posting_state: "open" }));
    expect(screen.getByRole("status")).toHaveTextContent("Waiting for the application page to open");
    expect(screen.getByRole("button", { name: "Fill the application again" })).toBeInTheDocument();
  });

  it("offers the apply screen first on a phone, where no extension can fill the form", () => {
    const back = onPhone();
    try {
      respond({ "/application-form/fills": [] });
      render(<ApplyOnSite job={job()} onJobChange={vi.fn()} />, { wrapper: MemoryRouter });
      expect(screen.getByRole("link", { name: "Apply" })).toHaveAttribute("href", "/jobs/job-1/apply");
      expect(screen.queryByRole("button", { name: /fill the application/ })).toBeNull();
    } finally {
      back();
    }
  });

  it("does not open a posting the site says is gone", async () => {
    const calls = respond({
      "/application-form/fills": [],
      "/check-posting": job({ posting_state: "closed", posting_note: "The site no longer has this posting." }),
    });
    const changed = vi.fn();
    render(<ApplyOnSite job={job()} onJobChange={changed} />, { wrapper: MemoryRouter });
    await userEvent.click(screen.getByRole("button", { name: "Apply: fill the application" }));
    await waitFor(() => expect(opened.close).toHaveBeenCalled());
    expect(calls).not.toContain("POST /application-form/launch");
    expect(changed).toHaveBeenCalledWith(expect.objectContaining({ posting_state: "closed" }));
  });

  it("still starts the fill when the site cannot be asked", async () => {
    respond({
      "/application-form/fills": [],
      "/check-posting": { __status: 500, body: { detail: "down" } },
      "/application-form/launch": fill(),
    });
    render(<ApplyOnSite job={job()} onJobChange={vi.fn()} />, { wrapper: MemoryRouter });
    await userEvent.click(screen.getByRole("button", { name: "Apply: fill the application" }));
    await waitFor(() => expect(opened.location.href).toBe(URL_));
  });

  it("shows a closed posting with no way to fill it, and can check again", async () => {
    const calls = respond({ "/application-form/fills": [], "/check-posting": job({ posting_state: "open" }) });
    const changed = vi.fn();
    render(<ApplyOnSite job={job({ posting_state: "closed" })} onJobChange={changed} />, { wrapper: MemoryRouter });
    expect(screen.getByText("Posting closed")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /fill the application/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Check again" }));
    await waitFor(() => expect(changed).toHaveBeenCalledWith(expect.objectContaining({ posting_state: "open" })));
    expect(calls).toContain("POST /jobs/job-1/check-posting");
  });

  it("lets the applicant reopen a LinkedIn posting, which cannot be checked", async () => {
    const calls = respond({ "/application-form/fills": [], "/posting-answer": job({ posting_state: "open" }) });
    const changed = vi.fn();
    const gone = job({ posting_state: "closed", external_url: "https://www.linkedin.com/jobs/view/1" });
    render(<ApplyOnSite job={gone} onJobChange={changed} />, { wrapper: MemoryRouter });
    expect(screen.queryByRole("button", { name: "Check again" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "It is still open" }));
    await waitFor(() => expect(changed).toHaveBeenCalledWith(expect.objectContaining({ posting_state: "open" })));
    expect(calls).toContain("POST /jobs/job-1/posting-answer");
  });

  it("lets the applicant say the posting is gone", async () => {
    const calls = respond({
      "/application-form/fills": [],
      "/posting-answer": job({ posting_state: "closed" }),
    });
    const changed = vi.fn();
    render(<ApplyOnSite job={job()} onJobChange={changed} />, { wrapper: MemoryRouter });
    await userEvent.click(screen.getByRole("button", { name: "The posting is gone" }));
    await waitFor(() => expect(changed).toHaveBeenCalledWith(expect.objectContaining({ posting_state: "closed" })));
    expect(calls).toContain("POST /jobs/job-1/posting-answer");
  });

  it("marks a job as applied, and an applied job can only be unmarked", async () => {
    const calls = respond({
      "/application-form/fills": [],
      "/unmark-applied": job(),
      "/mark-applied": job({ applied_at: "2026-12-15T09:00:00Z" }),
    });
    const changed = vi.fn();
    const { rerender } = render(<ApplyOnSite job={job()} onJobChange={changed} />, { wrapper: MemoryRouter });
    await userEvent.click(screen.getByRole("button", { name: "Mark as applied" }));
    await waitFor(() => expect(changed).toHaveBeenCalledWith(expect.objectContaining({ applied_at: "2026-12-15T09:00:00Z" })));
    expect(calls).toContain("POST /jobs/job-1/mark-applied");

    rerender(<ApplyOnSite job={job({ applied_at: "2026-12-15T09:00:00Z" })} onJobChange={changed} />);
    expect(screen.getByText(/^Applied /)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /fill the application/ })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Not applied after all" }));
    await waitFor(() => expect(calls).toContain("POST /jobs/job-1/unmark-applied"));
  });

  it("shows where an earlier fill stopped", async () => {
    respond({
      "/application-form/fills": [fill({ state: "needs_you", step: "My Experience", detail: "2 item(s) need you." })],
    });
    render(<ApplyOnSite job={job()} onJobChange={vi.fn()} />, { wrapper: MemoryRouter });
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent(
        "Stopped: needs you (My Experience): 2 item(s) need you.",
      ),
    );
  });

  it("closes the tab and says why when the fill cannot start", async () => {
    respond({
      "/application-form/fills": [],
      "/check-posting": job({ posting_state: "open" }),
      "/application-form/launch": { __status: 409, body: { detail: "This job is marked as applied to." } },
    });
    render(<ApplyOnSite job={job()} onJobChange={vi.fn()} />, { wrapper: MemoryRouter });
    await userEvent.click(screen.getByRole("button", { name: "Apply: fill the application" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("This job is marked as applied to."));
    expect(opened.close).toHaveBeenCalled();
  });
});
