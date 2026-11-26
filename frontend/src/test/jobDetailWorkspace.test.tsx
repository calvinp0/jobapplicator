import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  act,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { WORK_POLL_INTERVAL_MS } from "../components/jobs";

const {
  getJobMock,
  listMasterResumesMock,
  listEvidenceBanksMock,
  listResumeVersionsMock,
  listRunsMock,
  listApplicationsMock,
  listRevisionFeedbacksMock,
  createRunMock,
  startRunMock,
  createApplicationMock,
  getRunMock,
  importRunMock,
  getLlmProviderSettingMock,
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
    listMasterResumesMock: vi.fn(),
    listEvidenceBanksMock: vi.fn(),
    listResumeVersionsMock: vi.fn(),
    listRunsMock: vi.fn(),
    listApplicationsMock: vi.fn(),
    listRevisionFeedbacksMock: vi.fn(),
    createRunMock: vi.fn(),
    startRunMock: vi.fn(),
    createApplicationMock: vi.fn(),
    getRunMock: vi.fn(),
    importRunMock: vi.fn(),
    getLlmProviderSettingMock: vi.fn(),
    ApiErrorMock,
  };
});

vi.mock("../api", () => ({
  getJob: getJobMock,
  listMasterResumes: listMasterResumesMock,
  listEvidenceBanks: listEvidenceBanksMock,
  listResumeVersions: listResumeVersionsMock,
  listRuns: listRunsMock,
  listApplications: listApplicationsMock,
  listRevisionFeedbacks: listRevisionFeedbacksMock,
  createRun: createRunMock,
  startRun: startRunMock,
  createApplication: createApplicationMock,
  getRun: getRunMock,
  importRun: importRunMock,
  getLlmProviderSetting: getLlmProviderSettingMock,
  getRunLog: vi.fn(() =>
    Promise.resolve({ run_id: "stub", lines: [], truncated: false }),
  ),
  getRunProgress: vi.fn(() =>
    Promise.resolve({ run_id: "stub", lines: [], truncated: false }),
  ),
  ApiError: ApiErrorMock,
}));

import { JobDetailPage } from "../pages/JobDetailPage";

function renderJob(jobId: string) {
  return render(
    <MemoryRouter initialEntries={[`/jobs/${jobId}`]}>
      <Routes>
        <Route path="/jobs/:jobId" element={<JobDetailPage />} />
        <Route path="/runs/:runId" element={<div>run detail stub</div>} />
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
  description_text: "We are hiring. Build great things.",
  application_method: null,
  created_from_capture_id: null,
  created_at: "2026-05-22T10:00:00Z",
  updated_at: "2026-05-22T10:00:00Z",
};

const resume = {
  id: "resume-1",
  name: "Generalist",
  source_path: null,
  content_markdown: "# Calvin",
  created_at: "2026-05-22T10:00:00Z",
  updated_at: "2026-05-22T10:00:00Z",
};

describe("JobDetailPage five-step workspace", () => {
  beforeEach(() => {
    getJobMock.mockResolvedValue(job);
    listMasterResumesMock.mockResolvedValue([resume]);
    listEvidenceBanksMock.mockResolvedValue([]);
    listResumeVersionsMock.mockResolvedValue([]);
    listRunsMock.mockResolvedValue([]);
    listApplicationsMock.mockResolvedValue([]);
    listRevisionFeedbacksMock.mockResolvedValue([]);
    getLlmProviderSettingMock.mockResolvedValue({
      default_provider: "claude_code",
      available: [
        {
          id: "claude_code",
          display_name: "Claude Code",
          default_binary: "claude",
          binary_env_var: "JOBAPPLY_CLAUDE_BINARY",
        },
      ],
    });
    // Defensive defaults: the page polls `getRun` while the server works on
    // a run. We stall it with a never-resolving promise so individual tests
    // can assert against the *initial* rendered state without racing the
    // poller. The browser never imports on its own, so `importRun` stays
    // idle unless a test clicks "Import again".
    getRunMock.mockReturnValue(new Promise(() => {}));
    importRunMock.mockReturnValue(new Promise(() => {}));
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders all five step headings in workflow order", async () => {
    renderJob("job-1");

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /senior engineer/i }),
      ).toBeInTheDocument(),
    );

    const headings = screen
      .getAllByRole("heading", { level: 3 })
      .map((h) => h.textContent);

    expect(headings).toEqual([
      "Read the job description",
      "Choose resume source",
      "Generate a draft",
      "Review and approve drafts",
      "Send your application",
    ]);
  });

  it("renders the tailoring setup aside panel with the resume + method fields", async () => {
    renderJob("job-1");

    const panel = await screen.findByTestId("tailoring-setup-panel");
    // Heading lives at h4 inside the aside so the existing 5-step h3 list
    // remains exact.
    expect(
      within(panel).getByRole("heading", { level: 4, name: /tailoring setup/i }),
    ).toBeInTheDocument();
    expect(within(panel).getByText(/primary resume/i)).toBeInTheDocument();
    expect(within(panel).getByText(/evidence sources/i)).toBeInTheDocument();
    expect(within(panel).getByText(/tailoring method/i)).toBeInTheDocument();
  });

  it("updates the tailoring setup primary-resume line after the user picks a resume", async () => {
    const user = userEvent.setup();
    renderJob("job-1");

    const panel = await screen.findByTestId("tailoring-setup-panel");
    // Initial state: prompts the user to pick a resume.
    expect(
      within(panel).getByText(/choose one in step 2/i),
    ).toBeInTheDocument();

    await user.selectOptions(
      screen.getByLabelText(/master resume/i),
      "resume-1",
    );

    // After selecting, the resume name surfaces in the aside summary.
    expect(within(panel).getByText("Generalist")).toBeInTheDocument();
  });

  it("exposes the job description as a clickable toggle button", async () => {
    const user = userEvent.setup();
    renderJob("job-1");

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /senior engineer/i }),
      ).toBeInTheDocument(),
    );

    const toggle = screen.getByRole("button", {
      name: /read job description/i,
    });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByText(/build great things/i),
    ).not.toBeInTheDocument();

    await user.click(toggle);

    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText(/build great things/i)).toBeInTheDocument();
  });

  it("creates and starts a run as one user action when clicking Generate Automatically", async () => {
    const user = userEvent.setup();
    createRunMock.mockResolvedValue({
      id: "run-new",
      job_id: "job-1",
      master_resume_id: "resume-1",
      evidence_bank_id: null,
      run_dir: "runs/run-new",
      status: "created",
      prompt_hash: null,
      input_hash: null,
      output_hash: null,
      created_at: "2026-05-22T12:00:00Z",
      started_at: null,
      completed_at: null,
      error_message: null,
    });
    startRunMock.mockResolvedValue({
      id: "run-new",
      job_id: "job-1",
      master_resume_id: "resume-1",
      evidence_bank_id: null,
      run_dir: "runs/run-new",
      status: "running",
      prompt_hash: null,
      input_hash: null,
      output_hash: null,
      created_at: "2026-05-22T12:00:00Z",
      started_at: "2026-05-22T12:00:01Z",
      completed_at: null,
      error_message: null,
    });

    renderJob("job-1");

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /senior engineer/i }),
      ).toBeInTheDocument(),
    );

    await user.selectOptions(
      screen.getByLabelText(/master resume/i),
      "resume-1",
    );
    await user.click(
      screen.getByRole("button", { name: /^generate automatically$/i }),
    );

    await waitFor(() =>
      expect(createRunMock).toHaveBeenCalledTimes(1),
    );
    await waitFor(() => expect(startRunMock).toHaveBeenCalledWith("run-new"));
    expect(startRunMock).toHaveBeenCalledTimes(1);
    // The server owns the rest: the browser neither invokes nor imports.
    expect(importRunMock).not.toHaveBeenCalled();
  });

  it("shows the source_format as an uppercase badge on filesystem resumes", async () => {
    listMasterResumesMock.mockResolvedValue([
      {
        id: "fs:abcdef0123456789",
        name: "calvin_resume.docx",
        source_path: "candidate_context/master_resumes/calvin_resume.docx",
        content_markdown: "",
        created_at: "2026-05-22T10:00:00Z",
        updated_at: "2026-05-22T10:00:00Z",
        source: "filesystem",
        source_format: "docx",
        is_demo: false,
      },
      {
        ...resume,
        name: "Demo Master Resume",
        source: "database",
        is_demo: true,
      },
    ]);

    renderJob("job-1");

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /senior engineer/i }),
      ).toBeInTheDocument(),
    );

    const select = screen.getByLabelText(/master resume/i) as HTMLSelectElement;
    const optionTexts = Array.from(select.options).map((o) => o.text);
    // Filesystem entry comes first and carries the uppercase format badge.
    expect(optionTexts[1]).toBe("calvin_resume.docx [DOCX]");
    // Demo DB entry stays available but without a badge.
    expect(optionTexts[2]).toBe("Demo Master Resume");
  });

  it("sends the filesystem resume id when generating a run from a discovered DOCX", async () => {
    const user = userEvent.setup();
    listMasterResumesMock.mockResolvedValue([
      {
        id: "fs:abcdef0123456789",
        name: "calvin_resume.docx",
        source_path: "candidate_context/master_resumes/calvin_resume.docx",
        content_markdown: "",
        created_at: "2026-05-22T10:00:00Z",
        updated_at: "2026-05-22T10:00:00Z",
        source: "filesystem",
        source_format: "docx",
        is_demo: false,
      },
    ]);
    createRunMock.mockResolvedValue({
      id: "run-fs",
      job_id: "job-1",
      master_resume_id: "fs:abcdef0123456789",
      evidence_bank_id: null,
      run_dir: "runs/run-fs",
      status: "created",
      prompt_hash: null,
      input_hash: null,
      output_hash: null,
      created_at: "2026-05-22T12:00:00Z",
      started_at: null,
      completed_at: null,
      error_message: null,
    });
    startRunMock.mockResolvedValue({
      id: "run-fs",
      job_id: "job-1",
      master_resume_id: "fs:abcdef0123456789",
      evidence_bank_id: null,
      run_dir: "runs/run-fs",
      status: "running",
      prompt_hash: null,
      input_hash: null,
      output_hash: null,
      created_at: "2026-05-22T12:00:00Z",
      started_at: "2026-05-22T12:00:01Z",
      completed_at: null,
      error_message: null,
    });

    renderJob("job-1");

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /senior engineer/i }),
      ).toBeInTheDocument(),
    );

    await user.selectOptions(
      screen.getByLabelText(/master resume/i),
      "fs:abcdef0123456789",
    );
    await user.click(
      screen.getByRole("button", { name: /^generate automatically$/i }),
    );

    await waitFor(() => expect(createRunMock).toHaveBeenCalledTimes(1));
    expect(createRunMock).toHaveBeenCalledWith(
      expect.objectContaining({
        job_id: "job-1",
        master_resume_id: "fs:abcdef0123456789",
      }),
    );
  });

  it("renders the needs-import state when a completed run has no matching ResumeVersion", async () => {
    listRunsMock.mockResolvedValue([
      {
        id: "run-completed",
        job_id: "job-1",
        master_resume_id: "resume-1",
        evidence_bank_id: null,
        run_dir: "runs/run-completed",
        status: "completed",
        prompt_hash: null,
        input_hash: null,
        output_hash: null,
        created_at: "2026-05-22T13:00:00Z",
        started_at: "2026-05-22T13:00:01Z",
        completed_at: "2026-05-22T13:05:00Z",
        error_message: null,
      },
    ]);
    listResumeVersionsMock.mockResolvedValue([]);

    renderJob("job-1");

    const generateStep = await screen.findByRole("region", {
      name: /step 3: generate a draft/i,
    });

    const runLink = within(generateStep).getByRole("link", {
      name: /tailoring finished\. loading the generated draft/i,
    });
    expect(runLink).toHaveAttribute("href", "/runs/run-completed");
  });

  it("updates step 3 from `Tailoring in progress` to `Draft ready to review` after the poller observes completed → imported", async () => {
    const runningRun = {
      id: "run-1",
      job_id: "job-1",
      master_resume_id: "resume-1",
      evidence_bank_id: null,
      run_dir: "runs/run-1",
      status: "running",
      prompt_hash: null,
      input_hash: null,
      output_hash: null,
      created_at: "2026-05-22T13:00:00Z",
      started_at: "2026-05-22T13:00:01Z",
      completed_at: null,
      error_message: null,
    };
    const completedRunRecord = {
      ...runningRun,
      status: "completed",
      completed_at: "2026-05-22T13:05:00Z",
    };
    const importedRunRecord = {
      ...completedRunRecord,
      status: "imported",
    };
    const newVersion = {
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
      created_at: "2026-05-22T13:06:00Z",
    };

    listRunsMock.mockResolvedValue([runningRun]);
    // Initial page-load fetch returns empty; the refresh triggered once the
    // run is imported returns the new version. The server does the import.
    listResumeVersionsMock.mockReset();
    listResumeVersionsMock.mockResolvedValueOnce([]);
    listResumeVersionsMock.mockResolvedValue([newVersion]);
    getRunMock.mockReset();
    // First poll returns completed (the server is importing); the second
    // returns imported.
    getRunMock
      .mockResolvedValueOnce(completedRunRecord)
      .mockResolvedValueOnce(importedRunRecord);

    // Fake timers must be active *before* render so the polling hook's
    // timeout is mocked, not native.
    vi.useFakeTimers();
    try {
      renderJob("job-1");

      // Flush the initial-load microtasks (Promise.all of mocked API calls).
      await act(async () => {
        for (let i = 0; i < 8; i += 1) await Promise.resolve();
      });

      const generateStep = screen.getByRole("region", {
        name: /step 3: generate a draft/i,
      });
      expect(
        within(generateStep).getByText(/Tailoring in progress/i),
      ).toBeInTheDocument();

      // First cycle observes `completed`, the second `imported`; the page
      // then loads the draft. It never calls importRun itself.
      await act(async () => {
        await vi.advanceTimersByTimeAsync(WORK_POLL_INTERVAL_MS);
      });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(WORK_POLL_INTERVAL_MS);
      });
      await act(async () => {
        for (let i = 0; i < 8; i += 1) await Promise.resolve();
      });

      expect(importRunMock).not.toHaveBeenCalled();

      const step3After = screen.getByRole("region", {
        name: /step 3: generate a draft/i,
      });
      expect(
        within(step3After).getByText(/Draft ready to review/i),
      ).toBeInTheDocument();
      expect(
        within(step3After).queryByText(/Tailoring in progress/i),
      ).not.toBeInTheDocument();

      // The newly-imported draft must appear in step 4 without the user
      // refreshing the page. This is the "show Draft 2, Draft 3
      // automatically" acceptance criterion.
      const step4 = screen.getByRole("region", {
        name: /step 4: review and approve drafts/i,
      });
      expect(within(step4).getByText(/Draft 1/i)).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not show a multi-hour elapsed value for a brand-new run with a tz-less created_at", async () => {
    // Regression for the `3h 0m elapsed` bug. Backend timestamps from
    // SQLite arrive without a `Z` suffix; the page must treat them as
    // UTC and read elapsed time in seconds.
    const justCreatedRun = {
      id: "run-new",
      job_id: "job-1",
      master_resume_id: "resume-1",
      evidence_bank_id: null,
      run_dir: "runs/run-new",
      status: "running",
      prompt_hash: null,
      input_hash: null,
      output_hash: null,
      // No `Z` — the SQLite-naive shape.
      created_at: "2026-05-22T13:00:00",
      started_at: "2026-05-22T13:00:01",
      completed_at: null,
      error_message: null,
    };
    listRunsMock.mockResolvedValue([justCreatedRun]);
    listResumeVersionsMock.mockResolvedValue([]);

    // Freeze "now" three seconds after start. In a TZ != UTC environment
    // the pre-fix code would have rendered hours of elapsed time.
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-05-22T13:00:04Z"));
    try {
      renderJob("job-1");

      await act(async () => {
        for (let i = 0; i < 8; i += 1) await Promise.resolve();
      });

      const generateStep = screen.getByRole("region", {
        name: /step 3: generate a draft/i,
      });
      // Within 5s of start → "just now". Definitely NOT `3h` or any hours value.
      expect(within(generateStep).getByText(/just now/i)).toBeInTheDocument();
      expect(within(generateStep).queryByText(/\d+h/)).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  describe("work the server is already doing", () => {
    const baseRun = {
      id: "run-1",
      job_id: "job-1",
      master_resume_id: "resume-1",
      evidence_bank_id: null,
      run_dir: "runs/run-1",
      status: "running",
      prompt_hash: null,
      input_hash: null,
      output_hash: null,
      created_at: "2026-05-22T13:00:00Z",
      started_at: "2026-05-22T13:00:01Z",
      completed_at: null,
      error_message: null,
    };

    async function flush() {
      await act(async () => {
        for (let i = 0; i < 8; i += 1) await Promise.resolve();
      });
    }

    it("shows the in-progress state for a run that is already running when the page loads", async () => {
      listRunsMock.mockResolvedValue([baseRun]);

      renderJob("job-1");

      const step = await screen.findByRole("region", {
        name: /step 3: generate a draft/i,
      });
      expect(within(step).getByText(/Tailoring in progress/i)).toBeInTheDocument();
      expect(
        within(step).getByText(/You can leave this page/i),
      ).toBeInTheDocument();
      // One draft is generated at a time.
      expect(
        within(step).getByRole("button", { name: /^generating…$/i }),
      ).toBeDisabled();
      expect(importRunMock).not.toHaveBeenCalled();
    });

    it("keeps polling a run that the server is importing, then shows the draft", async () => {
      const version = {
        id: "version-1",
        job_id: "job-1",
        master_resume_id: "resume-1",
        claude_run_id: "run-1",
        version_number: 1,
        content_markdown: "# Resume",
        docx_path: null,
        pdf_path: null,
        content_hash: "abc",
        prompt_hash: "p",
        source: "claude_run",
        approved_at: null,
        created_at: "2026-05-22T13:06:00Z",
      };
      listRunsMock.mockResolvedValue([baseRun]);
      listResumeVersionsMock.mockReset();
      listResumeVersionsMock.mockResolvedValueOnce([]);
      listResumeVersionsMock.mockResolvedValue([version]);
      getRunMock.mockReset();
      getRunMock.mockResolvedValue({ ...baseRun, status: "imported" });

      vi.useFakeTimers();
      try {
        renderJob("job-1");
        await flush();
        await act(async () => {
          await vi.advanceTimersByTimeAsync(WORK_POLL_INTERVAL_MS);
        });
        await flush();

        const step = screen.getByRole("region", {
          name: /step 3: generate a draft/i,
        });
        expect(within(step).getByText(/Draft ready to review/i)).toBeInTheDocument();
        expect(importRunMock).not.toHaveBeenCalled();
        const calls = getRunMock.mock.calls.length;
        await act(async () => {
          await vi.advanceTimersByTimeAsync(WORK_POLL_INTERVAL_MS * 4);
        });
        expect(getRunMock.mock.calls.length).toBe(calls);
      } finally {
        vi.useRealTimers();
      }
    });

    it("offers Import again, and only imports when clicked, for a run whose import failed", async () => {
      const user = userEvent.setup();
      listRunsMock.mockResolvedValue([
        {
          ...baseRun,
          status: "completed",
          completed_at: "2026-05-22T13:05:00Z",
          error_message: "Import failed: expected output file missing: output/x",
        },
      ]);
      importRunMock.mockReset();
      importRunMock.mockRejectedValue(new Error("still broken"));

      renderJob("job-1");

      const step = await screen.findByRole("region", {
        name: /step 3: generate a draft/i,
      });
      expect(
        within(step).getByText(/draft could not be loaded/i),
      ).toBeInTheDocument();
      expect(within(step).getByText(/expected output file missing/i)).toBeInTheDocument();
      expect(importRunMock).not.toHaveBeenCalled();

      await user.click(within(step).getByRole("button", { name: /import again/i }));

      await waitFor(() => expect(importRunMock).toHaveBeenCalledWith("run-1"));
      expect(importRunMock).toHaveBeenCalledTimes(1);
    });

    it("does not call a Word handoff run that was only prepared 'Tailoring in progress'", async () => {
      listRunsMock.mockResolvedValue([
        { ...baseRun, id: "run-word", status: "created", tailoring_method: "word_handoff" },
      ]);

      renderJob("job-1");

      const step = await screen.findByRole("region", {
        name: /step 3: generate a draft/i,
      });
      expect(within(step).queryByText(/Tailoring in progress/i)).not.toBeInTheDocument();
      expect(within(step).queryByText(/Draft not started/i)).not.toBeInTheDocument();
      expect(
        within(step).queryByRole("button", { name: /start tailoring/i }),
      ).not.toBeInTheDocument();
      expect(startRunMock).not.toHaveBeenCalled();
    });

    it("offers to start an automatic run that was created but never started", async () => {
      const user = userEvent.setup();
      listRunsMock.mockResolvedValue([
        { ...baseRun, status: "created", started_at: null, tailoring_method: "auto" },
      ]);
      startRunMock.mockResolvedValue({ ...baseRun });

      renderJob("job-1");

      const step = await screen.findByRole("region", {
        name: /step 3: generate a draft/i,
      });
      expect(within(step).getByText(/Draft not started/i)).toBeInTheDocument();
      // A run that never started is described as created, not started, and
      // has no agent activity to wait for.
      expect(within(step).getByText(/^Created /)).toBeInTheDocument();
      expect(within(step).queryByText(/^Started /)).not.toBeInTheDocument();
      expect(
        within(step).queryByText(/Waiting for the tailoring agent/i),
      ).not.toBeInTheDocument();
      await user.click(within(step).getByRole("button", { name: /start tailoring/i }));

      await waitFor(() => expect(startRunMock).toHaveBeenCalledWith("run-1"));
      expect(await within(step).findByText(/Tailoring in progress/i)).toBeInTheDocument();
    });

    it("follows the run the server returns when another run of the job is already running", async () => {
      const user = userEvent.setup();
      const createdRun = {
        ...baseRun,
        id: "run-new",
        status: "created",
        started_at: null,
        created_at: "2026-05-22T14:00:00Z",
      };
      createRunMock.mockResolvedValue(createdRun);
      startRunMock.mockResolvedValue({ ...baseRun, id: "run-old" });

      renderJob("job-1");
      await screen.findByRole("heading", { level: 2, name: /senior engineer/i });
      await user.selectOptions(screen.getByLabelText(/master resume/i), "resume-1");
      await user.click(screen.getByRole("button", { name: /^generate automatically$/i }));

      await waitFor(() => expect(startRunMock).toHaveBeenCalledWith("run-new"));
      const step = screen.getByRole("region", { name: /step 3: generate a draft/i });
      // The newer run was not started, so the running one is what is shown.
      expect(await within(step).findByText(/Tailoring in progress/i)).toBeInTheDocument();
    });
  });
});
