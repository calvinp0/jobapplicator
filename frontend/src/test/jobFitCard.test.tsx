import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";

import type { Job } from "../api";
import { JobFitCard } from "../components/jobs";
import {
  SCORE_FIT,
  candidateMissing422,
  deferred,
  makeJobsBackend,
  scoringFailed502,
} from "./jobFitBackend";
import type { Reply } from "./jobFitBackend";
import { makeFit, makeJob, placeholderJob, scoredJob } from "./jobFitFixtures";

function Harness({ initial }: { initial: Job }) {
  const [job, setJob] = useState(initial);
  return <JobFitCard job={job} onScored={setJob} />;
}

function setup(job: Job) {
  const backend = makeJobsBackend([job]);
  vi.stubGlobal("fetch", backend.fetchStub);
  const user = userEvent.setup();
  render(<Harness initial={job} />);
  return { backend, user };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("JobFitCard content", () => {
  it("shows score, reasons and a requirement checklist", () => {
    setup(scoredJob());
    expect(
      screen.getByRole("heading", { level: 4, name: "Job fit" }),
    ).toBeInTheDocument();
    expect(screen.getByText("82 · Strong fit")).toBeInTheDocument();
    expect(
      screen.getByText("Strong match on backend work."),
    ).toBeInTheDocument();
    expect(screen.getByText("Seniority lines up.")).toBeInTheDocument();

    // One checklist, grouped by importance, gaps first inside a group.
    expect(
      screen.getByText("1 of 2 required met · 1 of 2 preferred met"),
    ).toBeInTheDocument();
    const required = within(
      screen.getByRole("list", { name: "Required requirements" }),
    ).getAllByRole("listitem");
    expect(required[0]).toHaveTextContent("Gap");
    expect(required[0]).toHaveTextContent("Security clearance");
    expect(required[1]).toHaveTextContent("Met");
    expect(required[1]).toHaveTextContent("5 years of Python");
    const preferred = within(
      screen.getByRole("list", { name: "Preferred requirements" }),
    ).getAllByRole("listitem");
    expect(preferred[0]).toHaveTextContent("Experience with Rust");
    expect(preferred[0]).toHaveTextContent("Gap");
    expect(preferred[1]).toHaveTextContent("Met");

    expect(screen.queryByText(/dealbreaker/i)).toBeNull();
    expect(
      screen.getByRole("button", { name: "Re-score fit" }),
    ).toBeInTheDocument();
  });

  it("says None listed for empty requirement lists", () => {
    setup(
      scoredJob({
        matched_requirements: [],
        missing_requirements: [],
        reasons: [],
      }),
    );
    expect(screen.getAllByText("None listed").length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByRole("list", { name: /requirements$/ })).toBeNull();
  });

  it("makes a dealbreaker-forced skip prominent and names the model verdict", () => {
    setup(
      scoredJob({
        score: 40,
        verdict: "skip",
        dealbreakers_hit: ["Requires on-site work", "Needs security clearance"],
        meta: { ...makeFit().meta, model_verdict: "possible" },
      }),
    );
    const block = screen.getByRole("group", { name: "Skip: dealbreaker hit" });
    expect(block).toHaveTextContent("Requires on-site work");
    expect(block).toHaveTextContent("Needs security clearance");
    expect(block).toHaveTextContent(/model alone rated this possible fit/i);
  });

  it("does not show the dealbreaker block for a skip without dealbreakers", () => {
    setup(scoredJob({ score: 10, verdict: "skip", dealbreakers_hit: [] }));
    expect(screen.queryByText("Skip: dealbreaker hit")).toBeNull();
    expect(screen.getByText("10 · Skip")).toBeInTheDocument();
  });

  it("labels a dry-run fit as a placeholder and not a real score", () => {
    setup(placeholderJob());
    expect(screen.getByText(/not a real score/i)).toBeInTheDocument();
    expect(screen.getByText(/^Placeholder stored /)).toBeInTheDocument();
    expect(screen.queryByText(/^Scored /)).toBeNull();
    expect(screen.queryByText(/0 · possible fit/i)).toBeNull();
    expect(
      screen.getByText("Dry run: no model was called."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Re-score fit" }),
    ).toBeInTheDocument();
  });

  it("explains a score whose details are gone", () => {
    setup(
      makeJob({
        fit_score: 64,
        fit_verdict: "stretch",
        fit_scored_at: "2025-03-02T12:00:00Z",
        fit: null,
      }),
    );
    expect(screen.getByText("64 · Stretch")).toBeInTheDocument();
    expect(
      screen.getByText(/details for this score are no longer available/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Re-score fit" }),
    ).toBeInTheDocument();
  });

  it("shows Not scored and Score fit for an unscored job", () => {
    setup(makeJob());
    expect(screen.getByText("Not scored")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Score fit" }),
    ).toBeInTheDocument();
  });
});

describe("JobFitCard scoring", () => {
  it("shows a busy state and then the new score, announced to screen readers", async () => {
    const gate = deferred<Reply>();
    const { backend, user } = setup(
      scoredJob({ score: 55, verdict: "stretch" }),
    );
    backend.on("POST", SCORE_FIT, () => gate.promise);

    const button = screen.getByRole("button", { name: "Re-score fit" });
    await user.click(button);

    await waitFor(() => expect(button).toHaveTextContent("Scoring…"));
    expect(button).toHaveAttribute("aria-disabled", "true");
    await user.click(button);
    expect(backend.callsTo("POST", SCORE_FIT)).toHaveLength(1);
    expect(screen.getByRole("status")).toHaveTextContent(/scoring fit/i);

    gate.resolve({
      status: 200,
      body: scoredJob({
        score: 88,
        verdict: "strong",
        reasons: ["Better now."],
      }),
    });
    await screen.findByText("88 · Strong fit");
    expect(screen.getByText("Better now.")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/88.*strong fit/i);
    expect(
      screen.getByRole("button", { name: "Re-score fit" }),
    ).not.toHaveAttribute("aria-disabled");
  });

  it("keeps the old score and shows the backend message on a 502", async () => {
    const { backend, user } = setup(
      scoredJob({ score: 55, verdict: "stretch" }),
    );
    backend.on("POST", SCORE_FIT, () => scoringFailed502);
    await user.click(screen.getByRole("button", { name: "Re-score fit" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The model took too long to answer.",
    );
    expect(screen.getByText("55 · Stretch")).toBeInTheDocument();
    expect(
      screen.getByText("Strong match on backend work."),
    ).toBeInTheDocument();
  });

  it("shows the missing-files message on a 422", async () => {
    const { backend, user } = setup(makeJob());
    backend.on("POST", SCORE_FIT, () => candidateMissing422);
    await user.click(screen.getByRole("button", { name: "Score fit" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Add profile.md to your candidate files before scoring.",
    );
    expect(screen.getByText("Not scored")).toBeInTheDocument();
  });

  it("never shows a raw network error", async () => {
    const { backend, user } = setup(makeJob());
    backend.on("POST", SCORE_FIT, () => {
      throw new TypeError("Failed to fetch");
    });
    await user.click(screen.getByRole("button", { name: "Score fit" }));
    const alert = await screen.findByRole("alert");
    expect(alert).not.toHaveTextContent(/failed to fetch/i);
  });
});
