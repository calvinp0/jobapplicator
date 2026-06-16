import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const {
  getJobMock,
  listMasterResumesMock,
  listEvidenceBanksMock,
  listEvidenceSourcesMock,
  listResumeVersionsMock,
  listRunsMock,
  listApplicationsMock,
  listRevisionFeedbacksMock,
  createRunMock,
  invokeRunMock,
  getJobEvidenceSelectionMock,
  setJobEvidenceSelectionMock,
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
    listResumeVersionsMock: vi.fn(),
    listRunsMock: vi.fn(),
    listApplicationsMock: vi.fn(),
    listRevisionFeedbacksMock: vi.fn(),
    createRunMock: vi.fn(),
    invokeRunMock: vi.fn(),
    getJobEvidenceSelectionMock: vi.fn(),
    setJobEvidenceSelectionMock: vi.fn(),
    ApiErrorMock,
  };
});

vi.mock("../api", () => ({
  getJob: getJobMock,
  listMasterResumes: listMasterResumesMock,
  listEvidenceBanks: listEvidenceBanksMock,
  listEvidenceSources: listEvidenceSourcesMock,
  listResumeVersions: listResumeVersionsMock,
  listRuns: listRunsMock,
  listApplications: listApplicationsMock,
  listRevisionFeedbacks: listRevisionFeedbacksMock,
  createRun: createRunMock,
  invokeRun: invokeRunMock,
  getJobEvidenceSelection: getJobEvidenceSelectionMock,
  setJobEvidenceSelection: setJobEvidenceSelectionMock,
  getRun: vi.fn(() => new Promise(() => {})),
  importRun: vi.fn(() => new Promise(() => {})),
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
  description_text: "Build great things.",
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

const sourceA = {
  id: "bank-1",
  name: "Backend evidence",
  source_type: "evidence_bank" as const,
  source_format: "md",
  source: "database" as const,
  source_path: null,
  updated_at: "2026-05-22T10:00:00Z",
  is_demo: false,
};

const sourceB = {
  id: "fs:qchem",
  name: "Quantum chemistry notes",
  source_type: "project_note" as const,
  source_format: "md",
  source: "filesystem" as const,
  source_path: "candidate_context/project_notes/qchem.md",
  updated_at: "2026-05-22T10:00:00Z",
  is_demo: false,
};

const newRun = {
  id: "run-1",
  job_id: "job-1",
  master_resume_id: "resume-1",
  evidence_bank_id: null,
  run_dir: "runs/run-1",
  status: "created",
  prompt_hash: null,
  input_hash: null,
  output_hash: null,
  created_at: "2026-05-22T12:00:00Z",
  started_at: null,
  completed_at: null,
  error_message: null,
};

describe("Evidence selection persistence", () => {
  beforeEach(() => {
    getJobMock.mockResolvedValue(job);
    listMasterResumesMock.mockResolvedValue([resume]);
    listEvidenceBanksMock.mockResolvedValue([]);
    listEvidenceSourcesMock.mockResolvedValue([sourceA, sourceB]);
    listResumeVersionsMock.mockResolvedValue([]);
    listRunsMock.mockResolvedValue([]);
    listApplicationsMock.mockResolvedValue([]);
    listRevisionFeedbacksMock.mockResolvedValue([]);
    setJobEvidenceSelectionMock.mockResolvedValue({ evidence_source_ids: [] });
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("restores previously saved evidence sources on page load", async () => {
    getJobEvidenceSelectionMock.mockResolvedValue({
      evidence_source_ids: ["bank-1"],
    });

    renderJob("job-1");

    // Wait for the evidence source checkboxes to render.
    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", { name: /backend evidence/i }),
      ).toBeInTheDocument(),
    );

    // The stored selection should be ticked.
    expect(
      screen.getByRole("checkbox", { name: /backend evidence/i }),
    ).toBeChecked();

    // The other source was not in the stored selection.
    expect(
      screen.getByRole("checkbox", { name: /quantum chemistry/i }),
    ).not.toBeChecked();
  });

  it("persists the updated selection when toggling a checkbox", async () => {
    const user = userEvent.setup();
    getJobEvidenceSelectionMock.mockResolvedValue({
      evidence_source_ids: [],
    });
    setJobEvidenceSelectionMock.mockResolvedValue({
      evidence_source_ids: ["bank-1"],
    });

    renderJob("job-1");

    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", { name: /backend evidence/i }),
      ).toBeInTheDocument(),
    );

    await user.click(
      screen.getByRole("checkbox", { name: /backend evidence/i }),
    );

    await waitFor(() =>
      expect(setJobEvidenceSelectionMock).toHaveBeenCalledWith("job-1", [
        "bank-1",
      ]),
    );
  });

  it("leaves evidence sources ticked after generating a draft", async () => {
    const user = userEvent.setup();
    getJobEvidenceSelectionMock.mockResolvedValue({
      evidence_source_ids: ["bank-1"],
    });
    createRunMock.mockResolvedValue(newRun);
    invokeRunMock.mockResolvedValue({ ...newRun, status: "running" });

    renderJob("job-1");

    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", { name: /backend evidence/i }),
      ).toBeChecked(),
    );

    await user.selectOptions(
      screen.getByLabelText(/master resume/i),
      "resume-1",
    );
    await user.click(
      screen.getByRole("button", { name: /^generate automatically$/i }),
    );

    await waitFor(() => expect(createRunMock).toHaveBeenCalledTimes(1));

    // The checkbox must still be ticked after generation completes.
    expect(
      screen.getByRole("checkbox", { name: /backend evidence/i }),
    ).toBeChecked();
  });

  it("does not crash when a stored id no longer resolves to an available source", async () => {
    // "stale-id" is stored but not in the current evidence source list.
    getJobEvidenceSelectionMock.mockResolvedValue({
      evidence_source_ids: ["stale-id", "bank-1"],
    });

    renderJob("job-1");

    // Page renders normally — no crash.
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /senior engineer/i }),
      ).toBeInTheDocument(),
    );

    // The available source whose id is in the stored selection is ticked.
    expect(
      screen.getByRole("checkbox", { name: /backend evidence/i }),
    ).toBeChecked();

    // No checkbox is rendered for the stale id (no UI element for it).
    expect(
      screen.getAllByRole("checkbox").filter((cb) =>
        (cb as HTMLInputElement).value === "stale-id",
      ),
    ).toHaveLength(0);
  });

  it("does not crash the page when getJobEvidenceSelection is unavailable", async () => {
    // Simulate an older test environment where the function is not in the mock.
    // The module mock doesn't include getJobEvidenceSelection here; the
    // page's defensive try/catch must handle the missing export gracefully.
    // We simulate this by making the mock throw synchronously.
    getJobEvidenceSelectionMock.mockImplementation(() => {
      throw new Error("not available");
    });

    renderJob("job-1");

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /senior engineer/i }),
      ).toBeInTheDocument(),
    );

    // All checkboxes render unchecked (empty fallback selection).
    expect(
      screen.getByRole("checkbox", { name: /backend evidence/i }),
    ).not.toBeChecked();
  });

  it("does not break the UI when the persist call fails", async () => {
    const user = userEvent.setup();
    getJobEvidenceSelectionMock.mockResolvedValue({
      evidence_source_ids: [],
    });
    setJobEvidenceSelectionMock.mockRejectedValue(new Error("network error"));

    renderJob("job-1");

    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", { name: /backend evidence/i }),
      ).toBeInTheDocument(),
    );

    // Click the checkbox — persist fails but the checkbox still toggles.
    await user.click(
      screen.getByRole("checkbox", { name: /backend evidence/i }),
    );

    expect(
      screen.getByRole("checkbox", { name: /backend evidence/i }),
    ).toBeChecked();

    // The heading is still present — no crash.
    expect(
      screen.getByRole("heading", { level: 2, name: /senior engineer/i }),
    ).toBeInTheDocument();
  });
});
