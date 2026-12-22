import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const fetchMock = vi.fn();

function reply(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(body === null ? null : JSON.stringify(body), { status, headers });
}

const pending = () =>
  reply(202, { background_request: "abc" }, { "x-background-request": "abc" });

async function load(base = "/api") {
  vi.resetModules();
  vi.stubEnv("VITE_API_BASE", base);
  return import("../api/client");
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("slow requests", () => {
  it("waits for the result, through a dropped connection", async () => {
    const { apiRequest } = await load();
    fetchMock
      .mockResolvedValueOnce(pending())
      .mockResolvedValueOnce(pending())
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(reply(502, null))
      .mockResolvedValueOnce(reply(200, { score: 80 }));
    const result = apiRequest("/jobs/1/score-fit", { method: "POST" });
    await vi.advanceTimersByTimeAsync(11_000);
    await expect(result).resolves.toEqual({ score: 80 });
    expect(fetchMock.mock.calls[0][1].headers.Prefer).toBe("respond-async");
    const polls = fetchMock.mock.calls.slice(1);
    expect(polls).toHaveLength(4);
    for (const [url, init] of polls) {
      expect(url).toBe("/api/background-requests/abc");
      expect(init.method).toBeUndefined();
    }
  });

  it("never sends a write twice", async () => {
    const { apiRequest } = await load();
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(apiRequest("/jobs", { method: "POST", body: {} })).rejects.toThrow();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("gives up after about a minute without the server", async () => {
    const { apiRequest } = await load();
    fetchMock.mockResolvedValueOnce(pending()).mockRejectedValue(new TypeError("offline"));
    const result = apiRequest("/jobs", { method: "POST" });
    const failed = expect(result).rejects.toThrow("offline");
    await vi.advanceTimersByTimeAsync(70_000);
    await failed;
    expect(fetchMock).toHaveBeenCalledTimes(13);
  });

  it("reports the error the work ended with", async () => {
    const { apiRequest } = await load();
    fetchMock
      .mockResolvedValueOnce(pending())
      .mockResolvedValueOnce(reply(409, { detail: "busy" }));
    await expect(apiRequest("/x", { method: "POST" })).rejects.toMatchObject({
      status: 409,
      body: { detail: "busy" },
    });
  });

  it("leaves an ordinary 202 alone", async () => {
    const { apiRequest } = await load();
    fetchMock.mockResolvedValueOnce(reply(202, { queued: 3 }));
    await expect(apiRequest("/fit-batch/jobs", { method: "POST" })).resolves.toEqual({ queued: 3 });
  });
});

describe("the sign-in", () => {
  it("shows a notice once it has ended", async () => {
    const { apiRequest } = await load();
    const { SignedOutNotice } = await import("../layout/SignedOutNotice");
    render(<SignedOutNotice />);
    expect(screen.queryByRole("alert")).toBeNull();
    fetchMock.mockResolvedValueOnce(reply(401, null));
    await act(async () => {
      await apiRequest("/jobs").catch(() => undefined);
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Your sign-in has ended");
    expect(fetchMock.mock.calls[0][1].headers["X-Requested-With"]).toBe("XMLHttpRequest");
  });

  it("does not apply to the local app", async () => {
    const { SERVED_TOGETHER, apiHeaders } = await load("http://127.0.0.1:8000");
    expect(SERVED_TOGETHER).toBe(false);
    expect(apiHeaders()).toEqual({ Accept: "application/json" });
  });
});
