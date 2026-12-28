import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ getRun: vi.fn(), listResumeVersions: vi.fn(), listRevisionFeedbacks: vi.fn() }));
vi.mock("../api", () => api);
import { NewerDraftNotice } from "../components/review/NewerDraftNotice";

const feedback = {
  source_resume_version_id: "v1",
  followup_claude_run_id: "r2",
  origin: "quality_gate",
  created_at: "2026-12-28T11:01:07",
};
const tick = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
const show = (onRun = vi.fn()) => {
  render(<MemoryRouter><NewerDraftNotice jobId="j1" versionId="v1" onRun={onRun} /></MemoryRouter>);
  return onRun;
};

beforeEach(() => {
  vi.useFakeTimers();
  api.listResumeVersions.mockResolvedValue([{ id: "v2", claude_run_id: "r2" }]);
});
afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

it("notices a correction that starts a moment later, and links it when ready", async () => {
  api.listRevisionFeedbacks.mockResolvedValueOnce([]).mockResolvedValue([feedback]);
  api.getRun.mockResolvedValueOnce({ id: "r2", status: "running" }).mockResolvedValue({ id: "r2", status: "imported" });
  const onRun = show();
  await tick(0);
  expect(screen.queryByRole("status")).toBeNull();
  await tick(5000);
  expect(screen.getByRole("status")).toHaveTextContent("still correcting this draft");
  expect(onRun).toHaveBeenCalledWith({ id: "r2", status: "running" });
  await tick(5000);
  expect(screen.getByRole("link", { name: "Open the newer version" })).toHaveAttribute("href", "/resume-versions/v2");
  const asked = api.getRun.mock.calls.length;
  await tick(60000);
  expect(api.getRun).toHaveBeenCalledTimes(asked);
});

it("stops looking when the draft has no correction", async () => {
  api.listRevisionFeedbacks.mockResolvedValue([{ ...feedback, source_resume_version_id: "other" }]);
  show();
  for (let i = 0; i < 12; i += 1) await tick(5000);
  expect(api.listRevisionFeedbacks).toHaveBeenCalledTimes(4);
  expect(screen.queryByRole("status")).toBeNull();
});

it("says when the correction failed", async () => {
  api.listRevisionFeedbacks.mockResolvedValue([feedback]);
  api.getRun.mockResolvedValue({ id: "r2", status: "failed" });
  show();
  await tick(0);
  expect(screen.getByRole("status")).toHaveTextContent("still the latest version");
});
