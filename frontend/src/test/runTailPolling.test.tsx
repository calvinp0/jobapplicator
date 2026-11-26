import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";

const { getRunLogMock, getRunProgressMock } = vi.hoisted(() => ({
  getRunLogMock: vi.fn(),
  getRunProgressMock: vi.fn(),
}));

vi.mock("../api", () => ({
  getRunLog: getRunLogMock,
  getRunProgress: getRunProgressMock,
}));

import { useRunLogPolling, useRunProgressPolling } from "../pages/RunDetailPage";

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

const reply = (lines: string[]) => ({ run_id: "run-1", lines, truncated: false });

describe.each([
  ["useRunLogPolling", useRunLogPolling, getRunLogMock],
  ["useRunProgressPolling", useRunProgressPolling, getRunProgressMock],
])("%s", (_name, useHook, fetchMock) => {
  beforeEach(() => {
    vi.useFakeTimers();
    fetchMock.mockReset();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("never has two reads in flight, even when the first is slower than the interval", async () => {
    let inFlight = 0;
    let peak = 0;
    const release: Array<() => void> = [];
    fetchMock.mockImplementation(
      () =>
        new Promise((resolve) => {
          inFlight += 1;
          peak = Math.max(peak, inFlight);
          release.push(() => {
            inFlight -= 1;
            resolve(reply(["one"]));
          });
        }),
    );

    renderHook(() =>
      useHook({ runId: "run-1", active: true, intervalMs: 1000 }),
    );
    await advance(0);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // The first read has not answered after several intervals.
    await advance(5000);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    await act(async () => release.shift()!());
    await advance(1000);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(peak).toBe(1);
  });

  it("reads once for a run that is not active and does not poll it", async () => {
    fetchMock.mockResolvedValue(reply(["done"]));

    const { result } = renderHook(() =>
      useHook({ runId: "run-1", active: false, intervalMs: 1000 }),
    );
    await advance(10_000);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.current.lines).toEqual(["done"]);
  });

  it("reads once more when the run stops being active", async () => {
    fetchMock.mockResolvedValue(reply(["line"]));
    const { rerender } = renderHook(
      ({ active }) => useHook({ runId: "run-1", active, intervalMs: 1000 }),
      { initialProps: { active: true } },
    );
    await advance(0);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    rerender({ active: false });
    await advance(10_000);

    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
