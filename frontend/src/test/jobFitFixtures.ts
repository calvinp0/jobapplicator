import type { Job, JobFit } from "../api";

export function makeFit(over: Partial<JobFit> = {}): JobFit {
  return {
    score: 82,
    verdict: "strong",
    dealbreakers_hit: [],
    matched_requirements: [
      {
        requirement: "5 years of Python",
        importance: "required",
        skill: "Python",
      },
      {
        requirement: "Knowledge of Kubernetes",
        importance: "preferred",
        skill: "Kubernetes",
      },
    ],
    missing_requirements: [
      {
        requirement: "Experience with Rust",
        importance: "preferred",
        skill: "Rust",
      },
      {
        requirement: "Security clearance",
        importance: "required",
        skill: "Clearance",
      },
    ],
    reasons: ["Strong match on backend work.", "Seniority lines up."],
    scored_at: "2025-03-02T12:00:00Z",
    meta: {
      provider: "claude_code",
      model: null,
      dry_run: false,
      model_verdict: "strong",
      dealbreakers_supplied: true,
      truncated_inputs: [],
    },
    ...over,
  };
}

export function makeJob(over: Partial<Job> = {}): Job {
  return {
    id: "job-1",
    source_platform: "linkedin",
    external_url: "https://example.com/jobs/1",
    external_job_id: "1",
    company: "Example Corp",
    title: "Senior Engineer",
    location: "Boston, MA",
    description_text: "Build things.",
    application_method: "external",
    created_from_capture_id: null,
    created_at: "2025-03-01T10:00:00Z",
    updated_at: "2025-03-01T10:00:00Z",
    fit_score: null,
    fit_verdict: null,
    fit_scored_at: null,
    fit: null,
    ...over,
  };
}

/** A job carrying a stored fit; the flat fields mirror the nested result. */
export function scoredJob(
  fitOver: Partial<JobFit> = {},
  jobOver: Partial<Job> = {},
): Job {
  const fit = makeFit(fitOver);
  return makeJob({
    fit_score: fit.score,
    fit_verdict: fit.verdict,
    fit_scored_at: fit.scored_at,
    fit,
    ...jobOver,
  });
}

/** A stored dry-run placeholder: score 0 and verdict "possible". */
export function placeholderJob(jobOver: Partial<Job> = {}): Job {
  return scoredJob(
    {
      score: 0,
      verdict: "possible",
      reasons: ["Dry run: no model was called."],
      matched_requirements: [],
      missing_requirements: [],
      meta: {
        provider: "claude_code",
        model: null,
        dry_run: true,
        model_verdict: "possible",
        dealbreakers_supplied: false,
        truncated_inputs: [],
      },
    },
    jobOver,
  );
}
