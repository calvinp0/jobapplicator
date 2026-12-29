import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const api = vi.hoisted(() => ({ runDiscovery: vi.fn(), listDiscoveryRuns: vi.fn(), checkJobAlerts: vi.fn() }));
const bridge = vi.hoisted(() => ({ extensionVersion: async () => null, compareVersions: () => 0, extensionIsThere: vi.fn(), scanWorkdayBoards: vi.fn() }));
vi.mock("../api", async (original) => ({ ...(await original<typeof import("../api")>()), ...api }));
vi.mock("../lib/extensionBridge", () => bridge);

import type { DiscoveryRun, DiscoverySource } from "../api";
import { RunBar, useDiscoveryRun } from "../components/discover";
import { resetRunState } from "../components/discover/runStore";
import { progressFrom } from "../components/discover/runFollow";

const result = (company_name: string, over = {}) => ({
  source_id: company_name, provider: "greenhouse", board_token: company_name, company_name, fetched: 100,
  filtered_out: 0, duplicate: 0, created: 0, over_limit: 0, error_kind: null, error: null, ...over,
});
const totals = { fetched: 0, filtered_out: 0, duplicate: 0, created: 0, over_limit: 0, sources: 0, errors: 0 };
const run = (id: string, status: string, results: unknown[] = []) =>
  ({ id, trigger: "manual", status, started_at: new Date().toISOString(), finished_at: null, source_results: results, totals }) as unknown as DiscoveryRun;
const board = (id: string, over = {}) =>
  ({ id, provider: "greenhouse", board_token: id, company_name: id, enabled: true, browser: false, ...over }) as unknown as DiscoverySource;
const SOURCES = [board("Acme"), board("Globex"), board("Initech", { provider: "workday", browser: true })];

const completed = vi.fn();
function Page({ history = null }: { history?: DiscoveryRun[] | null }) {
  return <RunBar state={useDiscoveryRun(SOURCES, null, completed, history)} onShowResults={() => {}} />;
}
const show = (history?: DiscoveryRun[]) => render(<MemoryRouter><Page history={history} /></MemoryRouter>);
const tick = () => act(async () => { await vi.advanceTimersByTimeAsync(1600); });

beforeEach(() => {
  vi.resetAllMocks();
  resetRunState();
  vi.useFakeTimers();
  bridge.extensionIsThere.mockResolvedValue(true);
});
afterEach(() => vi.useRealTimers());

it("counts only live runs, and only what was read after the server's run", () => {
  const old = { ...run("r", "running", [result("Acme")]), started_at: "2020-01-01T00:00:00Z" };
  expect(progressFrom([old], { kind: "server" }, 2)).toBeNull();
  const runs = [run("b2", "completed", [result("Two")]), run("b1", "completed", [result("One")]), run("main", "completed", [result("Acme")])];
  expect(progressFrom(runs, { kind: "browser", after: "main" }, 3)).toMatchObject({ done: 2, total: 3, last: "Two", postings: 200 });
});

describe("the bar", () => {
  it("follows the server's boards, then the browser's", async () => {
    let finish!: (r: DiscoveryRun) => void;
    let scanned!: (r: unknown) => void;
    api.runDiscovery.mockReturnValue(new Promise((r) => (finish = r)));
    bridge.scanWorkdayBoards.mockReturnValue(new Promise((r) => (scanned = r)));
    const needsBrowser = result("Initech", { error_kind: "needs_browser", fetched: 0 });
    api.listDiscoveryRuns.mockResolvedValue([run("main", "running", [result("Acme"), needsBrowser])]);
    show();
    expect(screen.queryByRole("progressbar")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Find new jobs" }));
    await tick();
    const bar = screen.getByRole("progressbar", { name: "Boards read" });
    expect([bar.getAttribute("value"), bar.getAttribute("max")]).toEqual(["1", "2"]);
    expect(screen.getByText(/100 postings checked · last: Acme/)).toBeInTheDocument();

    const main = run("main", "completed", [result("Acme"), result("Globex"), needsBrowser]);
    api.listDiscoveryRuns.mockResolvedValue([main]);
    await act(async () => finish(main));
    await tick();
    expect(screen.getByRole("progressbar", { name: "Boards read through your browser" })).toHaveAttribute("value", "0");
    api.listDiscoveryRuns.mockResolvedValue([run("b", "completed", [result("Initech")]), main]);
    await tick();
    expect(screen.getByText("1 of 1")).toBeInTheDocument();

    await act(async () => scanned({ total: 1, listed: 1, created: 0, stopped: [], unfinished: ["Initech"], errors: [] }));
    expect(screen.getByText(/Too many results to read them all at Initech/)).toBeInTheDocument();
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.getByRole("button", { name: "Find new jobs" })).toBeInTheDocument();
  });

  it("goes on, and shows its result, when another page is opened meanwhile", async () => {
    let finish!: (r: DiscoveryRun) => void;
    let scanned!: (r: unknown) => void;
    api.runDiscovery.mockReturnValue(new Promise((r) => (finish = r)));
    api.listDiscoveryRuns.mockResolvedValue([]);
    bridge.scanWorkdayBoards.mockReturnValue(new Promise((r) => (scanned = r)));
    const first = show();
    fireEvent.click(screen.getByRole("button", { name: "Find new jobs" }));
    first.unmount();
    await act(async () => finish(run("main", "completed", [result("Acme")])));
    expect(bridge.scanWorkdayBoards).toHaveBeenCalledTimes(1);

    const second = show();
    expect(screen.getByRole("button", { name: "Finding new jobs…" })).toBeInTheDocument();
    second.unmount();
    await act(async () => scanned({ total: 1, listed: 1, created: 4, stopped: [], errors: [] }));
    show();
    expect(screen.getByText(/found 4 new jobs/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Find new jobs" })).toBeInTheDocument();
  });

  it("picks up a run that was going before a reload, once", async () => {
    const live = run("main", "running", [result("Acme")]);
    api.listDiscoveryRuns.mockResolvedValue([live]);
    show([live]);
    expect(screen.getByRole("button", { name: "Finding new jobs…" })).toBeInTheDocument();
    await tick();
    expect(screen.getByRole("progressbar")).toHaveAttribute("value", "1");
    api.listDiscoveryRuns.mockResolvedValue([run("main", "completed", [result("Acme"), result("Globex")])]);
    await tick();
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.getByRole("button", { name: "Find new jobs" })).toBeInTheDocument();
    expect(completed).toHaveBeenCalledTimes(1);
    expect(api.runDiscovery).not.toHaveBeenCalled();
  });
});
