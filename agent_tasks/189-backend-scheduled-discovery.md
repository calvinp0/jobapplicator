# 189 — Add opt-in scheduled discovery polling

## Goal

Let discovery run on its own while the backend is up, so new postings are waiting in the inbox instead of needing a button press.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/012-assisted-job-discovery.md` — polling is off by default and rate-limited.
- `backend/app/main.py` — application startup; there is currently no background work in the backend.
- `backend/app/discovery.py` from task 174.

Depends on: `174-backend-discovery-run`.

## Scope

- Add `backend/app/scheduler.py`: a small in-process periodic runner started from the FastAPI lifespan and stopped cleanly on shutdown. It must be reusable, because task 190 schedules Gmail sync with it.
- Add discovery schedule settings under `app_settings`: `enabled` (default false) and `interval_minutes` (default 360, minimum 60), exposed through `GET/PUT /discovery/schedule`.
- A scheduled run records `trigger = "scheduled"`. A run never overlaps another run; a tick that arrives while one is active is skipped and logged.
- The scheduler must not start under pytest unless a test starts it explicitly (guard with an environment variable, default off in `backend/tests/conftest.py`).

## Allowed files

- `backend/app/scheduler.py`
- `backend/app/main.py`
- `backend/app/discovery_settings.py`
- `backend/app/routers/discovery.py`
- `backend/app/schemas.py`
- `backend/tests/test_scheduler.py`
- `backend/tests/test_discovery_schedule.py`
- `backend/tests/conftest.py`
- `agent_tasks/189-backend-scheduled-discovery.md`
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

- A schedule control in the UI (follow-up).
- Gmail scheduling (task 190).
- Running when the backend process is not up (no system cron or service unit).

## Acceptance criteria

- With the schedule disabled, no discovery run is ever triggered automatically.
- An interval below 60 minutes is rejected with HTTP 422.
- A test using a fake clock shows one run per interval and no overlapping runs.
- Shutdown stops the runner without leaving a live thread.

## Verification

```bash
python -m pytest backend/tests/test_scheduler.py backend/tests/test_discovery_schedule.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add opt-in scheduled discovery polling (task 189)
```

Do not push.
