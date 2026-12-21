import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

const api = vi.hoisted(() => ({
  listRevisionFeedbacks: vi.fn(),
  listResumeVersions: vi.fn(),
  getRun: vi.fn(),
  submitRevisionFeedback: vi.fn(),
}));
vi.mock("../api", () => ({ ...api, ApiError: class ApiError extends Error {} }));

import { RefineChat } from "../components/review/RefineChat";

const feedback = (id: string, run: string | null, text: string, at: string) => ({
  id,
  job_id: "job-1",
  source_resume_version_id: "v1",
  followup_claude_run_id: run,
  feedback_markdown: text,
  status: "created",
  created_at: at,
});
const version = (id: string, n: number, run: string | null) => ({
  id,
  job_id: "job-1",
  claude_run_id: run,
  version_number: n,
});

beforeEach(() => {
  vi.clearAllMocks();
  api.listRevisionFeedbacks.mockImplementation(async () => [
    feedback("f2", "run-3", "Now cut it to one page.", "2026-12-19T10:00:00Z"),
    feedback("f1", "run-2", "Shorten the summary.", "2026-12-18T10:00:00Z"),
    { ...feedback("other", "run-9", "Another job's request", "2026-12-18T11:00:00Z"), job_id: "job-2" },
  ]);
  api.listResumeVersions.mockResolvedValue([version("v1", 1, "run-1"), version("v2", 2, "run-2")]);
  api.getRun.mockResolvedValue({ id: "run-3", status: "failed", error_message: "Claude timed out" });
});

describe("RefineChat", () => {
  it("shows this job's requests oldest first, each with what came of it", async () => {
    render(
      <MemoryRouter>
        <RefineChat versionId="v1" jobId="job-1" approved={false} />
      </MemoryRouter>,
    );
    const thread = await screen.findByRole("list", { name: "Refine conversation" });
    const turns = await within(thread).findAllByRole("listitem");
    expect(turns).toHaveLength(2);
    expect(turns[0]).toHaveTextContent("Shorten the summary.");
    expect(turns[0]).toHaveTextContent("on draft v1");
    expect(within(turns[0]).getByRole("link", { name: "Open draft v2" })).toHaveAttribute(
      "href",
      "/resume-versions/v2",
    );
    expect(await within(turns[1]).findByText(/did not finish: Claude timed out/)).toBeInTheDocument();
    expect(api.listRevisionFeedbacks).toHaveBeenCalledWith("job-1");
    // Only the run without a draft was looked up.
    expect(api.getRun).toHaveBeenCalledTimes(1);
    expect(api.getRun).toHaveBeenCalledWith("run-3");
  });

  it("labels the automatic pass and never leaves an ended run writing", async () => {
    api.listRevisionFeedbacks.mockImplementation(async () => [
      { ...feedback("auto", "run-4", "Fix the summary length.", "2026-12-18T09:00:00Z"), origin: "quality_gate" },
      { ...feedback("old", "run-5", "Earlier ask", "2026-12-18T09:30:00Z"), status: "superseded" },
    ]);
    api.getRun.mockImplementation(async (id: string) => ({ id, status: "imported", error_message: null }));
    render(
      <MemoryRouter>
        <RefineChat versionId="v1" jobId="job-1" approved={false} />
      </MemoryRouter>,
    );
    const turns = await within(
      await screen.findByRole("list", { name: "Refine conversation" }),
    ).findAllByRole("listitem");
    expect(turns[0]).toHaveTextContent(/^Automatic check/);
    expect(await within(turns[0]).findByText(/finished without a new draft/)).toBeInTheDocument();
    expect(turns[1]).toHaveTextContent("A newer request replaced this one.");
    expect(screen.queryByText(/writing a revised draft/i)).toBeNull();
  });

  it("invites a first request when there is no thread yet", async () => {
    api.listRevisionFeedbacks.mockResolvedValue([]);
    render(
      <MemoryRouter>
        <RefineChat versionId="v1" jobId="job-1" approved={false} />
      </MemoryRouter>,
    );
    expect(await screen.findByText(/ask for a change in your own words/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });

  it("sends a new page limit only when one is chosen", async () => {
    const user = userEvent.setup();
    api.listRevisionFeedbacks.mockResolvedValue([]);
    api.submitRevisionFeedback.mockImplementation(async (_v: string, body: { feedback_markdown: string }) =>
      feedback("f9", null, body.feedback_markdown, "2026-12-21T10:00:00Z"),
    );
    render(
      <MemoryRouter>
        <RefineChat versionId="v1" jobId="job-1" approved={false} />
      </MemoryRouter>,
    );
    await screen.findByText(/ask for a change in your own words/i);
    const box = screen.getByRole("textbox");
    await user.type(box, "Keep the strongest HPC points.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() =>
      expect(api.submitRevisionFeedback).toHaveBeenCalledWith("v1", {
        feedback_markdown: "Keep the strongest HPC points.",
      }),
    );

    await user.selectOptions(screen.getByLabelText("Page limit"), "One page");
    await user.type(screen.getByRole("textbox"), "Cut to one page.");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() =>
      expect(api.submitRevisionFeedback).toHaveBeenLastCalledWith("v1", {
        feedback_markdown: "Cut to one page.",
        page_target: 1,
      }),
    );
    // The choice is for one request; the next one keeps the draft's limit again.
    expect(screen.getByLabelText("Page limit")).toHaveValue("");
  });
});
