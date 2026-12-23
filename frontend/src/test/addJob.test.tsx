import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { JobsPage } from "../pages/JobsPage";

function setup(answer: { status: number; body: unknown }, path = "/jobs") {
  const sent: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const isSave = String(input).endsWith("/captures") && init?.method === "POST";
      if (isSave) sent.push(JSON.parse(String(init?.body)));
      return new Response(JSON.stringify(isSave ? answer.body : []), {
        status: isSave ? answer.status : 200,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/jobs" element={<JobsPage />} />
        <Route path="/jobs/:jobId" element={<p>The job</p>} />
      </Routes>
    </MemoryRouter>,
  );
  return sent;
}

async function fillIn() {
  await userEvent.type(await screen.findByLabelText("Link to the posting"), "https://example.com/jobs/1");
  await userEvent.type(screen.getByLabelText("Job title"), "Backend Engineer");
  await userEvent.type(screen.getByLabelText("Company"), " Northwind ");
  await userEvent.type(screen.getByLabelText("Description"), "Python and SQL");
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Adding a job by hand", () => {
  it("saves it and opens the job", async () => {
    const sent = setup({ status: 201, body: { id: "c1", job_id: "j1", auto_confirmed: true, job_reused: false } });
    await userEvent.click(await screen.findByRole("button", { name: "Add a job" }));
    await fillIn();
    expect(screen.getByText(/short for a whole posting/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add job" }));
    await screen.findByText("The job");
    expect(sent).toEqual([
      {
        external_url: "https://example.com/jobs/1",
        title: "Backend Engineer",
        company: "Northwind",
        location: null,
        description_text: "Python and SQL",
        source_platform: "",
        capture_method: "manual_entry",
      },
    ]);
  });

  it("opens from the dashboard's link, and keeps what was typed when saving fails", async () => {
    setup({ status: 409, body: { detail: "You dismissed this posting." } }, "/jobs?add=1");
    await fillIn();
    await userEvent.click(screen.getByRole("button", { name: "Add job" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("You dismissed this posting.");
    expect(screen.getByLabelText("Description")).toHaveValue("Python and SQL");
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByLabelText("Description")).toBeNull());
  });
});
