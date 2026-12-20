import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const api = vi.hoisted(() => ({ getFitBatch: vi.fn(), scoreJobsInBatch: vi.fn(), stopFitBatch: vi.fn() }));
vi.mock("../api/companyRoles", () => api);

import type { FitBatchStatus } from "../api/companyRoles";
import { FitBatchBar } from "../components/jobs/FitBatchBar";

const idle = (unscored: number, stale: number): FitBatchStatus => ({
  running: false,
  current: null,
  queued: [],
  done: 0,
  failed: [],
  total: 0,
  started_at: null,
  finished_at: null,
  jobs: { unscored, stale, inputs_changed_at: "2026-12-19T00:00:00Z" },
});

describe("FitBatchBar", () => {
  beforeEach(() => Object.values(api).forEach((fn) => fn.mockReset()));

  it("stays hidden when every open job has a current score", async () => {
    api.getFitBatch.mockResolvedValue(idle(0, 0));
    const { container } = render(<FitBatchBar onProgress={() => {}} />);
    await vi.waitFor(() => expect(api.getFitBatch).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("offers to score unscored jobs and to re-score stale ones", async () => {
    api.getFitBatch.mockResolvedValue(idle(17, 3));
    api.scoreJobsInBatch.mockResolvedValue({
      ...idle(17, 3),
      running: true,
      total: 17,
      current: { kind: "job", id: "j1", title: "SRE · NVIDIA" },
    });
    const onProgress = vi.fn();
    render(<FitBatchBar onProgress={onProgress} />);

    expect(await screen.findByText(/17 open jobs have no fit score\. 3 scores are older/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Re-score 3" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Score 17 jobs" }));

    expect(api.scoreJobsInBatch).toHaveBeenCalledWith("unscored");
    expect(await screen.findByText(/Scoring 1 of 17: SRE · NVIDIA…/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop after this one" })).toBeInTheDocument();
    expect(onProgress).toHaveBeenCalled();
  });

  it("lists what could not be scored", async () => {
    api.getFitBatch.mockResolvedValue({
      ...idle(1, 0),
      done: 2,
      failed: [{ kind: "job", id: "j9", title: "Data Engineer · Acme", error: "The model timed out." }],
    });
    render(<FitBatchBar onProgress={() => {}} />);
    await userEvent.click(await screen.findByText("1 posting could not be scored"));
    expect(screen.getByText("Data Engineer · Acme: The model timed out.")).toBeInTheDocument();
  });
});
