# 165 — Add a hard timeout to the Claude worker subprocess

## Goal

`invoke_claude_run` calls `process.wait()` with no bound, so a hung Claude process leaves a run in `running` forever and blocks the request that started it. Add a timeout that stops the process and fails the run with a clear reason.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/contracts/claude_run_directory.md`.
- `backend/app/claude_worker.py` — the subprocess block in `invoke_claude_run`.

Depends on: `164-fix-worker-heartbeat-test`.

## Scope

- Add `JOBAPPLY_CLAUDE_TIMEOUT_SECONDS` (default 1800; 0 disables).
- On expiry: terminate the process, escalate to kill after a 10 second grace period, stop the heartbeat, mark the run `failed` with `claude timed out after <N>s`, and still write the provider trace.
- Write a `jobapply:` line to `run.log` and a user-facing line to `progress/progress.log`.
- Document the variable in `docs/contracts/claude_run_directory.md`.

## Allowed files

- `backend/app/claude_worker.py`
- `backend/tests/test_claude_worker.py`
- `docs/contracts/claude_run_directory.md`
- `agent_tasks/165-claude-worker-timeout.md`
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

- Changing how the process is launched (task 166).
- Background execution (task 181).

## Acceptance criteria

- A fake binary that sleeps past a 1 second timeout produces a `failed` run within about 12 seconds.
- No child process survives the test.
- A run that finishes in time behaves exactly as before.

## Verification

```bash
python -m pytest backend/tests/test_claude_worker.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add a hard timeout to the Claude worker subprocess (task 165)
```

Do not push.
