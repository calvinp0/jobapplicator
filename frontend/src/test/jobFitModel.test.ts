import { describe, expect, it } from "vitest";

import { ApiError } from "../api";
import {
  compareByFit,
  dealbreakerForcedSkip,
  fitErrorMessage,
  fitView,
  isSkipWarning,
  verdictBadgeVariant,
  verdictLabel,
} from "../components/jobs";
import { makeFit, makeJob, placeholderJob, scoredJob } from "./jobFitFixtures";

describe("fitView", () => {
  it("is unscored when there is no score and no stored fit", () => {
    expect(fitView(makeJob())).toEqual({ kind: "unscored" });
  });

  it("reads a full stored fit", () => {
    const job = scoredJob({ score: 71, verdict: "possible" });
    const view = fitView(job);
    expect(view.kind).toBe("scored");
    if (view.kind !== "scored") return;
    expect(view.score).toBe(71);
    expect(view.verdict).toBe("possible");
    expect(view.fit).not.toBeNull();
  });

  it("falls back to the flat fields when the stored fit no longer validates", () => {
    const job = makeJob({
      fit_score: 64,
      fit_verdict: "stretch",
      fit_scored_at: "2025-03-02T12:00:00Z",
      fit: null,
    });
    expect(fitView(job)).toEqual({
      kind: "scored",
      score: 64,
      verdict: "stretch",
      scoredAt: "2025-03-02T12:00:00Z",
      fit: null,
    });
  });

  it("marks a dry-run fit as a placeholder, not a score", () => {
    const view = fitView(placeholderJob());
    expect(view.kind).toBe("placeholder");
  });
});

describe("verdict labels", () => {
  it("labels each verdict and falls back to the raw value", () => {
    expect(verdictLabel("strong")).toBe("Strong fit");
    expect(verdictLabel("possible")).toBe("Possible fit");
    expect(verdictLabel("stretch")).toBe("Stretch");
    expect(verdictLabel("skip")).toBe("Skip");
    expect(verdictLabel("mystery")).toBe("mystery");
  });

  it("maps each verdict onto a badge variant", () => {
    expect(verdictBadgeVariant("strong")).toBe("completed");
    expect(verdictBadgeVariant("possible")).toBe("running");
    expect(verdictBadgeVariant("stretch")).toBe("pending");
    expect(verdictBadgeVariant("skip")).toBe("failed");
    expect(verdictBadgeVariant("mystery")).toBe("default");
  });
});

describe("dealbreakerForcedSkip", () => {
  it("is true only for a skip verdict with dealbreakers hit", () => {
    expect(
      dealbreakerForcedSkip(
        makeFit({ verdict: "skip", dealbreakers_hit: ["On-site only"] }),
      ),
    ).toBe(true);
    expect(
      dealbreakerForcedSkip(makeFit({ verdict: "skip", dealbreakers_hit: [] })),
    ).toBe(false);
    expect(
      dealbreakerForcedSkip(
        makeFit({ verdict: "possible", dealbreakers_hit: ["On-site only"] }),
      ),
    ).toBe(false);
    expect(dealbreakerForcedSkip(null)).toBe(false);
  });
});

describe("isSkipWarning", () => {
  it("is true for a real skip verdict", () => {
    expect(isSkipWarning(scoredJob({ score: 12, verdict: "skip" }))).toBe(true);
  });

  it("is true for a skip verdict whose details are gone", () => {
    expect(
      isSkipWarning(makeJob({ fit_score: 12, fit_verdict: "skip", fit: null })),
    ).toBe(true);
  });

  it("is false for other verdicts, unscored jobs and dry-run placeholders", () => {
    expect(isSkipWarning(scoredJob({ verdict: "strong" }))).toBe(false);
    expect(isSkipWarning(scoredJob({ verdict: "stretch" }))).toBe(false);
    expect(isSkipWarning(makeJob())).toBe(false);
    const dry = placeholderJob();
    dry.fit = { ...dry.fit!, verdict: "skip" };
    dry.fit_verdict = "skip";
    expect(isSkipWarning(dry)).toBe(false);
  });
});

describe("compareByFit", () => {
  it("orders like the server: score desc, newer first on ties, unscored last", () => {
    const j90 = scoredJob({ score: 90 }, { id: "j90" });
    const j70new = scoredJob(
      { score: 70 },
      { id: "j70new", created_at: "2025-03-05T00:00:00Z" },
    );
    const j70old = scoredJob(
      { score: 70 },
      { id: "j70old", created_at: "2025-03-01T00:00:00Z" },
    );
    const dry = placeholderJob({ id: "dry" });
    const uNew = makeJob({ id: "uNew", created_at: "2025-03-09T00:00:00Z" });
    const uOld = makeJob({ id: "uOld", created_at: "2025-03-02T00:00:00Z" });

    const sorted = [uOld, dry, j70old, uNew, j90, j70new].sort(compareByFit);
    expect(sorted.map((j) => j.id)).toEqual([
      "j90",
      "j70new",
      "j70old",
      "dry",
      "uNew",
      "uOld",
    ]);
  });
});

describe("fitErrorMessage", () => {
  it("prefixes the backend message of a 502", () => {
    const err = new ApiError(
      "Request to /jobs/j/score-fit failed with status 502",
      502,
      {
        detail: {
          error: "fit_scoring_failed",
          error_kind: "timeout",
          message: "The model took too long to answer.",
        },
      },
    );
    expect(fitErrorMessage(err)).toBe(
      "Scoring failed: The model took too long to answer.",
    );
  });

  it("returns the backend message of a 422 as is", () => {
    const err = new ApiError("Request failed", 422, {
      detail: {
        error: "candidate_context_missing",
        message: "Missing candidate files: profile.md",
        missing: ["profile.md"],
      },
    });
    expect(fitErrorMessage(err)).toBe("Missing candidate files: profile.md");
  });

  it("handles a string detail", () => {
    const err = new ApiError("Request failed", 404, {
      detail: "job not found",
    });
    expect(fitErrorMessage(err)).toBe("job not found");
  });

  it("never shows a raw network error", () => {
    const message = fitErrorMessage(new TypeError("Failed to fetch"));
    expect(message).not.toMatch(/failed to fetch/i);
    expect(message).toMatch(/could not reach the app server/i);
  });

  it("falls back for an ApiError with no readable body", () => {
    const message = fitErrorMessage(
      new ApiError(
        "Request to /jobs/j/score-fit failed with status 500",
        500,
        null,
      ),
    );
    expect(message).not.toMatch(/^Request to/);
    expect(message.length).toBeGreaterThan(0);
  });
});
