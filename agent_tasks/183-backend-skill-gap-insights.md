# 183 — Aggregate missing requirements across jobs into skill-gap insights

## Goal

Answer 'what should I learn next?' from the operator's own job data: which requirements keep appearing in jobs they want and are missing from their evidence.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `backend/app/job_fit.py` and the stored `fit_json` from task 177.

Depends on: `177-backend-job-fit-scoring`.

## Scope

- Add `backend/app/skill_gaps.py`: a deterministic aggregation over stored fit results. No model call.
- Group missing requirements by normalized `skill` label; for each report the number of jobs, how many list it as required, the average fit score of those jobs, and up to three example job ids.
- Exclude jobs with verdict `skip` by default (a query flag includes them).
- Also report most frequently matched skills, so strengths are visible.
- Add `GET /insights/skill-gaps` in a new `routers/insights.py`.

## Allowed files

- `backend/app/skill_gaps.py`
- `backend/app/routers/insights.py`
- `backend/app/main.py`
- `backend/app/schemas.py`
- `backend/tests/test_skill_gaps.py`
- `agent_tasks/183-backend-skill-gap-insights.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `frontend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `docs/adr/**`
- `scripts/**`
- `docs/product_requirements.md`
- `docs/architecture.md`
- Anything not listed under Allowed files.

## Out of scope

- Learning-resource recommendations.
- Frontend (task 184).

## Acceptance criteria

- With fixture fit results, gaps are ranked by required-job count, then total count.
- Jobs without a fit result are ignored and counted in an `unscored_jobs` field.
- An empty database returns an empty, valid response.

## Verification

```bash
python -m pytest backend/tests/test_skill_gaps.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add skill-gap insights endpoint (task 183)
```

Do not push.
