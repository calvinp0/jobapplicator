# 205 — Long-running work survives leaving the page

## Goal

Today the browser drives long operations step by step. If the operator asks for a revised draft and navigates away, the follow-up run is created but never started or never imported, and the draft appears lost. If they score a job's fit on the Jobs page and click into the job, the score is computed but the page never shows it. Make the server own these operations from start to finish, and make every page pick up work that is already in progress.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/contracts/claude_run_directory.md` — run lifecycle and statuses.
- `backend/app/claude_worker.py` (`invoke_claude_run`, synchronous today), `backend/app/run_import.py` (`import_run_outputs`), `backend/app/routers/runs.py` (`POST /runs/{id}/invoke`, `POST /runs/{id}/import`).
- `backend/app/routers/resume_versions.py` — revision feedback creates a follow-up run (`followup_claude_run_id`) that nothing on the server starts.
- `backend/app/job_fit.py`, `backend/app/routers/jobs.py` (`POST /jobs/{id}/score-fit`, synchronous).
- `backend/app/routers/activity.py` and `frontend/src/components/activity/SidebarActivityCenter.tsx`.
- Frontend: `JobDetailPage.tsx` (generate: create run, then invoke), `RunDetailPage.tsx` (`useRunAutoPolling` fires the import from the browser), `ResumeVersionDetailPage.tsx` (submit feedback, navigate to the run), `JobsPage.tsx`, `components/jobs/useScoreFit.ts`.

How it fails today:

- The chain create run → invoke → import is advanced by whichever page is open. The import only happens if `RunDetailPage` is open when the run completes. A follow-up run from revision feedback is only started from `RunDetailPage`.
- `useScoreFit` drops the result when its page unmounts. The server still stores the score, but no page knows scoring is under way, so nothing refreshes.

## Scope

### Backend: runs

- Add a small in-process background runner. Starting a run returns at once; a worker thread with its own database session invokes Claude and, when the run completes, imports its outputs. Failures at either step are recorded on the run as they are today. Nothing in this chain depends on a browser.
- Add `POST /runs/{id}/start` that uses the runner and returns the run immediately (status `running`, or the run unchanged if it is already running, completed or imported). Keep `POST /runs/{id}/invoke` and `POST /runs/{id}/import` working for existing callers; `invoke` also imports on success, and `import` on an already imported run returns the existing version instead of an error.
- Revision feedback: after creating the follow-up run, start it through the runner in the same request, unless the feedback asks for a method that needs the operator (for example the Word handoff). Decide from the code which methods can start unattended and state the rule.
- One run per job at a time: starting a second run for a job that has one running returns the running one.
- On startup, recover: a run left `running` by a process that is gone is marked failed with a clear message (keep whatever recovery already exists), and a run left `completed` but not imported is imported.

### Backend: fit scoring

- Record that scoring is under way: set `fit_scoring_started_at` on the job (new nullable column through `ensure_runtime_columns`) and commit before the model call; clear it when the call ends, whatever the outcome. Expose it on the job read model. A value older than a stated limit (longer than the call timeout) counts as not scoring, and a second request while one is under way returns 409 instead of starting another call.
- `POST /jobs/{id}/score-fit` stays synchronous. The request already runs to completion on the server after the browser leaves; say so in the docstring and cover it with a test.

### Backend: activity

- The activity summary includes runs in progress and jobs being scored, so the sidebar can show that work continues.

### Frontend

- Generating a draft and re-running use `start`, then rely on polling. Remove the browser-driven import as the normal path; keep a manual "import again" action for a run that completed but failed to import.
- Any page that shows a job or run picks up work already in progress when it loads: a job with a running run shows the tailoring state and polls until it finishes, then shows the new draft; a job with `fit_scoring_started_at` set shows "Scoring…" and polls until it clears, then shows the score or the previous one. This must hold after navigating away and back, and after a full page reload.
- Submitting revision feedback no longer depends on the run page staying open. Tell the operator the new draft is being generated and that they can leave the page.
- The sidebar activity centre shows in-progress runs and scoring, each linking to its job.
- Polling stops on terminal states and on unmount, and never issues overlapping requests.

## Allowed files

- `backend/app/run_background.py`
- `backend/app/claude_worker.py`
- `backend/app/run_import.py`
- `backend/app/job_fit.py`
- `backend/app/activity.py`
- `backend/app/main.py`
- `backend/app/models.py`
- `backend/app/db.py`
- `backend/app/schemas.py`
- `backend/app/routers/runs.py`
- `backend/app/routers/resume_versions.py`
- `backend/app/routers/jobs.py`
- `backend/app/routers/activity.py`
- `backend/tests/test_run_background.py`
- `backend/tests/test_claude_worker.py`
- `backend/tests/test_run_import.py`
- `backend/tests/test_revision_feedback_api.py`
- `backend/tests/test_job_fit.py`
- `backend/tests/test_jobs.py`
- `backend/tests/test_activity.py`
- `frontend/src/pages/JobDetailPage.tsx`
- `frontend/src/pages/JobsPage.tsx`
- `frontend/src/pages/RunDetailPage.tsx`
- `frontend/src/pages/ResumeVersionDetailPage.tsx`
- `frontend/src/components/jobs/**`
- `frontend/src/components/activity/**`
- `frontend/src/api/index.ts`
- `frontend/src/api/types.ts`
- `frontend/src/styles.css`
- `frontend/src/test/**`
- `docs/contracts/claude_run_directory.md`
- `agent_tasks/205-server-owned-long-running-work.md`
- `agent_tasks/queue.yaml`

## Forbidden files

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

- A job queue, a separate worker process or persistence of queued work across restarts beyond the recovery above.
- Discovery runs and alert checks (they keep their own run records).
- Cancelling a run.

## Constraints on building and testing

- Never invoke the real Claude CLI. Use the worker's dry-run mode (`JOBAPPLY_CLAUDE_DRY_RUN`) or injected fakes, and fake the structured call for scoring.
- Never use the real database, `candidate_context/`, `runs/` or any real resume. Tests and browser checks use a temporary database and run directory with invented data.
- Background threads in tests must be joined or driven deterministically; no sleeps that make the suite flaky.

## Acceptance criteria

- Starting a run and never calling the server again ends with an imported draft.
- Submitting revision feedback and never opening the run page ends with an imported draft.
- Leaving and re-opening the job page during tailoring shows the in-progress state, then the draft.
- Scoring from the Jobs page and opening the job while it runs shows "Scoring…", then the score.
- A second start for the same job, or a second scoring request, does not launch a second call.
- A stale `running` run and a `completed` unimported run are handled at startup.
- Existing run, import, revision and fit tests pass; `invoke` and `import` keep working for existing callers.

## Verification

```bash
python -m pytest backend/tests/test_run_background.py backend/tests/test_claude_worker.py backend/tests/test_revision_feedback_api.py backend/tests/test_job_fit.py backend/tests/test_activity.py
python -m pytest backend/tests
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Keep long-running work going when the page changes (task 205)
```

Do not push.
