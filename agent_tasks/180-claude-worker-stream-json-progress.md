# 180 — Parse Claude stream output for real progress and usage

## Goal

The worker pipes plain text to `run.log` and fakes liveness with a heartbeat. Claude Code can emit a structured event stream in print mode. Use it to show what the run is actually doing and to record turns, duration and reported cost.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `backend/app/claude_worker.py`, `backend/app/provider_trace.py`.
- `docs/contracts/claude_run_directory.md` — `run.log`, `progress/progress.log`, `provider_trace.json`.
- `claude --help` for `--output-format` and its `stream-json` requirements.

Depends on: `166-isolate-claude-worker-invocation`.

## Scope

- Launch the Claude Code provider with the streaming JSON output format (confirm the exact flags, including any companion flag print mode requires).
- Add `backend/app/claude_stream.py`: a tolerant line parser that turns events into (a) readable `run.log` lines (assistant text, tool name plus target file), and (b) a final summary: result status, turn count, duration, token usage, reported cost.
- Keep the raw stream in `run_raw.jsonl` in the run directory.
- Write a user-facing progress line when a tool call writes a file under `output/`.
- Add the summary to the tailoring step of `provider_trace.json`.
- Unknown or malformed lines are kept in the raw file and never fail the run. Keep the heartbeat as a fallback.

## Allowed files

- `backend/app/claude_stream.py`
- `backend/app/claude_worker.py`
- `backend/app/llm_providers.py`
- `backend/app/provider_trace.py`
- `backend/tests/test_claude_stream.py`
- `backend/tests/test_claude_worker.py`
- `backend/tests/test_provider_trace.py`
- `docs/contracts/claude_run_directory.md`
- `agent_tasks/180-claude-worker-stream-json-progress.md`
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

- Frontend display of usage (follow-up).
- Changing providers other than Claude Code.

## Acceptance criteria

- A fixture stream produces the expected log lines and summary.
- A stream with garbage lines still completes and records the raw lines.
- `run.log` contains no raw JSON event lines.
- The existing log and progress API tests still pass.

## Verification

```bash
python -m pytest backend/tests/test_claude_stream.py backend/tests/test_claude_worker.py backend/tests/test_provider_trace.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Parse Claude stream output for progress and usage (task 180)
```

Do not push.
