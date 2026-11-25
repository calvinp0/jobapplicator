import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const {
  getRunMock,
  startRunMock,
  importRunMock,
  listResumeVersionsMock,
  getJobMock,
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
    getRunMock: vi.fn(),
    startRunMock: vi.fn(),
    importRunMock: vi.fn(),
    listResumeVersionsMock: vi.fn(),
    getJobMock: vi.fn(),
    ApiErrorMock,
  };
});

vi.mock("../api", () => ({
  getRun: getRunMock,
  startRun: startRunMock,
  importRun: importRunMock,
  listResumeVersions: listResumeVersionsMock,
  getJob: getJobMock,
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

import { RunDetailPage, RUN_POLL_INTERVAL_MS } from "../pages/RunDetailPage";

function renderRunDetail(runId: string) {
  return render(
    <MemoryRouter initialEntries={[`/runs/${runId}`]}>
      <Routes>
        <Route path="/runs/:runId" element={<RunDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const job = {
  id: "job-1",
  source_platform: "linkedin",
  external_url: null,
  external_job_id: null,
  company: "Acme Corp",
  title: "Senior Engineer",
  location: null,
  description_text: "",
  application_method: null,
  created_from_capture_id: null,
  created_at: "2026-05-22T10:00:00Z",
  updated_at: "2026-05-22T10:00:00Z",
};

const runningRun = {
  id: "run-1",
  job_id: "job-1",
  master_resume_id: "resume-1",
  evidence_bank_id: null,
  run_dir: "runs/run-1",
  status: "running",
  prompt_hash: "p",
  input_hash: "i",
  output_hash: null,
  created_at: "2026-05-22T12:00:00Z",
  started_at: "2026-05-22T12:01:00Z",
  completed_at: null,
  error_message: null,
};

const completedRun = {
  ...runningRun,
  status: "completed",
  output_hash: "o",
  completed_at: "2026-05-22T12:05:00Z",
};

const importedRun = {
  ...completedRun,
  status: "imported",
};

// Finished on the server, but the server could not load the draft.
const importFailedRun = {
  ...completedRun,
  error_message: "Import failed: expected output file missing: output/tailored_resume.docx",
};

const failedRun = {
  ...runningRun,
  status: "failed",
  completed_at: "2026-05-22T12:02:00Z",
  error_message: "model error",
};

const resumeVersion = {
  id: "version-1",
  job_id: "job-1",
  master_resume_id: "resume-1",
  claude_run_id: "run-1",
  version_number: 1,
  content_markdown: "# Resume",
  docx_path: "runs/run-1/output/resume.docx",
  pdf_path: null,
  content_hash: "abc",
  prompt_hash: "p",
  source: "claude_run",
  approved_at: null,
  created_at: "2026-05-22T12:06:00Z",
};

async function flushMicrotasks() {
  // Resolve any chains of awaited promises. `act` keeps React state
  // updates batched and avoids "not wrapped in act" warnings.
  await act(async () => {
    for (let i = 0; i < 6; i += 1) {
      await Promise.resolve();
    }
  });
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe("RunDetailPage follows a run the server owns", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    getJobMock.mockResolvedValue(job);
    listResumeVersionsMock.mockResolvedValue([]);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it("polls getRun every interval while the run is active", async () => {
    getRunMock
      .mockResolvedValueOnce({ ...runningRun })
      .mockResolvedValueOnce({ ...runningRun })
      .mockResolvedValueOnce({ ...runningRun });

    renderRunDetail("run-1");

    await flushMicrotasks();
    expect(getRunMock).toHaveBeenCalledTimes(1);

    await advance(RUN_POLL_INTERVAL_MS);
    expect(getRunMock).toHaveBeenCalledTimes(2);

    await advance(RUN_POLL_INTERVAL_MS);
    expect(getRunMock).toHaveBeenCalledTimes(3);
  });

  it("follows running -> completed -> imported without importing from the browser", async () => {
    getRunMock
      .mockResolvedValueOnce({ ...runningRun })
      .mockResolvedValueOnce({ ...completedRun })
      .mockResolvedValueOnce({ ...importedRun });
    listResumeVersionsMock
      .mockResolvedValueOnce([])
      .mockResolvedValue([resumeVersion]);

    renderRunDetail("run-1");
    await flushMicrotasks();
    expect(getRunMock).toHaveBeenCalledTimes(1);

    await advance(RUN_POLL_INTERVAL_MS);
    await flushMicrotasks();
    // `completed` with no draft and no error: the server is still importing.
    expect(getRunMock).toHaveBeenCalledTimes(2);

    await advance(RUN_POLL_INTERVAL_MS);
    await flushMicrotasks();
    expect(getRunMock).toHaveBeenCalledTimes(3);

    // Imported: the draft is fetched and polling stops.
    await advance(RUN_POLL_INTERVAL_MS * 3);
    expect(getRunMock).toHaveBeenCalledTimes(3);
    expect(importRunMock).not.toHaveBeenCalled();
    expect(screen.getByText(/Resume version:/i)).toBeInTheDocument();
  });

  it("stops polling once the run reaches the terminal `failed` state", async () => {
    getRunMock
      .mockResolvedValueOnce({ ...runningRun })
      .mockResolvedValueOnce({ ...failedRun });

    renderRunDetail("run-1");
    await flushMicrotasks();
    expect(getRunMock).toHaveBeenCalledTimes(1);

    await advance(RUN_POLL_INTERVAL_MS);
    expect(getRunMock).toHaveBeenCalledTimes(2);

    await advance(RUN_POLL_INTERVAL_MS * 3);
    expect(getRunMock).toHaveBeenCalledTimes(2);
    expect(importRunMock).not.toHaveBeenCalled();
  });

  it("never calls importRun by itself for a completed run", async () => {
    getRunMock.mockResolvedValue({ ...completedRun });

    renderRunDetail("run-1");
    await flushMicrotasks();
    await advance(RUN_POLL_INTERVAL_MS * 4);
    await flushMicrotasks();

    expect(importRunMock).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("button", { name: /import again/i }),
    ).not.toBeInTheDocument();
  });

  it("tells the operator they can leave while the server works", async () => {
    getRunMock.mockResolvedValue({ ...runningRun });

    renderRunDetail("run-1");
    await flushMicrotasks();

    expect(
      screen.getByText(
        /being generated on the server\. You can leave this page/i,
      ),
    ).toBeInTheDocument();
  });

  it("does not leak timers after unmount", async () => {
    getRunMock.mockResolvedValue({ ...runningRun });

    const { unmount } = renderRunDetail("run-1");
    await flushMicrotasks();
    expect(getRunMock).toHaveBeenCalledTimes(1);

    unmount();

    await advance(RUN_POLL_INTERVAL_MS * 5);
    expect(getRunMock).toHaveBeenCalledTimes(1);
  });

  it("never overlaps a poll with one that has not answered", async () => {
    getRunMock
      .mockResolvedValueOnce({ ...runningRun })
      .mockReturnValueOnce(new Promise(() => {}));

    renderRunDetail("run-1");
    await flushMicrotasks();
    expect(getRunMock).toHaveBeenCalledTimes(1);

    await advance(RUN_POLL_INTERVAL_MS);
    expect(getRunMock).toHaveBeenCalledTimes(2);

    // The second poll never answers, so no third request is made.
    await advance(RUN_POLL_INTERVAL_MS * 5);
    expect(getRunMock).toHaveBeenCalledTimes(2);
  });

  it("shows the import error and imports again only when the operator asks", async () => {
    getRunMock.mockResolvedValue({ ...importFailedRun });
    importRunMock.mockResolvedValue(resumeVersion);

    renderRunDetail("run-1");
    await flushMicrotasks();

    expect(
      screen.getByText(/draft could not be loaded/i, { selector: "p" }),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/expected output file missing/i).length).toBeGreaterThan(0);
    await advance(RUN_POLL_INTERVAL_MS * 3);
    expect(importRunMock).not.toHaveBeenCalled();
    // A completed run with a recorded error is not polled.
    expect(getRunMock).toHaveBeenCalledTimes(1);

    // Use real timers briefly so userEvent can resolve its delays.
    vi.useRealTimers();
    try {
      const userEvent = (await import("@testing-library/user-event")).default;
      const user = userEvent.setup();
      getRunMock.mockResolvedValue({ ...importedRun });
      await user.click(
        await screen.findByRole("button", { name: /import again/i }),
      );
    } finally {
      vi.useFakeTimers();
    }

    await flushMicrotasks();
    expect(importRunMock).toHaveBeenCalledTimes(1);
    expect(importRunMock).toHaveBeenCalledWith("run-1");
  });

  it("makes the header badge agree with the status row when the import failed", async () => {
    getRunMock.mockResolvedValue({ ...importFailedRun });

    const { container } = renderRunDetail("run-1");
    await flushMicrotasks();

    const badge = container.querySelector(".status-badge") as HTMLElement;
    expect(badge).toHaveTextContent("Draft could not be loaded");
    expect(badge).toHaveClass("status-badge-failed");
    expect(screen.queryByText(/loading draft/i)).not.toBeInTheDocument();
  });

  it("calls a run that was never started Not started in the badge, not Queued", async () => {
    getRunMock.mockResolvedValue({
      ...runningRun,
      status: "created",
      started_at: null,
      tailoring_method: "auto",
    });

    const { container } = renderRunDetail("run-1");
    await flushMicrotasks();

    const badge = container.querySelector(".status-badge") as HTMLElement;
    expect(badge).toHaveTextContent("Not started");
    expect(screen.queryByText("Queued")).not.toBeInTheDocument();
  });

  it("shows the server's message when importing again fails", async () => {
    getRunMock.mockResolvedValue({ ...importFailedRun });
    importRunMock.mockRejectedValue(
      new ApiErrorMock(
        "Request to /runs/run-1/import failed with status 400",
        400,
        { detail: "expected output file missing: output/tailored_resume.docx" },
      ),
    );

    renderRunDetail("run-1");
    await flushMicrotasks();

    vi.useRealTimers();
    try {
      const userEvent = (await import("@testing-library/user-event")).default;
      const user = userEvent.setup();
      await user.click(
        await screen.findByRole("button", { name: /import again/i }),
      );
    } finally {
      vi.useFakeTimers();
    }
    await flushMicrotasks();

    expect(importRunMock).toHaveBeenCalledTimes(1);
    expect(
      screen.getAllByText(/expected output file missing/i).length,
    ).toBeGreaterThan(0);
    expect(screen.queryByText(/failed with status/i)).not.toBeInTheDocument();
  });
});
