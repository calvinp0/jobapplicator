# 187 — Run the claim audit as a separate worker stage and gate approval on it

## Goal

Implement the independent claim audit stage and the approval gate from ADR-016.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/016-independent-review-stages.md` and the run-directory contract.
- `backend/app/claude_worker.py`, `backend/app/run_directory.py`, `backend/app/run_import.py`, `backend/app/routers/resume_versions.py` (approve endpoint).

Depends on: `186-runtime-prompts-split-audit-and-review`, `180-claude-worker-stream-json-progress`.

## Scope

- Factor the subprocess launch in `claude_worker.py` into a reusable stage runner (same isolation, timeout and stream parsing), then run tailoring followed by the claim-audit stage.
- Stage the audit prompt as `input/claim_audit_prompt.md`; log to `claim_audit.log`.
- Validate `output/claim_audit.json` against the contract schema. A missing or invalid file fails the audit stage and is recorded as `audit_status = "failed"` without discarding the resume.
- Store the audit verdict and unsupported-claim count on the imported resume version.
- Approve endpoint: refuse with HTTP 409 while unsupported claims are unresolved; accept an `override_reason` that is recorded as an application event.
- Add an audit step to the provider trace.

## Allowed files

- `backend/app/claude_worker.py`
- `backend/app/run_directory.py`
- `backend/app/run_import.py`
- `backend/app/models.py`
- `backend/app/db.py`
- `backend/app/schemas.py`
- `backend/app/routers/resume_versions.py`
- `backend/app/provider_trace.py`
- `backend/app/claim_audit.py`
- `backend/tests/test_claim_audit.py`
- `backend/tests/test_claude_worker.py`
- `backend/tests/test_run_import.py`
- `backend/tests/test_run_directory.py`
- `agent_tasks/187-worker-claim-audit-stage.md`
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

- Recruiter review stage (task 188).
- Frontend for the gate (follow-up).
- Auto-revising the resume from audit findings.

## Acceptance criteria

- A run invokes the binary twice, with different prompts, and both logs exist.
- A `needs_changes` audit yields a completed run whose version cannot be approved without an override reason.
- A `pass` audit allows approval as before.
- Dry-run mode writes a valid placeholder audit.

## Verification

```bash
python -m pytest backend/tests/test_claim_audit.py backend/tests/test_claude_worker.py backend/tests/test_run_import.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Run claim audit as a separate stage and gate approval (task 187)
```

Do not push.
