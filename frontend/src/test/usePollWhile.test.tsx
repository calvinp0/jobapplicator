import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";

import { usePollWhile } from "../components/jobs";

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe("usePollWhile", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("does not tick while inactive", async () => {
    const tick = vi.fn().mockResolvedValue(undefined);
    renderHook(() => usePollWhile({ active: false, intervalMs: 1000, tick }));

    await advance(10_000);

    expect(tick).not.toHaveBeenCalled();
  });

  it("ticks once per interval while active and stops when it turns inactive", async () => {
    const tick = vi.fn().mockResolvedValue(undefined);
    const { rerender } = renderHook(
      ({ active }) => usePollWhile({ active, intervalMs: 1000, tick }),
      { initialProps: { active: true } },
    );

    await advance(1000);
    expect(tick).toHaveBeenCalledTimes(1);
    await advance(2000);
    expect(tick).toHaveBeenCalledTimes(3);

    rerender({ active: false });
    await advance(10_000);
    expect(tick).toHaveBeenCalledTimes(3);
  });

  it("never starts a tick while the previous one is still pending", async () => {
    let release!: () => void;
    const tick = vi
      .fn()
      .mockImplementationOnce(
        () => new Promise<void>((resolve) => (release = resolve)),
      )
      .mockResolvedValue(undefined);
    renderHook(() => usePollWhile({ active: true, intervalMs: 1000, tick }));

    await advance(1000);
    expect(tick).toHaveBeenCalledTimes(1);
    await advance(10_000);
    expect(tick).toHaveBeenCalledTimes(1);

    await act(async () => release());
    await advance(1000);
    expect(tick).toHaveBeenCalledTimes(2);
  });

  it("keeps polling after a tick fails", async () => {
    const tick = vi
      .fn()
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValue(undefined);
    renderHook(() => usePollWhile({ active: true, intervalMs: 1000, tick }));

    await advance(1000);
    await advance(1000);

    expect(tick).toHaveBeenCalledTimes(2);
  });

  it("stops on unmount, even with a tick still pending", async () => {
    let release!: () => void;
    const tick = vi.fn(
      () => new Promise<void>((resolve) => (release = resolve)),
    );
    const { unmount } = renderHook(() =>
      usePollWhile({ active: true, intervalMs: 1000, tick }),
    );
    await advance(1000);
    expect(tick).toHaveBeenCalledTimes(1);

    unmount();
    await act(async () => release());
    await advance(10_000);

    expect(tick).toHaveBeenCalledTimes(1);
  });

  it("restarts the loop when the key changes and uses the latest tick", async () => {
    const first = vi.fn().mockResolvedValue(undefined);
    const second = vi.fn().mockResolvedValue(undefined);
    const { rerender } = renderHook(
      ({ id, tick }) =>
        usePollWhile({ active: true, key: id, intervalMs: 1000, tick }),
      { initialProps: { id: "a", tick: first } },
    );
    await advance(600);

    rerender({ id: "b", tick: second });
    await advance(600);
    // The timer for "a" was dropped, and "b" has not waited a full interval.
    expect(first).not.toHaveBeenCalled();
    expect(second).not.toHaveBeenCalled();

    await advance(400);
    expect(first).not.toHaveBeenCalled();
    expect(second).toHaveBeenCalledTimes(1);
  });

  it("runs the first tick at once when immediate, then once per interval", async () => {
    const tick = vi.fn().mockResolvedValue(undefined);
    renderHook(() =>
      usePollWhile({ active: true, immediate: true, intervalMs: 1000, tick }),
    );

    await advance(0);
    expect(tick).toHaveBeenCalledTimes(1);
    await advance(1000);
    expect(tick).toHaveBeenCalledTimes(2);
  });

  it("does not start the next tick while an immediate one is still pending", async () => {
    let release!: () => void;
    const tick = vi
      .fn()
      .mockImplementationOnce(
        () => new Promise<void>((resolve) => (release = resolve)),
      )
      .mockResolvedValue(undefined);
    renderHook(() =>
      usePollWhile({ active: true, immediate: true, intervalMs: 1000, tick }),
    );

    await advance(10_000);
    expect(tick).toHaveBeenCalledTimes(1);

    await act(async () => release());
    await advance(1000);
    expect(tick).toHaveBeenCalledTimes(2);
  });
});
