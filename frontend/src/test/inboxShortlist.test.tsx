import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

const api = vi.hoisted(() => ({
  getInboxShortlist: vi.fn(),
  scoreInboxNext: vi.fn(),
  getFitBatch: vi.fn(),
  stopFitBatch: vi.fn(),
  confirmCapture: vi.fn(),
  dismissCapture: vi.fn(),
}));
vi.mock("../api/inboxShortlist", () => api);
vi.mock("../api/companyRoles", () => api);
vi.mock("../api", async (original) => ({
  ...(await original<typeof import("../api")>()),
  confirmCapture: api.confirmCapture,
  dismissCapture: api.dismissCapture,
}));

import { InboxShortlist } from "../components/discover/InboxShortlist";

const idle = {
  running: false, current: null, queued: [], done: 0, failed: [], total: 0,
  started_at: null, finished_at: null, jobs: { unscored: 0, stale: 0, inputs_changed_at: null },
};
const posting = { id: "c1", title: "Python Engineer", company: "Example", location: "Haifa", url: "https://example.com/1" };
const list = {
  waiting: 4, to_score: 30, next_batch: 20, scored: 2, skipped: 1,
  best: [{
    ...posting,
    fit: {
      score: 81, verdict: "strong", dealbreakers_hit: [], matched_requirements: [],
      missing_requirements: [{ requirement: "AWS experience", importance: "required", skill: "aws" }],
      reasons: ["Python matches."], scored_at: "2026-12-22T10:00:00Z", meta: {},
    },
  }],
  set_aside: [{ ...posting, id: "c2", title: "Account Executive", reason: "sales" }],
};

const setCaptures = vi.fn();
const show = () =>
  render(<MemoryRouter><InboxShortlist waiting={4} setCaptures={setCaptures} /></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  api.getInboxShortlist.mockResolvedValue(list);
  api.getFitBatch.mockResolvedValue(idle);
});

describe("InboxShortlist", () => {
  it("shows the best postings with their gaps, and what was set aside", async () => {
    show();
    const row = (await screen.findByRole("link", { name: "Python Engineer" })).closest("li")!;
    expect(within(row).getByText("Missing required: aws")).toBeInTheDocument();
    expect(within(row).getByLabelText("Fit 81 of 100")).toBeInTheDocument();
    expect(screen.getByText(/4 postings waiting · 2 scored \(1 not worth applying to\)/)).toBeInTheDocument();
    expect(screen.getByText("Set aside by title (1)")).toBeInTheDocument();
  });

  it("scores the next batch and follows it", async () => {
    api.scoreInboxNext.mockResolvedValue({
      ...idle, running: true, total: 20, current: { kind: "capture", id: "c3", title: "SRE · Example" },
    });
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Score the next 20" }));
    expect(await screen.findByText(/Scoring 1 of 20: SRE · Example/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop after this one" })).toBeInTheDocument();
  });

  it("adds a posting to Jobs and drops it from both lists", async () => {
    api.confirmCapture.mockResolvedValue({ id: "j1" });
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Add Python Engineer at Example to Jobs" }));
    expect(api.confirmCapture).toHaveBeenCalledWith("c1");
    expect(await screen.findByRole("link", { name: "Open job" })).toHaveAttribute("href", "/jobs/j1");
    expect(screen.queryByRole("link", { name: "Python Engineer" })).toBeNull();
    const update = setCaptures.mock.calls[0][0];
    expect(update([{ id: "c1" }, { id: "c2" }])).toEqual([{ id: "c2" }]);
  });

  it("keeps the posting and says why when a dismiss fails", async () => {
    api.dismissCapture.mockRejectedValue(new Error("offline"));
    show();
    await userEvent.click(await screen.findByRole("button", { name: /Dismiss Python Engineer/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("offline");
    expect(screen.getByRole("link", { name: "Python Engineer" })).toBeInTheDocument();
    await waitFor(() => expect(setCaptures).not.toHaveBeenCalled());
  });
});
