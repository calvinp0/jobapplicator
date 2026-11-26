import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";

const {
  getJobMock,
  scoreJobFitMock,
  listMasterResumesMock,
  listEvidenceBanksMock,
  listEvidenceSourcesMock,
  createRunMock,
  getRunMock,
  listResumeVersionsMock,
  listRunsMock,
  listApplicationsMock,
  listRevisionFeedbacksMock,
  startRunMock,
  importRunMock,
  ApiErrorMock,
} = vi.hoisted(() => {
  class ApiErrorMock extends Error {
    status: number;
    body: unknown;
    constructor(message: string, status: number, body: unknown) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.body = body;
    }
  }
  return {
    getJobMock: vi.fn(),
    scoreJobFitMock: vi.fn(),
    listMasterResumesMock: vi.fn(),
    listEvidenceBanksMock: vi.fn(),
    listEvidenceSourcesMock: vi.fn(),
    createRunMock: vi.fn(),
    getRunMock: vi.fn(),
    listResumeVersionsMock: vi.fn(),
    listRunsMock: vi.fn(),
    listApplicationsMock: vi.fn(),
    listRevisionFeedbacksMock: vi.fn(),
    startRunMock: vi.fn(),
    importRunMock: vi.fn(),
    ApiErrorMock,
  };
});

vi.mock("../api", () => ({
  getJob: getJobMock,
  scoreJobFit: scoreJobFitMock,
  listMasterResumes: listMasterResumesMock,
  listEvidenceBanks: listEvidenceBanksMock,
  listEvidenceSources: listEvidenceSourcesMock,
  createRun: createRunMock,
  getRun: getRunMock,
  listResumeVersions: listResumeVersionsMock,
  listRuns: listRunsMock,
  listApplications: listApplicationsMock,
  listRevisionFeedbacks: listRevisionFeedbacksMock,
  startRun: startRunMock,
  importRun: importRunMock,
  getRunLog: vi.fn(() =>
    Promise.resolve({ run_id: "stub", lines: [], truncated: false }),
  ),
  getRunProgress: vi.fn(() =>
    Promise.resolve({ run_id: "stub", lines: [], truncated: false }),
  ),
  getRunRecruiterReview: vi.fn(() =>
    Promise.resolve({
      run_id: "stub",
      available: false,
      content: null,
      path: null,
    }),
  ),
  ApiError: ApiErrorMock,
}));

import { JobDetailPage } from "../pages/JobDetailPage";
import { WORK_POLL_INTERVAL_MS } from "../components/jobs";
import type { Job } from "../api";
import { makeJob, placeholderJob, scoredJob } from "./jobFitFixtures";

function renderJob() {
  return render(
    <MemoryRouter initialEntries={["/jobs/job-1"]}>
      <Routes>
        <Route path="/jobs/:jobId" element={<JobDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const resume = {
  id: "resume-1",
  name: "Example Resume",
  source_path: null,
  content_markdown: "# Example",
  created_at: "2026-05-22T10:00:00Z",
  updated_at: "2026-05-22T10:00:00Z",
};

const newRun = {
  id: "run-1",
  job_id: "job-1",
  master_resume_id: "resume-1",
  evidence_bank_id: null,
  run_dir: "runs/run-1",
  status: "created",
  prompt_hash: "p",
  input_hash: "i",
  output_hash: null,
  created_at: "2026-05-22T12:02:00Z",
  started_at: null,
  completed_at: null,
  error_message: null,
};

async function ready() {
  await screen.findByRole("heading", { level: 2, name: /senior engineer/i });
}

describe("JobDetailPage fit", () => {
  beforeEach(() => {
    getJobMock.mockResolvedValue(makeJob());
    listMasterResumesMock.mockResolvedValue([resume]);
    listEvidenceBanksMock.mockResolvedValue([]);
    listEvidenceSourcesMock.mockResolvedValue([]);
    listResumeVersionsMock.mockResolvedValue([]);
    listRunsMock.mockResolvedValue([]);
    listApplicationsMock.mockResolvedValue([]);
    listRevisionFeedbacksMock.mockResolvedValue([]);
    getRunMock.mockReturnValue(new Promise(() => {}));
    importRunMock.mockReturnValue(new Promise(() => {}));
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows the fit card in step 1 and keeps exactly five step headings", async () => {
    getJobMock.mockResolvedValue(scoredJob());
    renderJob();
    await ready();

    const step = screen.getByRole("region", {
      name: /step 1: read the job description/i,
    });
    expect(
      within(step).getByRole("heading", { level: 4, name: "Job fit" }),
    ).toBeInTheDocument();
    expect(within(step).getByText("82 · Strong fit")).toBeInTheDocument();
    expect(
      within(step).getByRole("button", { name: "Re-score fit" }),
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent),
    ).toEqual([
      "Read the job description",
      "Choose resume source",
      "Generate a draft",
      "Review and approve drafts",
      "Send your application",
    ]);
  });

  it("scores the job and updates the card", async () => {
    const user = userEvent.setup();
    getJobMock.mockResolvedValue(makeJob());
    scoreJobFitMock.mockResolvedValue(
      scoredJob({
        score: 73,
        verdict: "possible",
        reasons: ["Decent overlap."],
      }),
    );
    renderJob();
    await ready();

    await user.click(screen.getByRole("button", { name: "Score fit" }));

    expect(scoreJobFitMock).toHaveBeenCalledWith("job-1");
    await screen.findByText("73 · Possible fit");
    expect(screen.getByText("Decent overlap.")).toBeInTheDocument();
  });

  it("warns for a skip verdict without blocking generation", async () => {
    const user = userEvent.setup();
    getJobMock.mockResolvedValue(
      scoredJob({
        score: 20,
        verdict: "skip",
        dealbreakers_hit: ["Requires on-site work"],
      }),
    );
    createRunMock.mockResolvedValue(newRun);
    startRunMock.mockResolvedValue({ ...newRun, status: "running" });
    renderJob();
    await ready();

    const warning = document.getElementById("fit-skip-warning");
    expect(warning).not.toBeNull();
    expect(warning).toHaveTextContent(/^Warning:/);
    expect(warning).toHaveTextContent(/skip/i);
    expect(warning).toHaveTextContent("Requires on-site work");
    expect(warning).toHaveTextContent(/you can still generate a draft/i);

    const generate = screen.getByRole("button", {
      name: /^generate automatically$/i,
    });
    const word = screen.getByRole("button", {
      name: /prepare for claude for word/i,
    });
    expect(generate).toHaveAttribute("aria-describedby", "fit-skip-warning");
    expect(word).toHaveAttribute("aria-describedby", "fit-skip-warning");

    await user.selectOptions(
      screen.getByLabelText(/master resume/i),
      "resume-1",
    );
    await user.click(generate);

    await waitFor(() => expect(createRunMock).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(startRunMock).toHaveBeenCalledWith("run-1"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it.each([
    ["a strong fit", () => scoredJob({ score: 90, verdict: "strong" })],
    ["a stretch fit", () => scoredJob({ score: 45, verdict: "stretch" })],
    ["an unscored job", () => makeJob()],
    ["a dry-run placeholder", () => placeholderJob()],
  ])("shows no skip warning for %s", async (_name, build) => {
    getJobMock.mockResolvedValue(build());
    renderJob();
    await ready();
    expect(document.getElementById("fit-skip-warning")).toBeNull();
    expect(
      screen.getByRole("button", { name: /^generate automatically$/i }),
    ).not.toHaveAttribute("aria-describedby");
  });

  it("drops a score that finishes after the route moved to another job", async () => {
    const user = userEvent.setup();
    let release!: (job: Job) => void;
    getJobMock.mockImplementation((id: string) =>
      Promise.resolve(
        id === "job-2"
          ? makeJob({ id: "job-2", title: "Staff Designer" })
          : makeJob(),
      ),
    );
    scoreJobFitMock.mockReturnValue(
      new Promise<Job>((resolve) => {
        release = resolve;
      }),
    );
    render(
      <MemoryRouter initialEntries={["/jobs/job-1"]}>
        <Link to="/jobs/job-2">Other job</Link>
        <Routes>
          <Route path="/jobs/:jobId" element={<JobDetailPage />} />
        </Routes>
      </MemoryRouter>,
    );
    await ready();

    await user.click(screen.getByRole("button", { name: "Score fit" }));
    await user.click(screen.getByRole("link", { name: "Other job" }));
    await screen.findByRole("heading", { level: 2, name: /staff designer/i });

    release(scoredJob({ score: 91, verdict: "strong" }, { id: "job-1" }));
    await new Promise((r) => setTimeout(r, 20));

    expect(screen.queryByText("91 · Strong fit")).toBeNull();
    expect(
      screen.getByRole("heading", { level: 2, name: /staff designer/i }),
    ).toBeInTheDocument();
    expect(screen.getByText("Not scored")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Score fit" }),
    ).not.toBeDisabled();
  });

  describe("scoring the server is already doing", () => {
    async function flush() {
      await act(async () => {
        for (let i = 0; i < 10; i += 1) await Promise.resolve();
      });
    }
    async function pollOnce() {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(WORK_POLL_INTERVAL_MS);
      });
      await flush();
    }

    afterEach(() => {
      vi.useRealTimers();
    });

    it("shows Scoring… for a job being scored when the page loads, then the new score", async () => {
      getJobMock
        .mockResolvedValueOnce(makeJob({ fit_scoring: true }))
        .mockResolvedValue(
          scoredJob({ score: 73, verdict: "possible", reasons: ["Decent overlap."] }),
        );
      vi.useFakeTimers();
      renderJob();
      await flush();

      expect(screen.getByRole("button", { name: "Scoring…" })).toBeInTheDocument();
      expect(scoreJobFitMock).not.toHaveBeenCalled();

      await pollOnce();

      expect(screen.getByText("73 · Possible fit")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Re-score fit" })).toBeInTheDocument();
      // The flag cleared, so polling stops.
      const calls = getJobMock.mock.calls.length;
      await act(async () => {
        await vi.advanceTimersByTimeAsync(WORK_POLL_INTERVAL_MS * 4);
      });
      expect(getJobMock.mock.calls.length).toBe(calls);
    });

    it("keeps the previous score when the server's scoring failed", async () => {
      const previous = scoredJob({ score: 61, verdict: "possible" });
      getJobMock
        .mockResolvedValueOnce({ ...previous, fit_scoring: true })
        .mockResolvedValue({
          ...previous,
          fit_scoring: false,
          fit_scoring_error: "the model timed out",
        });
      vi.useFakeTimers();
      renderJob();
      await flush();
      expect(screen.getByRole("button", { name: "Scoring…" })).toBeInTheDocument();

      await pollOnce();

      expect(screen.getByText("61 · Possible fit")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Re-score fit" })).toBeInTheDocument();
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Scoring failed: the model timed out",
      );
      expect(screen.getByRole("alert")).toHaveTextContent(
        "The previous score is kept.",
      );
    });

    it("does not poll a job that is not being scored", async () => {
      vi.useFakeTimers();
      renderJob();
      await flush();
      const calls = getJobMock.mock.calls.length;

      await act(async () => {
        await vi.advanceTimersByTimeAsync(WORK_POLL_INTERVAL_MS * 4);
      });

      expect(getJobMock.mock.calls.length).toBe(calls);
    });

    it("never overlaps a poll with one that has not answered", async () => {
      getJobMock
        .mockResolvedValueOnce(makeJob({ fit_scoring: true }))
        .mockReturnValueOnce(new Promise(() => {}));
      vi.useFakeTimers();
      renderJob();
      await flush();
      expect(getJobMock).toHaveBeenCalledTimes(1);

      await pollOnce();
      expect(getJobMock).toHaveBeenCalledTimes(2);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(WORK_POLL_INTERVAL_MS * 5);
      });
      expect(getJobMock).toHaveBeenCalledTimes(2);
    });

    it("shows a request that the server refuses as already being scored", async () => {
      const user = userEvent.setup();
      scoreJobFitMock.mockRejectedValue(
        new ApiErrorMock("Request failed with status 409", 409, {
          detail: {
            error: "fit_scoring_in_progress",
            message: "This job is already being scored.",
          },
        }),
      );
      renderJob();
      await ready();

      await user.click(screen.getByRole("button", { name: "Score fit" }));

      expect(await screen.findByRole("button", { name: "Scoring…" })).toBeInTheDocument();
      expect(screen.queryByRole("alert")).toBeNull();
    });
  });
});
