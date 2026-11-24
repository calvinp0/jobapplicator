# 164 — Fix failing worker heartbeat test

## Goal

`backend/tests/test_run_progress.py::test_worker_heartbeat_emits_lines_when_claude_is_silent` fails on main (seen 2026-11-24 in the `job_env` environment; 862 other tests passed before the run stopped at this first failure). Find the cause and fix it so the backend suite is green before further worker changes.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `backend/tests/test_run_progress.py` and `backend/tests/conftest.py`.
- `backend/app/claude_worker.py` — `_run_heartbeat`, `_heartbeat_interval_seconds`, `invoke_claude_run`.

## Scope

- Reproduce the failure and identify whether it is a timing race in the test, a real heartbeat defect, or interference from preflight or local configuration.
- Fix the cause. If the test depends on wall-clock timing, make it deterministic rather than widening sleeps.
- Run the full backend suite without stop-on-first-failure and fix any other failure that shares this cause. Report unrelated failures in the commit body instead of fixing them here.

## Allowed files

- `backend/tests/test_run_progress.py`
- `backend/tests/conftest.py`
- `backend/app/claude_worker.py`
- `agent_tasks/164-fix-worker-heartbeat-test.md`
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

- Any behaviour change to the heartbeat beyond what the fix needs.
- Refactoring the worker.

## Acceptance criteria

- The named test passes 20 consecutive times.
- The full backend suite passes.

## Verification

```bash
for i in $(seq 20); do python -m pytest backend/tests/test_run_progress.py -q || exit 1; done
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Fix failing worker heartbeat test (task 164)
```

Do not push.
