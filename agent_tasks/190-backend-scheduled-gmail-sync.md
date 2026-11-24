# 190 — Add opt-in scheduled Gmail sync for applications

## Goal

Gmail sync only runs when clicked. Run it periodically so application statuses update without action.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/contracts/gmail_integration.md`.
- `backend/app/routers/gmail.py` (`sync_applications`).
- `backend/app/scheduler.py` from task 189.

Depends on: `189-backend-scheduled-discovery`.

## Scope

- Extract the sync body from the route into a function callable without a request.
- Register a scheduled job: `enabled` (default false), `interval_minutes` (default 180, minimum 30), exposed through `GET/PUT /gmail/schedule`.
- Skip quietly when Gmail is not connected. Record last run time, result counts and last error in `GET /gmail/status`.

## Allowed files

- `backend/app/routers/gmail.py`
- `backend/app/gmail_sync.py`
- `backend/app/gmail_settings.py`
- `backend/app/main.py`
- `backend/app/schemas.py`
- `backend/tests/test_gmail_schedule.py`
- `backend/tests/test_gmail_sync_applications.py`
- `docs/contracts/gmail_integration.md`
- `agent_tasks/190-backend-scheduled-gmail-sync.md`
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

- Any change to Gmail scopes (read-only stays).
- Frontend controls (follow-up).
- Classification changes (task 191).

## Acceptance criteria

- Disabled by default; no scheduled sync on a fresh database.
- The manual sync endpoint behaves as before.
- A scheduled sync with Gmail disconnected records a skip, not an error.

## Verification

```bash
python -m pytest backend/tests/test_gmail_schedule.py backend/tests/test_gmail_sync_applications.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add opt-in scheduled Gmail sync (task 190)
```

Do not push.
