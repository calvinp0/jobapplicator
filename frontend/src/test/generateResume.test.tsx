import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const {
  getJobMock,
  listMasterResumesMock,
  listEvidenceBanksMock,
  listEvidenceSourcesMock,
  createRunMock,
  getRunMock,
  listCapturesMock,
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
    listMasterResumesMock: vi.fn(),
    listEvidenceBanksMock: vi.fn(),
    listEvidenceSourcesMock: vi.fn(),
    createRunMock: vi.fn(),
    getRunMock: vi.fn(),
    listCapturesMock: vi.fn(),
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
  listMasterResumes: listMasterResumesMock,
  listEvidenceBanks: listEvidenceBanksMock,
  listEvidenceSources: listEvidenceSourcesMock,
  createRun: createRunMock,
  getRun: getRunMock,
  listCaptures: listCapturesMock,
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
import { RunDetailPage } from "../pages/RunDetailPage";

function renderJob(jobId: string) {
  return render(
    <MemoryRouter initialEntries={[`/jobs/${jobId}`]}>
      <Routes>
        <Route path="/jobs/:jobId" element={<JobDetailPage />} />
        <Route path="/runs/:runId" element={<RunDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const job = {
  id: "job-1",
  source_platform: "linkedin",
  external_url: "https://www.linkedin.com/jobs/view/1",
  external_job_id: null,
  company: "Acme Corp",
  title: "Senior Engineer",
  location: "Remote",
  description_text: "Build cool things.",
  application_method: "easy_apply",
  created_from_capture_id: null,
  created_at: "2026-05-22T12:01:00Z",
  updated_at: "2026-05-22T12:01:00Z",
};

const resume = {
  id: "resume-1",
  name: "Calvin – Generalist",
  source_path: null,
  content_markdown: "# Calvin",
  created_at: "2026-05-22T10:00:00Z",
  updated_at: "2026-05-22T10:00:00Z",
};

const evidenceBank = {
  id: "bank-1",
  name: "Backend evidence",
  source_path: null,
  content_markdown: "# Evidence",
  created_at: "2026-05-22T10:00:00Z",
  updated_at: "2026-05-22T10:00:00Z",
};

const evidenceSourceBank = {
  id: "bank-1",
  name: "Backend evidence",
  source_type: "evidence_bank" as const,
  source_format: "md",
  source: "database" as const,
  source_path: null,
  updated_at: "2026-05-22T10:00:00Z",
  is_demo: false,
};

const evidenceSourceDocx = {
  id: "fs:qchemresume",
  name: "Quantum chemistry resume.docx",
  source_type: "resume_variant" as const,
  source_format: "docx",
  source: "filesystem" as const,
  source_path: "candidate_context/resume_variants/qchem.docx",
  updated_at: "2026-05-22T10:00:00Z",
  is_demo: false,
};

const evidenceSourceProjectNote = {
  id: "fs:arcnote",
  name: "ARC project notes.md",
  source_type: "project_note" as const,
  source_format: "md",
  source: "filesystem" as const,
  source_path: "candidate_context/project_notes/arc.md",
  updated_at: "2026-05-22T10:00:00Z",
  is_demo: false,
};

const newRun = {
  id: "run-1",
  job_id: "job-1",
  master_resume_id: "resume-1",
  evidence_bank_id: "bank-1",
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

const invokedRun = { ...newRun, status: "running" };

describe("JobDetailPage generate draft flow", () => {
  beforeEach(() => {
    getJobMock.mockResolvedValue(job);
    listMasterResumesMock.mockResolvedValue([resume]);
    listEvidenceBanksMock.mockResolvedValue([evidenceBank]);
    listEvidenceSourcesMock.mockResolvedValue([
      evidenceSourceDocx,
      evidenceSourceProjectNote,
      evidenceSourceBank,
    ]);
    getRunMock.mockResolvedValue(invokedRun);
    listCapturesMock.mockResolvedValue([]);
    listResumeVersionsMock.mockResolvedValue([]);
    listRunsMock.mockResolvedValue([]);
    listApplicationsMock.mockResolvedValue([]);
    listRevisionFeedbacksMock.mockResolvedValue([]);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("creates and starts a run in one click and stays on the Job page with live progress", async () => {
    const user = userEvent.setup();
    createRunMock.mockResolvedValue(newRun);
    startRunMock.mockResolvedValue(invokedRun);
    // Stall getRun so the polling tick does not race the assertions.
    getRunMock.mockReturnValue(new Promise(() => {}));

    renderJob("job-1");

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /senior engineer/i }),
      ).toBeInTheDocument(),
    );

    await user.click(
      screen.getByRole("button", { name: /^generate automatically$/i }),
    );

    await waitFor(() =>
      expect(createRunMock).toHaveBeenCalledWith({ job_id: "job-1" }),
    );
    await waitFor(() =>
      expect(startRunMock).toHaveBeenCalledWith("run-1"),
    );
    // The server runs and imports the draft; the browser does neither.
    expect(importRunMock).not.toHaveBeenCalled();
    // The user stays on the Job page — the live workspace shows progress
    // inline rather than redirecting to the run detail page.
    expect(
      screen.getByRole("heading", { level: 2, name: /senior engineer/i }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", {
        level: 2,
        name: /resume tailoring run/i,
      }),
    ).not.toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByText(/tailoring in progress/i),
      ).toBeInTheDocument(),
    );
  });

  it("sends the writing brief with the run, and keeps it for the job", async () => {
    const user = userEvent.setup();
    createRunMock.mockResolvedValue(newRun);
    startRunMock.mockResolvedValue(invokedRun);
    getRunMock.mockReturnValue(new Promise(() => {}));
    localStorage.removeItem("jobapply.brief.job-1");

    const { unmount } = renderJob("job-1");
    await screen.findByRole("heading", { level: 2, name: /senior engineer/i });

    const brief = screen.getByRole("group", { name: "Writing brief" });
    await user.click(screen.getByRole("radio", { name: "Warm" }));
    await user.type(screen.getByLabelText("Language"), "Hebrew");
    await user.type(
      screen.getByLabelText("Anything to stress or leave out?"),
      "Lead with the platform work.",
    );
    await user.click(screen.getByRole("radio", { name: "Two pages" }));
    expect(brief).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^generate automatically$/i }));
    await waitFor(() =>
      expect(createRunMock).toHaveBeenCalledWith({
        job_id: "job-1",
        writing_brief: {
          tone: "warm",
          language: "Hebrew",
          notes: "Lead with the platform work.",
          pages: 2,
        },
      }),
    );

    // A reload keeps the brief for this job.
    unmount();
    renderJob("job-1");
    expect(await screen.findByRole("radio", { name: "Warm" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    localStorage.removeItem("jobapply.brief.job-1");
  });

  it("sends no resume or evidence ids and never loads the evidence sources", async () => {
    const user = userEvent.setup();
    createRunMock.mockResolvedValue(newRun);
    startRunMock.mockResolvedValue(invokedRun);
    getRunMock.mockReturnValue(new Promise(() => {}));

    renderJob("job-1");

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /senior engineer/i }),
      ).toBeInTheDocument(),
    );
    // The backend has evidence sources, but the page offers none of them.
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByText(/quantum chemistry/i)).not.toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: /^generate automatically$/i }),
    );

    await waitFor(() => expect(createRunMock).toHaveBeenCalledTimes(1));
    const payload = createRunMock.mock.calls[0][0];
    expect(payload).toEqual({ job_id: "job-1" });
    expect(payload).not.toHaveProperty("master_resume_id");
    expect(payload).not.toHaveProperty("evidence_bank_id");
    expect(payload).not.toHaveProperty("evidence_source_ids");
    expect(listEvidenceSourcesMock).not.toHaveBeenCalled();
  });
});
