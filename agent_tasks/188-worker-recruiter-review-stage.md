# 188 — Run the recruiter review as a separate worker stage

## Goal

Move the recruiter review to its own fresh-context invocation using the stage runner.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/014-independent-review-stages.md`.
- `backend/app/claude_worker.py` stage runner from task 187.

Depends on: `187-worker-claim-audit-stage`.

## Scope

- Run a third stage with `runtime_prompts/recruiter_review.md`, staged as `input/recruiter_review_prompt.md`, logging to `recruiter_review.log`.
- The reviewer reads the job description and tailored resume only, not the audit or change log.
- A failed review stage does not fail the run; record it and surface it in the provider trace.
- Add `JOBAPPLY_SKIP_RECRUITER_REVIEW` to skip the stage.

## Allowed files

- `backend/app/claude_worker.py`
- `backend/app/run_directory.py`
- `backend/app/provider_trace.py`
- `backend/tests/test_claude_worker.py`
- `backend/tests/test_run_directory.py`
- `agent_tasks/188-worker-recruiter-review-stage.md`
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

- Changing the review format.
- Frontend changes.

## Acceptance criteria

- A run invokes three stages in order.
- A failing review stage leaves a completed run with the resume and audit intact.
- With the skip variable set, only two stages run and the run completes.

## Verification

```bash
python -m pytest backend/tests/test_claude_worker.py backend/tests/test_run_directory.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Run recruiter review as a separate stage (task 188)
```

Do not push.
