# 169 — Add a Claude CLI client for schema-validated JSON tasks

## Goal

Add one small module that asks Claude Code for a JSON object matching a schema and returns a validated result. Preflight, fit scoring and email classification all build on it.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/013-claude-cli-structured-tasks.md`.
- `backend/app/local_llm.py` (`LLMCallResult`, `chat_json`) — the result shape callers already understand.
- `backend/app/llm_providers.py` — binary resolution and the isolation flags from task 166.
- `claude --help` for `--json-schema`, `--output-format`, `--tools`, `--model`, `--no-session-persistence`. Confirm the exact output envelope by running one real call before writing the parser.

Depends on: `168-adr-claude-cli-structured-tasks`, `166-isolate-claude-worker-invocation`.

## Scope

- Add `backend/app/claude_structured.py` with `run_structured(task, prompt, schema, *, model=None, timeout=120) -> StructuredResult`.
- Launch the CLI in print mode with the JSON schema, no tools, the isolation flags, and an empty temporary working directory. Deliver the prompt on stdin.
- Remove `ANTHROPIC_API_KEY` from the child environment unless `JOBAPPLY_CLAUDE_ALLOW_API_KEY=1`.
- `StructuredResult` carries `ok`, `data`, `error`, `error_kind` (`binary_missing`, `timeout`, `not_logged_in`, `nonzero_exit`, `invalid_json`, `schema_invalid`), `duration_ms`, `model`, and reported usage when present.
- Validate the returned object against the schema in Python as well; never trust the CLI alone.
- Never raise on any failure. Honour the existing dry-run variable by returning a caller-supplied stub.
- Default model from `JOBAPPLY_CLAUDE_STRUCTURED_MODEL`; when unset use a small, fast model alias. Check the CLI's accepted aliases rather than hardcoding a dated model id.

## Allowed files

- `backend/app/claude_structured.py`
- `backend/tests/test_claude_structured.py`
- `backend/requirements.txt`
- `backend/pyproject.toml`
- `agent_tasks/169-backend-claude-structured-client.md`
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

- Wiring into preflight (task 170).
- Retries with repair prompts.
- Any HTTP API client.

## Acceptance criteria

- Tests with a fake binary cover success, timeout, non-zero exit, invalid JSON, and schema mismatch.
- A test asserts `ANTHROPIC_API_KEY` is absent from the child environment by default.
- The prompt never appears in argv.
- The commit body records one real call made by hand and the envelope shape observed.

## Verification

```bash
python -m pytest backend/tests/test_claude_structured.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add Claude CLI client for schema-validated JSON tasks (task 169)
```

Do not push.
