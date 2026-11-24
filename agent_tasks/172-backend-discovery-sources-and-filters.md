# 172 — Add discovery watchlist model, filters, and API

## Goal

Give the backend a place to store which company job boards to watch and which postings are worth surfacing, so later tasks can poll them.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/012-assisted-job-discovery.md` and `docs/contracts/job_discovery.md`.
- `backend/app/db.py` (`ensure_runtime_columns`) — the project has no Alembic; new tables come from `Base.metadata.create_all`, new columns from idempotent `ALTER TABLE`.
- `backend/app/settings.py` and `backend/app/gmail_settings.py` — how JSON config is stored in the `app_settings` key/value table.

Depends on: `171-adr-assisted-job-discovery`.

## Scope

- Add a `DiscoverySource` model (`id`, `provider` in {greenhouse, lever, ashby}, `board_token`, `company_name`, `enabled`, `last_polled_at`, `last_error`, timestamps) with a unique constraint on (`provider`, `board_token`).
- Add `dismissed_at` (nullable datetime) to `JobCapture` via `ensure_runtime_columns`, so a discovered posting can be rejected without becoming a `Job`.
- Add `backend/app/discovery_settings.py` storing the filter record under the `discovery_filters` key: include keywords, exclude keywords, locations, `remote_ok`, and `max_new_per_run` (default 50).
- Add `backend/app/routers/discovery.py` with: `GET/POST /discovery/sources`, `PATCH/DELETE /discovery/sources/{id}`, `GET/PUT /discovery/filters`, and `POST /captures/{id}/dismiss` (in `routers/captures.py`).
- `POST /discovery/sources` accepts either explicit fields or a board URL (for example `https://boards.greenhouse.io/<token>`, `https://jobs.lever.co/<token>`, `https://jobs.ashbyhq.com/<token>`) and derives provider and token from it.
- `GET /captures` gains a `dismissed` query flag; dismissed captures are hidden by default.

## Allowed files

- `backend/app/models.py`
- `backend/app/db.py`
- `backend/app/schemas.py`
- `backend/app/discovery_settings.py`
- `backend/app/routers/discovery.py`
- `backend/app/routers/captures.py`
- `backend/app/main.py`
- `backend/tests/test_discovery_sources.py`
- `backend/tests/test_captures.py`
- `agent_tasks/172-backend-discovery-sources-and-filters.md`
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

- Fetching any board (task 173).
- Running discovery (task 174).
- Any frontend work (task 175).

## Acceptance criteria

- Sources can be created from a board URL or explicit fields, listed, toggled and deleted.
- A duplicate (`provider`, `board_token`) returns HTTP 409.
- An unsupported or unparseable board URL returns HTTP 422 with a message naming the supported providers.
- Filters round-trip through `GET/PUT /discovery/filters` with defaults on a fresh database.
- Dismissing a capture hides it from the default `GET /captures` listing; an existing database upgrades without manual steps.

## Verification

```bash
python -m pytest backend/tests/test_discovery_sources.py backend/tests/test_captures.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add discovery watchlist model, filters, and API (task 172)
```

Do not push.
