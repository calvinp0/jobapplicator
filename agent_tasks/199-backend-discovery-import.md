# 199 — Import externally found postings into the Discover inbox

## Goal

Give the operator one local endpoint that takes a list of postings found outside the app (for example by a Claude Code session using a LinkedIn MCP server) and files the new ones as unconfirmed captures, exactly as a discovery run does.

## Background

Read these first:

- `docs/adr/014-linkedin-intake-via-alerts-and-import.md` and `docs/adr/012-assisted-job-discovery.md`.
- `docs/contracts/job_discovery.md` (import shapes written by task 198).
- `backend/app/discovery.py` — filter, dedupe, cap, `DiscoveryRun`, `_RUN_LOCK`.
- `backend/app/job_boards.py` — `NormalizedPosting`.
- `backend/app/routers/discovery.py`, `backend/app/schemas.py`, `backend/app/url_canonicalizer.py`.
- `backend/tests/test_discovery_run.py` for the test pattern (including how it avoids the conftest module-reload trap).

Depends on: `198-adr-linkedin-intake-via-alerts-and-import`.

## Scope

- Add `POST /discovery/import`. Body: `source_label` (short free text, for the run record) and `postings`, a list of at most 200 items with `source_platform`, `external_job_id`, `title`, `external_url` (all required) and `company`, `location`, `description_text`, `posted_at` (optional).
- Validate strictly: `external_url` must be `http` or `https`; lengths capped to the capture columns; `description_text` capped at the size discovery already uses; unknown fields rejected. A bad item rejects the whole request with 422 and files nothing.
- For `source_platform` `linkedin`, `external_job_id` must be the numeric job id; reject anything else. Canonicalize the URL with the existing canonicalizer so tracking parameters are dropped.
- Reuse the discovery pipeline: the saved filters apply, dedupe is on `(source_platform, external_job_id)` against captures (dismissed included) and jobs and then on canonical URL, and `max_new_per_run` caps the result. Do not duplicate that logic; refactor `discovery.py` so both callers share it.
- File each new posting as a `JobCapture` with `capture_method` `operator_import` and `user_confirmed = false`. Never call the auto-confirm path.
- Record a `DiscoveryRun` with trigger `import` and counts for received, filtered, duplicate and new. Share the run lock so an import and a board run cannot interleave; a busy lock returns the same response a second board run gets.
- The endpoint makes no outbound request of any kind.

## Allowed files

- `backend/app/discovery.py`
- `backend/app/routers/discovery.py`
- `backend/app/schemas.py`
- `backend/app/models.py`
- `backend/app/db.py`
- `backend/tests/test_discovery_import.py`
- `backend/tests/test_discovery_run.py`
- `docs/contracts/job_discovery.md`
- `agent_tasks/199-backend-discovery-import.md`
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

- Any code that talks to LinkedIn or to an MCP server.
- Fetching a posting's page to fill in a missing description.
- Frontend (task 202).

## Acceptance criteria

- A valid import files only new postings, as unconfirmed `operator_import` captures, and returns a run record with correct counts.
- Importing the same list twice files nothing the second time.
- A posting that matches a dismissed capture or an existing job is counted as a duplicate.
- A posting excluded by the saved filters is counted as filtered.
- One invalid item gives 422 and no rows are written.
- Existing discovery-run tests pass; board-run behaviour is unchanged.
- No test makes a network request. Test data is invented (Example Corp, example.com).

## Verification

```bash
python -m pytest backend/tests/test_discovery_import.py backend/tests/test_discovery_run.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add operator import of discovered postings (task 199)
```

Do not push.
