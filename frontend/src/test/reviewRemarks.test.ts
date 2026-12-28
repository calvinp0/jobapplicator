import { describe, expect, it } from "vitest";
import { reviewRemarks } from "../lib/reviewRemarks";

const REVIEW = `# Recruiter Review

## Overall Recommendation
Submit after minor edits

The rest is fine.

## Strengths
- Clear.

## Claims That Need Stronger Evidence
- None.

## Lines or Bullets to Improve
| Current text | Issue | Suggested rewrite |
| --- | --- | --- |
| "Ran the thing" | Vague | Say **what** it ran |

## Final Recommendation
Submit. Before that:
1. Check the date,
   and the place.
2. Use \`Python\`.
`;

describe("reviewRemarks", () => {
  it("keeps the verdict and what can be acted on", () => {
    expect(reviewRemarks(REVIEW)).toEqual({
      verdict: "Submit after minor edits",
      groups: [
        { title: "Before you send it", items: ["Submit. Before that:", "Check the date, and the place.", "Use Python."] },
        { title: "Lines that could be better", items: ["“Ran the thing” – Vague – Suggested: Say what it ran"] },
      ],
    });
  });

  it("has nothing to say without a review", () => {
    expect(reviewRemarks(null)).toEqual({ verdict: null, groups: [] });
  });
});
