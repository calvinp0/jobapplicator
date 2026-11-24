# 174 — Add discovery run: poll watchlist, filter, dedupe, create captures

## Goal

Make 'find me new jobs' a single backend action: poll every enabled source, keep postings that pass the filters, skip ones already seen, and file the rest as unconfirmed captures for the operator to review.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/contracts/job_discovery.md`.
- `backend/app/routers/captures.py` — capture creation and auto-confirm rules (task 054). Discovered captures must never be auto-confirmed.
- `backend/app/job_boards.py` and `backend/app/discovery_settings.py` from tasks 173 and 172.

Depends on: `172-backend-discovery-sources-and-filters`, `173-backend-ats-board-fetchers`.

## Scope

- Add `backend/app/discovery.py` with `run_discovery(db, *, source_ids=None) -> DiscoveryRunResult`.
- For each enabled source: fetch, apply filters (case-insensitive include and exclude keywords against title and description, location match or `remote_ok`), then dedupe against existing `JobCapture` and `Job` rows by canonical URL, then by (`source_platform`, `external_job_id`).
- Create a `JobCapture` for each new posting with `capture_method = "ats_board_poll"`, `source_platform` set to the provider, and `user_confirmed = False`.
- Respect `max_new_per_run`; record how many postings were cut off by it.
- Add a `DiscoveryRun` model recording start and end time, trigger (`manual` or `scheduled`), and per-source counts: fetched, filtered out, duplicate, created, error.
- A failing source records its error on the source and in the run; other sources still run.
- Add `POST /discovery/run` (optional `source_ids`), `GET /discovery/runs`, and `GET /discovery/runs/{id}` to `routers/discovery.py`.

## Allowed files

- `backend/app/discovery.py`
- `backend/app/models.py`
- `backend/app/schemas.py`
- `backend/app/routers/discovery.py`
- `backend/tests/test_discovery_run.py`
- `agent_tasks/174-backend-discovery-run.md`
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

- Scheduling (task 189).
- Fit scoring of discovered postings (task 177).
- Any frontend work (task 175).

## Acceptance criteria

- Running discovery twice against the same fixture board creates captures only the first time.
- A posting matching an exclude keyword is counted as filtered and creates no capture.
- A posting whose canonical URL matches an existing `Job` is counted as duplicate.
- One failing source does not prevent captures from another source in the same run.
- No discovered capture is confirmed or turned into a `Job` without the existing confirm endpoint.

## Verification

```bash
python -m pytest backend/tests/test_discovery_run.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add discovery run that files new postings as captures (task 174)
```

Do not push.
