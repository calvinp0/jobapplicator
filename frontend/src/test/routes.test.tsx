import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

vi.mock("../api", async () => {
  const actual = await vi.importActual<typeof import("../api")>("../api");
  return {
    ...actual,
    listCaptures: vi.fn().mockResolvedValue([]),
    listDiscoverySources: vi.fn().mockResolvedValue([]),
    getDiscoveryFilters: vi.fn().mockResolvedValue({
      include_keywords: [],
      exclude_keywords: [],
      locations: [],
      remote_ok: true,
      max_new_per_run: 50,
    }),
    getActivity: vi.fn().mockResolvedValue({
      summary: {
        running_count: 0,
        attention_count: 0,
        pending_capture_count: 0,
      },
      items: [],
    }),
    listJobs: vi.fn().mockResolvedValue([]),
    listMasterResumes: vi.fn().mockResolvedValue([]),
    listEvidenceSources: vi.fn().mockResolvedValue([]),
    listRuns: vi.fn().mockResolvedValue([]),
    listApplications: vi.fn().mockResolvedValue([]),
    listResumeVersions: vi.fn().mockResolvedValue([]),
  };
});

import { App } from "../App";

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

describe("route smoke tests", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders / with the dashboard home page", async () => {
    renderAt("/");
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /application cockpit/i }),
      ).toBeInTheDocument(),
    );
    expect(
      screen.getByRole("heading", { level: 3, name: /active jobs/i }),
    ).toBeInTheDocument();
  });

  it("renders /captures with empty pending list", async () => {
    renderAt("/captures");
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /pending captures/i }),
      ).toBeInTheDocument(),
    );
    expect(screen.getByText(/no pending captures/i)).toBeInTheDocument();
  });

  it("renders /discover with the add-a-company-board empty state", async () => {
    renderAt("/discover");
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: "Discover" }),
      ).toBeInTheDocument(),
    );
    expect(await screen.findByText(/no company boards yet/i)).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 3, name: "Watched boards" }),
    ).toBeInTheDocument();
  });

  it("renders /jobs with empty list", async () => {
    renderAt("/jobs");
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /^jobs$/i }),
      ).toBeInTheDocument(),
    );
    expect(screen.getByText(/no confirmed jobs yet/i)).toBeInTheDocument();
  });

  it("renders /applications with empty list", async () => {
    renderAt("/applications");
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: "Applications" }),
      ).toBeInTheDocument(),
    );
    expect(screen.getByText(/no applications yet/i)).toBeInTheDocument();
  });

  it("renders /settings with the master resume and evidence source sections", async () => {
    renderAt("/settings");
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 2, name: /^settings$/i }),
      ).toBeInTheDocument(),
    );
    expect(
      screen.getByRole("heading", { level: 3, name: /master resumes/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 3, name: /evidence sources/i }),
    ).toBeInTheDocument();
  });
});
