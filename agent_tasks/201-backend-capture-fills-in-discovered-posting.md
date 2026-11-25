# 201 — A hand capture fills in a posting discovery already filed

## Goal

When the operator captures a page with the extension and that posting is already in the inbox as an unconfirmed discovered capture, the result today is a second capture. For alert-email and imported LinkedIn postings, which arrive without a description, the hand capture is the step that completes them. Make `POST /captures` fill in the existing row instead of adding one.

## Background

Read these first:

- `docs/adr/014-linkedin-intake-via-alerts-and-import.md` (point 6) and `docs/adr/012-assisted-job-discovery.md` (Consequences: the dedupe gap).
- `docs/adr/005-*` and `docs/adr/007-*` — the auto-confirm rules for a capture the user started.
- `backend/app/routers/captures.py` — `create_capture`, `confirm_capture`, the canonical-URL check.
- `backend/app/discovery.py` — the dedupe key.
- `docs/contracts/browser_extension_capture.md` and `docs/contracts/job_discovery.md`.

Depends on: `199-backend-discovery-import`.

## Scope

- In `create_capture`, before inserting, look for an existing capture with the same `(source_platform, external_job_id)` when the payload has a non-empty `external_job_id`, and otherwise by canonical URL.
- If the match is **unconfirmed and not dismissed** and was filed by software (`ats_board_poll`, `operator_import`, `gmail_job_alert`): update that row with the payload's fields, preferring non-empty incoming values, set `capture_method` to the incoming one, and keep the original `created_at`. Then apply the existing auto-confirm rule to the updated row, because the operator has now seen and started this capture. Return the updated capture with the status code the endpoint already uses.
- If the match is **dismissed**: file nothing new and do not un-dismiss silently. Return the existing capture with a field or status the extension can show as "you dismissed this posting". Decide the exact response in the plan and record it in the contract.
- If the match is already **confirmed** or a `Job` exists: keep today's behaviour for an existing job.
- In `confirm_capture`, if a `Job` with the same key or canonical URL already exists, link to it instead of creating a second `Job` (the gap ADR-012 names).
- No match: behaviour is unchanged.

## Allowed files

- `backend/app/routers/captures.py`
- `backend/app/schemas.py`
- `backend/tests/test_captures.py`
- `backend/tests/test_capture_fill_in.py`
- `docs/contracts/browser_extension_capture.md`
- `docs/contracts/job_discovery.md`
- `agent_tasks/201-backend-capture-fills-in-discovered-posting.md`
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

- Extension or frontend changes; the capture payload shape stays as is.
- Merging two captures that already exist as duplicates.

## Acceptance criteria

- Capturing a posting that exists as an unconfirmed discovered capture leaves one capture, now with the description, and auto-confirms it when complete.
- Capturing a dismissed posting creates nothing and reports the dismissal.
- Confirming a capture whose job already exists creates no second `Job`.
- A capture with no match behaves exactly as before; all existing capture tests pass unchanged.
- Test data is invented.

## Verification

```bash
python -m pytest backend/tests/test_captures.py backend/tests/test_capture_fill_in.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Fill in discovered postings on hand capture (task 201)
```

Do not push.
