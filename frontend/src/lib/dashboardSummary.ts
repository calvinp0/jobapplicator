/**
 * The dashboard's opening sentence: where the search stands, in plain words.
 *
 * The result is a list of parts so the page can set the numbers that need
 * the user (``mark: true``) with the highlighter, and the rest as plain text.
 */
export interface SummaryPart {
  text: string;
  mark?: boolean;
}

export interface StandingFacts {
  /** Tailored resumes waiting for the user's review (not application drafts). */
  draftsToReview: number;
  /** Approved resumes whose application has not been sent yet. */
  readyToSend: number;
  /** Applications sent and still waiting (sent or confirmation received). */
  waiting: number;
  /** Of ``waiting``, how many have had no email for more than a week. */
  quiet: number;
  /** Applications at the interview stage. */
  interviews: number;
  /** Anything tracked at all: jobs, runs, versions or applications. */
  hasData: boolean;
}

function plural(n: number, one: string, many: string): string {
  return n === 1 ? one : many;
}

/**
 * Build the sentence. Things that need the user come first and are marked;
 * things that are only waiting on someone else come after, unmarked.
 */
export function summarizeStanding(facts: StandingFacts): SummaryPart[] {
  if (!facts.hasData) {
    return [
      { text: "Nothing tracked yet. Capture a job from the browser extension to get started." },
    ];
  }

  const parts: SummaryPart[] = [];
  const needsYou: SummaryPart[][] = [];
  if (facts.draftsToReview > 0) {
    needsYou.push([
      {
        text: `${facts.draftsToReview} tailored ${plural(facts.draftsToReview, "resume", "resumes")}`,
        mark: true,
      },
      { text: ` to review` },
    ]);
  }
  if (facts.readyToSend > 0) {
    needsYou.push([
      { text: `${facts.readyToSend} ready to send`, mark: true },
    ]);
  }
  if (facts.interviews > 0) {
    needsYou.push([
      { text: `${facts.interviews} ${plural(facts.interviews, "interview", "interviews")}`, mark: true },
      { text: " to prepare for" },
    ]);
  }

  if (needsYou.length > 0) {
    needsYou.forEach((clause, i) => {
      if (i > 0) parts.push({ text: i === needsYou.length - 1 ? " and " : ", " });
      parts.push(...clause);
    });
    parts.push({ text: ". " });
  } else {
    parts.push({ text: "Nothing needs you right now. " });
  }

  if (facts.waiting > 0) {
    parts.push({
      text: `${facts.waiting} ${plural(facts.waiting, "application is", "applications are")} out`,
    });
    if (facts.quiet > 0) {
      parts.push({ text: "; " });
      parts.push({
        text: `${facts.quiet} ${plural(facts.quiet, "has", "have")} been quiet for over a week`,
        mark: true,
      });
    }
    parts.push({ text: "." });
  }

  return parts;
}
