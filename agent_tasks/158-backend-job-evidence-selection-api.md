# 158 — Add backend API to read and update a job's evidence selection

## Goal

Expose the per-job evidence selection added in task 157 over HTTP so the
frontend can restore the ticked evidence sources when a Job workspace
loads and persist the user's edits. This task adds two endpoints on the
jobs router — read the current selection and replace it — backed by the
`Job` column and schemas from task 157.

## Background

Read these first:

- `docs/adr/011-per-job-evidence-selection.md` — the decision (task 156):
  backend-owned, restored on load, editable across generations, stale ids
  tolerated.
- `agent_tasks/157-backend-job-evidence-selection-model.md` — the column,
  normalization, and `JobEvidenceSelectionRead` / `JobEvidenceSelectionUpdate`
  schemas this task consumes.
- `backend/app/routers/jobs.py` — the existing jobs router (`/jobs`,
  `/jobs/{job_id}`); add the new sub-routes here. The router is already
  registered in `backend/app/main.py`, so no wiring change is needed.
- `backend/app/routers/runs.py` — how `evidence_source_ids` are accepted and
  echoed today, for consistent field naming and response shape.
- `backend/tests/test_api.py` — the API test style and fixtures.

## Scope

- Add `GET /jobs/{job_id}/evidence-selection` returning the job's stored
  selection as `{ "evidence_source_ids": [...] }` (empty list when never
  set). Return 404 when the job does not exist.
- Add `PUT /jobs/{job_id}/evidence-selection` accepting
  `{ "evidence_source_ids": [...] }`, replacing the stored selection
  (idempotent full-replace, order preserved), and returning the saved
  value. Return 404 when the job does not exist.
- Accept arbitrary string ids without verifying they resolve to a live
  evidence source (stale ids tolerated per ADR-011). De-duplicate only if
  task 157's normalization already does so; otherwise store as-given.
- Add backend tests covering: GET on a fresh job returns `[]`; PUT then GET
  round-trips an ordered list; PUT replaces a prior selection; PUT with an
  empty list clears it; GET/PUT on an unknown job id returns 404.

## Allowed files

- `backend/app/routers/jobs.py`
- `backend/tests/**`
- `agent_tasks/158-backend-job-evidence-selection-api.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/app/models.py` (owned by task 157)
- `backend/app/schemas.py` (owned by task 157)
- `backend/app/db.py` (owned by task 157)
- `backend/app/routers/runs.py`
- `frontend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `docs/adr/**`
- `docs/product_requirements.md`
- `docs/architecture.md`

## Out of scope

- Adding or changing the `Job` column or schemas (task 157).
- Frontend restore/persist behavior (task 159).
- Validating that ids resolve to existing evidence sources.
- Changing the run-create flow or any other endpoint.

## Acceptance criteria

- `GET /jobs/{job_id}/evidence-selection` returns the stored ids (or `[]`)
  and 404s on an unknown job.
- `PUT /jobs/{job_id}/evidence-selection` full-replaces the selection,
  preserves order, returns the saved value, and 404s on an unknown job.
- An empty-list PUT clears the selection.
- New backend tests cover the round-trip, replace, clear, and 404 cases and
  all pass.
- No model, schema, db, frontend, or doc changes were made.

## Verification

```bash
python -m pytest backend/tests/test_api.py
python -m pytest
```

## Git instructions

Commit locally on the task branch with the message:

```
Add backend API to read and update a job's evidence selection (task 158)
```

Do not push.
