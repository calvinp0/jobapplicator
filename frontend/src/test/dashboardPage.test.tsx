import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const {
  listJobsMock,
  listApplicationsMock,
  listRunsMock,
  listResumeVersionsMock,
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
    listJobsMock: vi.fn(),
    listApplicationsMock: vi.fn(),
    listRunsMock: vi.fn(),
    listResumeVersionsMock: vi.fn(),
    ApiErrorMock,
  };
});

vi.mock("../api", () => ({
  // Phase 4 section: nothing coming up.
  listUpcoming: () => Promise.resolve([]),
  listJobs: listJobsMock,
  listApplications: listApplicationsMock,
  listRuns: listRunsMock,
  listResumeVersions: listResumeVersionsMock,
  getApplicationInsights: () =>
    Promise.resolve({
      days: 30,
      funnel: { sent: 0, heard: 0, interview: 0, offer: 0, no_reply: 0, rejected: 0, withdrawn: 0 },
      weeks: [],
    }),
  ApiError: ApiErrorMock,
}));

import { DashboardPage } from "../pages/DashboardPage";

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <Routes>
        <Route path="/" element={<DashboardPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const jobs = [
  {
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
  },
];

const runs = [
  {
    id: "run-1",
    job_id: "job-1",
    master_resume_id: "mr-1",
    evidence_bank_id: null,
    run_dir: "/tmp/run-1",
    status: "running",
    prompt_hash: null,
    input_hash: null,
    output_hash: null,
    created_at: "2026-05-22T11:00:00Z",
    started_at: "2026-05-22T11:00:01Z",
    completed_at: null,
    error_message: null,
  },
];

const applications = [
  {
    id: "app-1",
    job_id: "job-1",
    resume_version_id: "version-1",
    status: "submitted",
    submitted_at: "2026-05-22T12:00:00Z",
    created_at: "2026-05-22T11:30:00Z",
    updated_at: "2026-05-22T12:00:00Z",
  },
];

describe("DashboardPage", () => {
  beforeEach(() => {
    listJobsMock.mockResolvedValue(jobs);
    listApplicationsMock.mockResolvedValue(applications);
    listRunsMock.mockResolvedValue(runs);
    listResumeVersionsMock.mockResolvedValue([]);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows the loading state before fetches resolve", () => {
    listJobsMock.mockReturnValue(new Promise(() => {}));
    listApplicationsMock.mockReturnValue(new Promise(() => {}));
    listRunsMock.mockReturnValue(new Promise(() => {}));
    listResumeVersionsMock.mockReturnValue(new Promise(() => {}));

    renderPage();

    expect(screen.getByText(/loading dashboard/i)).toBeInTheDocument();
  });

  it("renders sections, summary counts, and links when data is populated", async () => {
    // job-1 has a submitted application, so no active jobs.
    // Add a second job that is still active.
    listJobsMock.mockResolvedValue([
      ...jobs,
      {
        id: "job-2",
        source_platform: "linkedin",
        external_url: null,
        external_job_id: null,
        company: "Beta Inc",
        title: "Platform Lead",
        location: null,
        description_text: "",
        application_method: null,
        created_from_capture_id: null,
        created_at: "2026-05-22T09:00:00Z",
        updated_at: "2026-05-22T09:00:00Z",
      },
    ]);

    renderPage();

    await waitFor(() =>
      expect(
        screen.getByText(/^application cockpit$/i),
      ).toBeInTheDocument(),
    );

    expect(
      screen.getByText(/1 active jobs · 1 in-flight runs · 1 applications submitted/i),
    ).toBeInTheDocument();

    const links = screen.getAllByRole("link");
    const jobLink = links.find(
      (l) => l.getAttribute("href") === "/jobs/job-2",
    );
    expect(jobLink).toBeDefined();
    expect(screen.getAllByText(/platform lead/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/beta inc/i).length).toBeGreaterThan(0);
    // Captured job renders the compact status, not the old long pill label.
    expect(screen.getByText("Captured")).toBeInTheDocument();

    const runLink = links.find(
      (l) => l.getAttribute("href") === "/runs/run-1",
    );
    expect(runLink).toBeDefined();
    const appLink = links.find(
      (l) => l.getAttribute("href") === "/applications/app-1",
    );
    expect(appLink).toBeDefined();

    expect(screen.getByText(/drafts approved/i)).toBeInTheDocument();
    expect(screen.queryByText(/resumes ready/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/ready to apply/i)).not.toBeInTheDocument();
    expect(screen.getAllByText(/tailoring in progress/i).length).toBeGreaterThan(0);
  });

  it("renders an Approved status with a Continue application primary action for jobs with an approved draft", async () => {
    listJobsMock.mockResolvedValue([
      {
        id: "job-3",
        source_platform: "linkedin",
        external_url: null,
        external_job_id: null,
        company: "Gamma Co",
        title: "Staff Engineer",
        location: null,
        description_text: "",
        application_method: null,
        created_from_capture_id: null,
        created_at: "2026-05-22T08:00:00Z",
        updated_at: "2026-05-22T08:00:00Z",
      },
    ]);
    listApplicationsMock.mockResolvedValue([]);
    listRunsMock.mockResolvedValue([]);
    listResumeVersionsMock.mockResolvedValue([
      {
        id: "v-3",
        job_id: "job-3",
        master_resume_id: "mr-1",
        claude_run_id: null,
        version_number: 1,
        content_markdown: null,
        docx_path: null,
        pdf_path: null,
        content_hash: null,
        prompt_hash: null,
        source: "claude",
        approved_at: "2026-05-22T09:00:00Z",
        created_at: "2026-05-22T08:30:00Z",
      },
    ]);

    renderPage();

    await waitFor(() =>
      expect(
        screen.getByText(/^application cockpit$/i),
      ).toBeInTheDocument(),
    );

    expect(screen.getByText("Approved")).toBeInTheDocument();
    const continueLinks = screen
      .getAllByRole("link")
      .filter((l) => /continue application/i.test(l.textContent ?? ""));
    expect(continueLinks.length).toBe(1);
  });

  it("renders empty-state messages for every section when there is no data", async () => {
    listJobsMock.mockResolvedValue([]);
    listApplicationsMock.mockResolvedValue([]);
    listRunsMock.mockResolvedValue([]);
    listResumeVersionsMock.mockResolvedValue([]);

    renderPage();

    await waitFor(() =>
      expect(
        screen.getByText(/^application cockpit$/i),
      ).toBeInTheDocument(),
    );

    expect(
      screen.getByText(/no active applications yet/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/no runs in progress/i)).toBeInTheDocument();
    expect(screen.getByText(/no applications yet/i)).toBeInTheDocument();
  });

  it("renders an error message when one fetch rejects", async () => {
    listRunsMock.mockRejectedValue(
      new ApiErrorMock("backend exploded", 500, null),
    );

    renderPage();

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(/backend exploded/i),
    );
  });

  it("shows the correct local time for a tz-less in-flight run created_at timestamp", async () => {
    // Tz-less backend timestamp — JS new Date() would treat this as local time without the fix.
    // With the fix (parseTimestamp appends Z) it is correctly parsed as UTC.
    const tzlessTs = "2026-05-22T11:00:01";
    listRunsMock.mockResolvedValue([
      {
        ...runs[0],
        created_at: tzlessTs,
        started_at: tzlessTs,
      },
    ]);

    renderPage();

    await waitFor(() =>
      expect(
        screen.getByText(/^application cockpit$/i),
      ).toBeInTheDocument(),
    );

    // The fix parses as UTC (appends Z), so the displayed time must match Date("...Z").toLocaleString().
    // In a non-UTC timezone, new Date("...") (no Z) differs from new Date("...Z"), proving the fix matters.
    const expectedTime = new Date(`${tzlessTs}Z`).toLocaleString();
    expect(document.body.textContent).toContain(expectedTime);
  });

  it("shows 'just now' for a tz-less activity run created_at that is moments old", async () => {
    // Produce a tz-less string that represents 2026-05-22T14:00:00 UTC.
    const tzlessCreatedAt = "2026-05-22T14:00:00";
    // Spy on Date.now() to return 10 seconds after that UTC instant.
    // Using spyOn (not useFakeTimers) so waitFor's setTimeout still works.
    const frozenNow = new Date("2026-05-22T14:00:10Z").getTime();
    const nowSpy = vi.spyOn(Date, "now").mockReturnValue(frozenNow);

    listRunsMock.mockResolvedValue([
      {
        ...runs[0],
        // tz-less created_at — without the fix JS treats it as local time;
        // in a non-UTC timezone the diff is off by the UTC offset → "Nh ago" instead of "just now".
        created_at: tzlessCreatedAt,
        started_at: tzlessCreatedAt,
      },
    ]);

    renderPage();

    await waitFor(() =>
      expect(
        screen.getByText(/^application cockpit$/i),
      ).toBeInTheDocument(),
    );

    // Recent activity for the tailoring run must show "just now", not "Nh ago".
    expect(screen.getAllByText("just now").length).toBeGreaterThan(0);

    nowSpy.mockRestore();
  });
});
