# 157 — Add backend model and schema for per-job evidence selection

## Goal

Give each Job durable storage for its evidence-source selection so the Job
workspace can remember which evidence sources were ticked. This task adds
the persistence layer only: a column on the `Job` model holding an ordered
list of evidence-source ids, the lightweight schema(s) used to read and
write that list, and any local-DB migration shim needed for existing
SQLite databases. The HTTP endpoints come in task 158 and the frontend
wiring in task 159.

## Background

Read these first:

- `docs/adr/011-per-job-evidence-selection.md` — the decision this task
  implements (delivered by task 156). The stored value is an ordered list
  of opaque evidence-source ids; stale ids are tolerated.
- `docs/architecture.md` — backend owns the database (local SQLite for MVP).
- `backend/app/models.py` — the `Job` model (around line 145) and the
  existing `ClaudeRun.evidence_bank_id` pattern. Note how nullable columns
  are added so historical rows load unchanged.
- `backend/app/schemas.py` — `JobRead`/`JobCreate` (around line 98–140) and
  the `_ORMModel` base; the existing `evidence_source_ids` list field on
  `ClaudeRunCreate`/`ClaudeRunRead` (around line 337–375) for the shape to
  mirror.
- `backend/app/db.py` — how the local schema is created and any existing
  lightweight column-add / migration helpers for SQLite.
- `backend/tests/` — existing model/schema tests (e.g. `test_api.py`,
  `test_models.py` if present) for the testing style and fixtures.

## Scope

- Add a persisted, nullable column to the `Job` model that stores the
  ordered list of selected evidence-source ids (e.g. a JSON-encoded text
  column `evidence_selection`). Default to an empty list for new rows and
  treat `NULL` (existing rows) as an empty list on read.
- Provide a Python-level accessor or normalization so the stored value is
  always surfaced as a `list[str]` (never `None`) to callers.
- If the project uses a manual SQLite column-add shim in `db.py`, extend it
  so existing local databases gain the new column without a destructive
  reset. Follow the pattern already used for prior additive columns.
- Add the Pydantic schema(s) needed to read and update the selection, for
  use by task 158. At minimum a small `JobEvidenceSelectionRead` and
  `JobEvidenceSelectionUpdate` (each carrying `evidence_source_ids:
  list[str]`). Do not wire any router here.
- Add backend tests covering: the column defaults to `[]`, round-trips an
  ordered id list, normalizes `NULL` to `[]`, and the new schema(s)
  validate a list of strings.

## Allowed files

- `backend/app/models.py`
- `backend/app/schemas.py`
- `backend/app/db.py`
- `backend/tests/**`
- `agent_tasks/157-backend-job-evidence-selection-model.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/app/routers/**` (endpoints are task 158)
- `frontend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `docs/adr/**`
- `docs/product_requirements.md`
- `docs/architecture.md`

## Out of scope

- HTTP endpoints to read/update the selection (task 158).
- Frontend restore/persist behavior (task 159).
- Validating that stored ids resolve to existing evidence sources — stale
  ids are tolerated per ADR-011.
- Persisting any other per-job selection (master resume, provider).

## Acceptance criteria

- `Job` has a persisted, nullable evidence-selection column that stores an
  ordered list of evidence-source ids and is surfaced to Python callers as
  a `list[str]` (empty list for new and pre-existing `NULL` rows).
- Existing local SQLite databases gain the column without a destructive
  reset (migration shim updated if one exists).
- New Pydantic schema(s) for reading and updating the selection exist and
  validate a `list[str]`.
- New backend tests cover default, ordered round-trip, `NULL`→`[]`
  normalization, and schema validation, and all pass.
- No router, frontend, or doc changes were made.

## Verification

```bash
python -m pytest backend/tests
python -m pytest
```

## Git instructions

Commit locally on the task branch with the message:

```
Add backend model and schema for per-job evidence selection (task 157)
```

Do not push.
