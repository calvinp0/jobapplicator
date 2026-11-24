# 181 — Run tailoring in a background queue instead of the HTTP request

## Goal

`POST /runs/{id}/invoke` executes the whole Claude run inside the request. Add a background queue so a run can be started and polled, several jobs can be queued in a row, and runs interrupted by a restart are not left `running`.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `backend/app/routers/runs.py` (`invoke_run`), `backend/app/claude_worker.py`, `backend/app/db.py` (session handling).
- `backend/app/routers/activity.py` — how in-flight runs are surfaced.

Depends on: `165-claude-worker-timeout`.

## Scope

- Add `backend/app/run_queue.py`: an in-process FIFO with one worker thread by default (`JOBAPPLY_RUN_CONCURRENCY`, default 1). Each job opens its own database session.
- Add `POST /runs/{id}/enqueue`, returning HTTP 202 with the run in status `queued`. Enqueuing a run that is already queued or running returns HTTP 409.
- Keep `POST /runs/{id}/invoke` working unchanged for existing callers.
- On startup, mark any run left in `queued` or `running` as `failed` with `interrupted by backend restart`.
- Expose queue position on the run read model.

## Allowed files

- `backend/app/run_queue.py`
- `backend/app/routers/runs.py`
- `backend/app/main.py`
- `backend/app/schemas.py`
- `backend/app/models.py`
- `backend/app/db.py`
- `backend/tests/test_run_queue.py`
- `agent_tasks/181-backend-run-queue.md`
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

- Frontend adoption (task 182).
- A persistent or multi-process queue.
- Cancelling a run.

## Acceptance criteria

- Enqueue returns in well under a second while a fake slow binary is still running.
- Two enqueued runs execute one after the other with concurrency 1.
- A run left `running` in the database is `failed` after startup recovery.
- The synchronous invoke endpoint still passes its existing tests.

## Verification

```bash
python -m pytest backend/tests/test_run_queue.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Run tailoring in a background queue (task 181)
```

Do not push.
