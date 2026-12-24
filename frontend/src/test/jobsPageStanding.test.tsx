import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { JobsPage } from "../pages/JobsPage";
import { onPhone } from "./phoneScreen";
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

  it("folds the tools away on a phone, so the list comes first", async () => {
    const back = onPhone();
    try {
      setup();
      await screen.findByRole("table");
      const tools = screen.getByText("Check postings and score").closest("details")!;
      expect(tools).not.toHaveAttribute("open");
      expect(tools).toContainElement(screen.getByText("Check which postings are still open"));
    } finally {
      back();
    }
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
    expect(screen.getByText(/still open and 1 gone\./)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Show applied and closed \(2\)/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Alpha Role/ })).toBeInTheDocument();
  });

  it("says how to check Workday jobs when the extension is not there", async () => {
    const workday = makeJob({
      id: "w",
      title: "Whisky Role",
      external_url: "https://acme.wd5.myworkdayjobs.com/Site/job/City/Engineer_JR7001",
    });
    setup([JOBS[0], workday]);
    await screen.findByRole("table");
    await userEvent.click(screen.getByRole("button", { name: "Check which postings are still open" }));
    // No extension answers in the test, so the page says how to add it.
    expect(
      await screen.findByText(
        /1 Workday job has no answer from the last 3 days\. Workday answers only your browser: install or reload the extension/,
        undefined,
        { timeout: 3000 },
      ),
    ).toBeInTheDocument();
  });
  it("asks the extension to check Workday, then shows what it found", async () => {
    const wd = "https://acme.wd5.myworkdayjobs.com/Site/job/City/Engineer_JR7001";
    const before = makeJob({ id: "w", title: "Whisky Role", external_url: wd, posting_checked_at: null });
    const after = { ...before, posting_state: "closed" as const, posting_checked_at: new Date().toISOString() };
    const asked: string[] = [];
    const extension = (event: MessageEvent) => {
      const data = event.data as { source?: string; type: string; id: string };
      if (data?.source !== "jobapply-app") return;
      asked.push(data.type);
      const reply = data.type === "PING" ? { ready: true } : { asked: 1, gone: 1, stopped: 0, total: 1 };
      if (data.type === "CHECK_WORKDAY_POSTINGS") jobs = [alpha, after];
      window.dispatchEvent(
        new MessageEvent("message", {
          data: { source: "jobapply-extension", id: data.id, ok: true, data: reply },
          source: window,
        }),
      );
    };
    window.addEventListener("message", extension);
    const alpha = { ...JOBS[0], posting_state: "open" as const };
    let jobs = [alpha, before];
    const calls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        calls.push(`${init?.method ?? "GET"} ${url.replace(/^https?:\/\/[^/]+/, "")}`);
        const body = url.includes("/application-form/fills") ? [] : jobs;
        return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
      }),
    );
    try {
      render(
        <MemoryRouter initialEntries={["/jobs"]}>
          <Routes>
            <Route path="/jobs" element={<JobsPage />} />
          </Routes>
        </MemoryRouter>,
      );
      await screen.findByRole("table");
      await userEvent.click(screen.getByRole("button", { name: "Check which postings are still open" }));
      await waitFor(() => expect(screen.queryByRole("link", { name: /Whisky Role/ })).toBeNull());
      expect(asked).toEqual(["PING", "CHECK_WORKDAY_POSTINGS"]);
      expect(calls.filter((c) => c === "GET /jobs")).toHaveLength(2);
      expect(await screen.findByText("1 posting is still open and 1 gone.")).toBeInTheDocument();
    } finally {
      window.removeEventListener("message", extension);
    }
  });
});
