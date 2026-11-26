import { afterEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

import { JobsPage } from "../pages/JobsPage";
import { WORK_POLL_INTERVAL_MS } from "../components/jobs";
import {
  JOBS_LIST,
  SCORE_FIT,
  candidateMissing422,
  deferred,
  makeJobsBackend,
  scoringFailed502,
} from "./jobFitBackend";
import type { Reply } from "./jobFitBackend";
import { makeJob, placeholderJob, scoredJob } from "./jobFitFixtures";

function LocationProbe() {
  const location = useLocation();
  return <span data-testid="search">{location.search}</span>;
}

function setup(
  jobs = [
    makeJob({ id: "j-new", title: "Platform Engineer" }),
    scoredJob(
      { score: 64, verdict: "stretch" },
      { id: "j-64", title: "Data Engineer" },
    ),
    scoredJob(
      { score: 91, verdict: "strong" },
      { id: "j-91", title: "Staff Engineer" },
    ),
  ],
  initialPath = "/jobs",
) {
  const backend = makeJobsBackend(jobs);
  vi.stubGlobal("fetch", backend.fetchStub);
  const user = userEvent.setup();
  const view = render(
    <MemoryRouter initialEntries={[initialPath]}>
      <LocationProbe />
      <Routes>
        <Route path="/jobs" element={<JobsPage />} />
      </Routes>
    </MemoryRouter>,
  );
  return { backend, user, ...view };
}

async function ready() {
  await screen.findByRole("table");
}

function rowFor(title: string) {
  return screen.getByRole("link", { name: new RegExp(title) }).closest("tr")!;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("JobsPage fit column", () => {
  it("shows a fit badge, a placeholder label or Not scored on every row", async () => {
    setup([
      scoredJob(
        { score: 82, verdict: "strong" },
        { id: "a", title: "Alpha Role" },
      ),
      makeJob({ id: "b", title: "Bravo Role" }),
      placeholderJob({ id: "c", title: "Charlie Role" }),
    ]);
    await ready();

    expect(
      screen.getByRole("columnheader", { name: "Fit" }),
    ).toBeInTheDocument();
    expect(
      within(rowFor("Alpha Role")).getByText("82 · Strong fit"),
    ).toBeInTheDocument();
    expect(
      within(rowFor("Bravo Role")).getByText("Not scored"),
    ).toBeInTheDocument();
    const dry = within(rowFor("Charlie Role"));
    expect(dry.getByText(/placeholder \(dry run\)/i)).toBeInTheDocument();
    expect(dry.queryByText(/possible fit/i)).toBeNull();
    expect(dry.queryByText(/^0\b/)).toBeNull();
  });

  it("offers Score fit on unscored rows and Re-score on scored rows", async () => {
    setup();
    await ready();
    expect(
      within(rowFor("Platform Engineer")).getByRole("button", {
        name: /score fit for platform engineer/i,
      }),
    ).toHaveTextContent("Score fit");
    expect(
      within(rowFor("Staff Engineer")).getByRole("button", {
        name: /re-score fit for staff engineer/i,
      }),
    ).toHaveTextContent("Re-score");
  });

  it("keeps the empty state when there are no jobs", async () => {
    setup([]);
    expect(
      await screen.findByText("No confirmed jobs yet."),
    ).toBeInTheDocument();
  });
});

describe("JobsPage sort", () => {
  it("requests the server order for Best fit and puts unscored jobs last", async () => {
    const { backend, user } = setup();
    await ready();
    expect(backend.calls.filter((c) => c.path === "/jobs")[0].search).toBe("");
    expect(
      screen.getByRole("columnheader", { name: "Fit" }),
    ).not.toHaveAttribute("aria-sort");

    await user.click(screen.getByRole("button", { name: "Best fit" }));

    await waitFor(() =>
      expect(
        backend.calls.some(
          (c) => c.path === "/jobs" && c.search === "?sort=fit",
        ),
      ).toBe(true),
    );
    await waitFor(() => {
      const names = within(screen.getByRole("table"))
        .getAllByRole("link")
        .map((a) => a.textContent);
      expect(names).toEqual([
        "Staff Engineer",
        "Data Engineer",
        "Platform Engineer",
      ]);
    });
    expect(screen.getByTestId("search")).toHaveTextContent("sort=fit");
    expect(screen.getByRole("columnheader", { name: "Fit" })).toHaveAttribute(
      "aria-sort",
      "descending",
    );
    expect(screen.getByRole("status")).toHaveTextContent("Sorted by best fit.");
    expect(screen.getByRole("button", { name: "Best fit" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("claims the new order only once the rows arrive, and marks the table busy until then", async () => {
    const gate = deferred<Reply>();
    const { backend, user } = setup();
    await ready();
    const fitHeader = screen.getByRole("columnheader", { name: "Fit" });
    const wrap = screen.getByRole("region", { name: "Confirmed jobs" });
    backend.on("GET", /^\/jobs$/, () => gate.promise);

    await user.click(screen.getByRole("button", { name: "Best fit" }));

    expect(wrap).toHaveAttribute("aria-busy", "true");
    expect(fitHeader).not.toHaveAttribute("aria-sort");
    gate.resolve({
      status: 200,
      body: [
        scoredJob(
          { score: 91, verdict: "strong" },
          { id: "j-91", title: "Staff Engineer" },
        ),
      ],
    });
    await waitFor(() => expect(fitHeader).toHaveAttribute("aria-sort"));
    expect(wrap).not.toHaveAttribute("aria-busy");
  });

  it("keeps the sort controls and focus when the reload fails, and recovers", async () => {
    const { backend, user } = setup();
    await ready();
    backend.on("GET", /^\/jobs$/, (call) =>
      call.search === "?sort=fit"
        ? { status: 500, body: { detail: "Jobs are unavailable." } }
        : { status: 200, body: backend.state.jobs },
    );

    const chip = screen.getByRole("button", { name: "Best fit" });
    await user.click(chip);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Jobs are unavailable.",
    );
    expect(screen.getByRole("button", { name: "Best fit" })).toBe(chip);
    expect(chip).toHaveFocus();
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Fit" }),
    ).not.toHaveAttribute("aria-sort");
    expect(
      screen.getByRole("region", { name: "Confirmed jobs" }),
    ).not.toHaveAttribute("aria-busy");

    await user.click(screen.getByRole("button", { name: "Newest" }));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });

  it("starts in fit order when the URL says so, and Newest goes back", async () => {
    const { backend, user } = setup(undefined, "/jobs?sort=fit");
    await ready();
    expect(backend.calls.find((c) => c.path === "/jobs")!.search).toBe(
      "?sort=fit",
    );

    await user.click(screen.getByRole("button", { name: "Newest" }));
    await waitFor(() =>
      expect(backend.callsTo("GET", /^\/jobs$/).at(-1)!.search).toBe(""),
    );
    await waitFor(() =>
      expect(screen.getByTestId("search")).not.toHaveTextContent("sort=fit"),
    );
  });
});

describe("JobsPage scoring", () => {
  it("shows a busy state, blocks other scoring and announces the result", async () => {
    const gate = deferred<Reply>();
    const { backend, user } = setup();
    await ready();
    const scored = scoredJob(
      { score: 77, verdict: "possible" },
      { id: "j-new", title: "Platform Engineer" },
    );
    backend.on("POST", SCORE_FIT, () => gate.promise);

    const button = within(rowFor("Platform Engineer")).getByRole("button", {
      name: /score fit for platform engineer/i,
    });
    await user.click(button);

    await waitFor(() => expect(button).toHaveTextContent("Scoring…"));
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveAccessibleName(/scoring fit for platform engineer/i);
    const status = screen.getByRole("status");
    expect(status).toHaveTextContent(/scoring fit for platform engineer/i);
    expect(status.closest("[aria-busy='true']")).toBeNull();
    expect(button.closest("[aria-busy='true']")).not.toBeNull();

    // A second click and another row's button send nothing.
    await user.click(button);
    const other = within(rowFor("Staff Engineer")).getByRole("button", {
      name: /re-score fit for staff engineer/i,
    });
    expect(other).toHaveAttribute("aria-disabled", "true");
    await user.click(other);
    expect(backend.callsTo("POST", SCORE_FIT)).toHaveLength(1);

    gate.resolve({ status: 200, body: scored });

    await waitFor(() =>
      expect(
        within(rowFor("Platform Engineer")).getByText("77 · Possible fit"),
      ).toBeInTheDocument(),
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      /fit scored for platform engineer.*77.*possible fit/i,
    );
    expect(button).not.toHaveAttribute("aria-disabled");
    expect(
      within(rowFor("Platform Engineer")).getByRole("button", {
        name: /re-score fit for platform engineer/i,
      }),
    ).toBeInTheDocument();
  });

  it("keeps the scored row where it was after scoring", async () => {
    const { backend, user } = setup();
    await ready();
    backend.on("POST", SCORE_FIT, () => ({
      status: 200,
      body: scoredJob(
        { score: 99, verdict: "strong" },
        { id: "j-new", title: "Platform Engineer" },
      ),
    }));
    await user.click(
      screen.getByRole("button", { name: /score fit for platform engineer/i }),
    );
    await screen.findByText("99 · Strong fit");
    const names = within(screen.getByRole("table"))
      .getAllByRole("link")
      .map((a) => a.textContent);
    expect(names).toEqual([
      "Platform Engineer",
      "Data Engineer",
      "Staff Engineer",
    ]);
  });

  it("shows the backend message of a 502 and keeps the old score", async () => {
    const { backend, user } = setup();
    await ready();
    backend.on("POST", SCORE_FIT, () => scoringFailed502);

    await user.click(
      screen.getByRole("button", { name: /re-score fit for data engineer/i }),
    );

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The model took too long to answer.");
    expect(alert).toHaveTextContent(/data engineer/i);
    expect(
      within(rowFor("Data Engineer")).getByText("64 · Stretch"),
    ).toBeInTheDocument();
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    // The button is usable again.
    expect(
      within(rowFor("Data Engineer")).getByRole("button", {
        name: /re-score/i,
      }),
    ).not.toHaveAttribute("aria-disabled");
  });

  it("shows which candidate files are missing on a 422", async () => {
    const { backend, user } = setup();
    await ready();
    backend.on("POST", SCORE_FIT, () => candidateMissing422);
    await user.click(
      screen.getByRole("button", { name: /score fit for platform engineer/i }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Add profile.md to your candidate files before scoring.",
    );
    expect(
      within(rowFor("Platform Engineer")).getByText("Not scored"),
    ).toBeInTheDocument();
  });

  it("shows a readable message when the network fails", async () => {
    const { backend, user } = setup();
    await ready();
    backend.on("POST", SCORE_FIT, () => {
      throw new TypeError("Failed to fetch");
    });
    await user.click(
      screen.getByRole("button", { name: /score fit for platform engineer/i }),
    );
    const alert = await screen.findByRole("alert");
    expect(alert).not.toHaveTextContent(/failed to fetch/i);
    expect(alert).toHaveTextContent(/could not reach the app server/i);
  });

  it("announces the score result when the sort changes while a score is running", async () => {
    const gate = deferred<Reply>();
    const { backend, user } = setup();
    await ready();
    backend.on("POST", SCORE_FIT, () => gate.promise);

    await user.click(
      screen.getByRole("button", { name: /score fit for platform engineer/i }),
    );
    await user.click(screen.getByRole("button", { name: "Best fit" }));
    await waitFor(() =>
      expect(screen.getByRole("columnheader", { name: "Fit" })).toHaveAttribute(
        "aria-sort",
        "descending",
      ),
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      /scoring fit for platform engineer/i,
    );

    gate.resolve({
      status: 200,
      body: scoredJob(
        { score: 40, verdict: "skip" },
        { id: "j-new", title: "Platform Engineer" },
      ),
    });

    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent(
        /fit scored for platform engineer/i,
      ),
    );
    expect(screen.getByRole("status")).not.toHaveTextContent(/sorted by/i);
  });

  it("does not warn when the page is left while a score is running", async () => {
    const gate = deferred<Reply>();
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const { backend, user, unmount } = setup();
    await ready();
    backend.on("POST", SCORE_FIT, () => gate.promise);
    await user.click(
      screen.getByRole("button", { name: /score fit for platform engineer/i }),
    );
    await waitFor(() =>
      expect(backend.callsTo("POST", SCORE_FIT)).toHaveLength(1),
    );
    unmount();
    gate.resolve({
      status: 200,
      body: scoredJob({ score: 50 }, { id: "j-new" }),
    });
    await new Promise((r) => setTimeout(r, 20));
    expect(errorSpy).not.toHaveBeenCalled();
    errorSpy.mockRestore();
  });
});

describe("JobsPage scoring the server is already doing", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  // Only setTimeout is faked, so the fake backend's real async work still
  // settles; `settle` waits for it with a real macrotask. Testing Library's
  // async helpers (findBy, waitFor) wait on a setTimeout, so these tests use
  // `settle` and synchronous queries.
  async function settle() {
    await act(async () => {
      for (let i = 0; i < 5; i += 1) {
        await new Promise<void>((resolve) => {
          const channel = new MessageChannel();
          channel.port1.onmessage = () => resolve();
          channel.port2.postMessage(null);
        });
      }
    });
  }

  async function pollOnce() {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(WORK_POLL_INTERVAL_MS);
    });
    await settle();
  }

  function twoJobs() {
    return [
      makeJob({ id: "j-a", title: "Alpha Role", fit_scoring: true }),
      makeJob({ id: "j-b", title: "Bravo Role" }),
    ];
  }

  it("shows Scoring… for a row the server is scoring and disables it", async () => {
    const { backend, user } = setup(twoJobs());
    await ready();

    const button = within(rowFor("Alpha Role")).getByRole("button", {
      name: /scoring fit for alpha role/i,
    });
    expect(button).toHaveTextContent("Scoring…");
    expect(button).toHaveAttribute("aria-disabled", "true");
    await user.click(button);
    expect(backend.callsTo("POST", SCORE_FIT)).toHaveLength(0);
    // Other rows can still be scored.
    expect(
      within(rowFor("Bravo Role")).getByRole("button", {
        name: /score fit for bravo role/i,
      }),
    ).not.toHaveAttribute("aria-disabled");
  });

  it("polls the list until the flag clears and swaps the row in place", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const { backend } = setup(twoJobs());
    await settle();
    expect(screen.getByRole("table")).toBeInTheDocument();
    const listCalls = () => backend.callsTo("GET", JOBS_LIST).length;
    expect(listCalls()).toBe(1);

    backend.state.jobs = [
      scoredJob({ score: 71, verdict: "possible" }, { id: "j-a", title: "Alpha Role" }),
      makeJob({ id: "j-b", title: "Bravo Role" }),
    ];
    await pollOnce();

    expect(
      within(rowFor("Alpha Role")).getByText("71 · Possible fit"),
    ).toBeInTheDocument();
    expect(
      within(rowFor("Alpha Role")).getByRole("button", { name: /re-score fit/i }),
    ).toBeInTheDocument();
    const names = within(screen.getByRole("table"))
      .getAllByRole("link")
      .map((a) => a.textContent);
    expect(names).toEqual(["Alpha Role", "Bravo Role"]);

    // Nothing is being scored any more, so polling stops.
    const after = listCalls();
    await pollOnce();
    await pollOnce();
    expect(listCalls()).toBe(after);
  });

  it("shows why a scoring that failed while the page was elsewhere did not finish", async () => {
    setup([
      makeJob({
        id: "j-a",
        title: "Alpha Role",
        fit_scoring_error: "the model timed out",
      }),
      makeJob({ id: "j-b", title: "Bravo Role" }),
    ]);
    await ready();

    expect(within(rowFor("Alpha Role")).getByText(/the model timed out/)).toHaveTextContent(
      "Scoring failed: the model timed out",
    );
    expect(within(rowFor("Bravo Role")).queryByText(/scoring failed/i)).toBeNull();
  });

  it("does not poll when no row is being scored", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const { backend } = setup([makeJob({ id: "j-b", title: "Bravo Role" })]);
    await settle();
    expect(screen.getByRole("table")).toBeInTheDocument();

    await pollOnce();
    await pollOnce();

    expect(backend.callsTo("GET", JOBS_LIST)).toHaveLength(1);
  });

  it("shows a refused request as already being scored and follows it", async () => {
    const { backend, user } = setup([makeJob({ id: "j-b", title: "Bravo Role" })]);
    await ready();
    backend.on("POST", SCORE_FIT, () => ({
      status: 409,
      body: {
        detail: {
          error: "fit_scoring_in_progress",
          message: "This job is already being scored.",
        },
      },
    }));

    await user.click(
      screen.getByRole("button", { name: /score fit for bravo role/i }),
    );

    await waitFor(() =>
      expect(
        within(rowFor("Bravo Role")).getByRole("button", {
          name: /scoring fit for bravo role/i,
        }),
      ).toHaveTextContent("Scoring…"),
    );
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent(/already being scored/i);
  });
});
