import { describe, expect, it } from "vitest";
import { summarizeStanding, type StandingFacts } from "../lib/dashboardSummary";

const base: StandingFacts = {
  draftsToReview: 0,
  readyToSend: 0,
  waiting: 0,
  quiet: 0,
  interviews: 0,
  hasData: true,
};

function text(facts: Partial<StandingFacts>): string {
  return summarizeStanding({ ...base, ...facts })
    .map((p) => p.text)
    .join("");
}

describe("summarizeStanding", () => {
  it("invites a first capture when nothing is tracked", () => {
    expect(text({ hasData: false })).toMatch(/capture a job/i);
  });

  it("leads with what needs the user and marks it", () => {
    const parts = summarizeStanding({ ...base, draftsToReview: 2, readyToSend: 1 });
    expect(parts.map((p) => p.text).join("")).toBe(
      "2 tailored resumes to review and 1 ready to send. ",
    );
    expect(parts.filter((p) => p.mark).map((p) => p.text)).toEqual([
      "2 tailored resumes",
      "1 ready to send",
    ]);
  });

  it("says nothing needs the user, then what is out and quiet", () => {
    expect(text({ waiting: 3, quiet: 1 })).toBe(
      "Nothing needs you right now. 3 applications are out; 1 has been quiet for over a week.",
    );
  });

  it("uses singular forms", () => {
    expect(text({ draftsToReview: 1, interviews: 1, waiting: 1 })).toBe(
      "1 tailored resume to review and 1 interview to prepare for. 1 application is out.",
    );
  });
});
