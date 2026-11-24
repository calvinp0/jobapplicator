# 177 — Score each job's fit before tailoring

## Goal

Captured jobs so far include a Staff Frontend role asking for 10+ years of React and an embedded field-engineer role: poor fits that cost a tailoring run to find out. Score every job against the candidate's profile first, with stated reasons, so discovered and captured jobs can be triaged quickly.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/004-evidence-constrained-resume-tailoring.md`, `docs/adr/006-candidate-context-as-source-material.md`.
- `backend/app/models.py` (`Job`), `backend/app/db.py` (`ensure_runtime_columns`), `backend/app/routers/jobs.py`.
- `candidate_context/skills_inventory.md`, `candidate_profile.md` — read as inputs, never edited.
- `backend/app/claude_structured.py` from task 169.

Depends on: `169-backend-claude-structured-client`.

## Scope

- Add `backend/app/job_fit.py` with `score_job(db, job_id) -> JobFit`.
- Inputs: job description, candidate profile, skills inventory, and an optional `candidate_context/dealbreakers.md` (free-text hard constraints such as work authorization, minimum or maximum seniority, locations). A missing file means no hard constraints.
- Output schema: `score` (0-100), `verdict` (`strong`, `possible`, `stretch`, `skip`), `dealbreakers_hit` (list), `matched_requirements` and `missing_requirements` (each item: requirement text, `required` or `preferred`, normalized `skill` label), and `reasons` (at most five short sentences).
- The model may only mark a requirement matched when the supplied candidate files support it.
- Persist the result on the job (`fit_json`, `fit_score`, `fit_verdict`, `fit_scored_at`) via `ensure_runtime_columns`.
- Add `POST /jobs/{id}/score-fit` and include the fit fields in the job read model. `GET /jobs` accepts `sort=fit`.
- On structured-call failure return HTTP 502 with the error kind; never store a partial result.

## Allowed files

- `backend/app/job_fit.py`
- `backend/app/models.py`
- `backend/app/db.py`
- `backend/app/schemas.py`
- `backend/app/routers/jobs.py`
- `backend/tests/test_job_fit.py`
- `backend/tests/test_jobs.py`
- `agent_tasks/177-backend-job-fit-scoring.md`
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

- Scoring automatically on capture or discovery (follow-up once cost per call is known).
- Scoring unconfirmed captures.
- Frontend (task 178).
- Creating `dealbreakers.md`.

## Acceptance criteria

- A fake structured response is stored and returned on the job.
- A dealbreaker hit forces verdict `skip` regardless of score.
- A failed call leaves any previous fit result intact.
- An existing database upgrades without manual steps.

## Verification

```bash
python -m pytest backend/tests/test_job_fit.py backend/tests/test_jobs.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add job fit scoring (task 177)
```

Do not push.
