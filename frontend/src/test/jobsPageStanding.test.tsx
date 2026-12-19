import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { JobsPage } from "../pages/JobsPage";
import { makeJob } from "./jobFitFixtures";

const JOBS = [
  makeJob({ id: "a", title: "Alpha Role" }),
  makeJob({ id: "b", title: "Bravo Role", applied_at: "2026-12-15T09:00:00Z" }),
  makeJob({ id: "c", title: "Charlie Role" }),
];

function setup(afterCheck = JOBS) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push(`${init?.method ?? "GET"} ${url.replace(/^https?:\/\/[^/]+/, "")}`);
      const body = url.includes("/check-postings") ? afterCheck : url.includes("/application-form/fills") ? [] : JOBS;
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }),
  );
  render(
    <MemoryRouter initialEntries={["/jobs"]}>
      <Routes>
        <Route path="/jobs" element={<JobsPage />} />
      </Routes>
    </MemoryRouter>,
  );
  return calls;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("JobsPage: applied and closed jobs", () => {
  it("keeps a job applied to out of the list until asked for", async () => {
    setup();
    await screen.findByRole("table");
    expect(screen.getByRole("link", { name: /Alpha Role/ })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Bravo Role/ })).toBeNull();

    await userEvent.click(screen.getByRole("checkbox", { name: /Show applied and closed \(1\)/ }));
    const row = screen.getByRole("link", { name: /Bravo Role/ }).closest("tr")!;
    expect(row).toHaveTextContent(/Applied /);
  });

  it("asks the sites and drops the postings that are gone", async () => {
    const calls = setup([
      JOBS[0],
      JOBS[1],
      makeJob({ id: "c", title: "Charlie Role", posting_state: "closed" }),
    ]);
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: "Check which postings are still open" }));
    await waitFor(() => expect(screen.queryByRole("link", { name: /Charlie Role/ })).toBeNull());
    expect(calls).toContain("POST /jobs/check-postings");
    expect(screen.getByText("1 posting is gone.")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Show applied and closed \(2\)/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Alpha Role/ })).toBeInTheDocument();
  });

  it("says that Workday jobs are checked from the extension", async () => {
    const workday = makeJob({
      id: "w",
      title: "Whisky Role",
      external_url: "https://acme.wd5.myworkdayjobs.com/Site/job/City/Engineer_JR7001",
    });
    setup([JOBS[0], workday]);
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: "Check which postings are still open" }));
    expect(
      await screen.findByText(/0 postings are gone\. The 1 Workday job is checked from the browser extension/),
    ).toBeInTheDocument();
  });
});
