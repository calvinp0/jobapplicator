import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

const apps = [
  { id: "a1", job_id: "j1", timeline_stage: "draft" },
  { id: "a2", job_id: "j2", timeline_stage: "sent" },
  { id: "a3", job_id: "j3", timeline_stage: "confirmation_received" },
  { id: "a4", job_id: "j4", timeline_stage: "rejected" },
  { id: "a5", job_id: "j5", timeline_stage: "withdrawn" },
];
const jobs = [
  { id: "j1", company: "Acme Labs", title: "ML Engineer", location: "Remote" },
  { id: "j2", company: "Borealis", title: "Data Scientist", location: null },
];

vi.mock("../api", () => ({
  listCaptures: vi.fn().mockResolvedValue([]),
  listApplications: vi.fn(() => Promise.resolve(apps)),
  listJobs: vi.fn(() => Promise.resolve(jobs)),
  getActivity: vi.fn().mockResolvedValue({
    summary: { running_count: 0, attention_count: 0, pending_capture_count: 0 },
    items: [],
  }),
}));

import { Layout } from "../layout/Layout";
import { listApplications } from "../api";
import { DATA_CHANGED_EVENT } from "../api/client";
import { act } from "@testing-library/react";
import { countByStageBucket } from "../lib/applicationStages";

function Where() {
  const location = useLocation();
  return <p data-testid="where">{location.pathname + location.search}</p>;
}

function renderShell(path = "/") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route element={<Layout />}>
          <Route path="*" element={<Where />} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
});

describe("stage buckets", () => {
  it("groups server timeline stages into sidebar buckets", () => {
    expect(countByStageBucket(apps)).toEqual({
      draft: 1,
      sent: 2,
      heard: 0,
      interview: 0,
      offer: 0,
      closed: 2,
    });
  });
});

describe("sidebar stage counts", () => {
  it("lists each stage with its count and links to the filtered list", async () => {
    renderShell();
    const stages = await screen.findByRole("list", {
      name: /applications by stage/i,
    });
    const sent = within(stages).getByRole("link", { name: /sent/i });
    expect(sent).toHaveTextContent("2");
    expect(sent).toHaveAttribute("href", "/applications?stage=sent");
    expect(within(stages).getByRole("link", { name: /closed/i })).toHaveTextContent("2");
  });

  it("marks the stage being viewed", async () => {
    renderShell("/applications?stage=closed");
    const stages = await screen.findByRole("list", {
      name: /applications by stage/i,
    });
    expect(
      within(stages).getByRole("link", { name: /closed/i }),
    ).toHaveAttribute("aria-current", "page");
  });
});

describe("sidebar refresh", () => {
  it("refetches stage counts after a write through the API client", async () => {
    renderShell();
    await screen.findByRole("list", { name: /applications by stage/i });
    const before = vi.mocked(listApplications).mock.calls.length;
    act(() => {
      window.dispatchEvent(new Event(DATA_CHANGED_EVENT));
    });
    await vi.waitFor(() =>
      expect(vi.mocked(listApplications).mock.calls.length).toBeGreaterThan(before),
    );
  });

  it("names every rail link even when its label is hidden", () => {
    renderShell();
    const nav = screen.getByRole("navigation", { name: /primary/i });
    for (const link of within(nav).getAllByRole("link")) {
      expect(link).toHaveAttribute("title");
    }
  });
});

describe("jump-to palette", () => {
  it("opens with Ctrl+K and jumps to a job by company name", async () => {
    const user = userEvent.setup();
    renderShell();
    await user.keyboard("{Control>}k{/Control}");
    const dialog = screen.getByRole("dialog", { name: /^find/i });
    await user.type(within(dialog).getByRole("combobox"), "acme");
    // The job and its application both match; jobs are listed first.
    const options = await within(dialog).findAllByRole("option", {
      name: /acme labs · ml engineer/i,
    });
    expect(options).toHaveLength(2);
    expect(options[0]).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByTestId("where")).toHaveTextContent("/jobs/j1");
  });

  it("closes on Escape", async () => {
    const user = userEvent.setup();
    renderShell();
    await user.click(screen.getByRole("button", { name: /^find/i }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("says so when nothing matches", async () => {
    const user = userEvent.setup();
    renderShell();
    await user.click(screen.getByRole("button", { name: /^find/i }));
    await user.type(screen.getByRole("combobox"), "zzzz");
    expect(screen.getByText(/nothing matches/i)).toBeInTheDocument();
  });
});

describe("theme and rail controls", () => {
  it("cycles system → light → dark and writes data-theme", async () => {
    const user = userEvent.setup();
    renderShell();
    const toggle = screen.getByRole("button", { name: /switch theme/i });
    expect(toggle).toHaveAccessibleName(/system theme/i);
    await user.click(toggle);
    expect(document.documentElement.dataset.theme).toBe("light");
    await user.click(toggle);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(window.localStorage.getItem("jobapply.theme")).toBe("dark");
  });

  it("collapses the rail and remembers it", async () => {
    const user = userEvent.setup();
    const { unmount } = renderShell();
    await user.click(screen.getByRole("button", { name: /collapse sidebar/i }));
    expect(document.querySelector(".sidebar")).toHaveClass("sidebar-collapsed");
    unmount();
    renderShell();
    expect(document.querySelector(".sidebar")).toHaveClass("sidebar-collapsed");
    expect(
      screen.getByRole("button", { name: /expand sidebar/i }),
    ).toBeInTheDocument();
  });
});
