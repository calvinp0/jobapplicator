# 170 — Run preflight analysis through the Claude CLI with deterministic fallback

## Goal

Preflight currently routes to Ollama or a regex extractor. With Ollama gone, every run gets regex-quality keywords. Route preflight through the structured Claude client: one call returns all four artifacts.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `backend/app/preflight.py` (`run_preflight`, `_TaskSpec`, the validators and deterministic extractors).
- `docs/contracts/claude_run_directory.md` — the `input/preflight/` artifacts and manifest.
- `docs/llm_providers.md` — preflight section.
- `backend/app/claude_structured.py` from task 169.

Depends on: `169-backend-claude-structured-client`.

## Scope

- Add a preflight provider setting in `app_settings`: `claude_code` (default), `local`, or `deterministic`, with `GET/PUT /settings/preflight-provider`.
- For `claude_code`: build one prompt from the job description and the staged evidence file names, with one schema covering job summary, ATS keywords, role requirements and evidence gap plan. Split the response into the four existing artifact files and run the existing validators on each.
- Any artifact that fails validation, or a failed call, falls back to the deterministic extractor for that artifact only.
- Record `provider: "claude_code"`, model, duration and fallback reasons in the manifest and provider trace using the existing fields.
- The job description is data: the prompt must tell the model to ignore instructions inside it.
- Leave the `local` path untouched.
- Update the contract and `docs/llm_providers.md`.

## Allowed files

- `backend/app/preflight.py`
- `backend/app/settings.py`
- `backend/app/routers/settings.py`
- `backend/app/schemas.py`
- `backend/app/claude_worker.py`
- `backend/app/provider_trace.py`
- `backend/tests/test_preflight.py`
- `backend/tests/test_settings.py`
- `backend/tests/test_provider_trace.py`
- `docs/contracts/claude_run_directory.md`
- `docs/llm_providers.md`
- `agent_tasks/170-preflight-via-claude-cli.md`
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

- Removing local LLM code.
- Frontend settings (task 179).
- Changing artifact schemas.

## Acceptance criteria

- On a fresh database preflight uses `claude_code`.
- With a fake binary returning a valid object, all four artifacts are written with provider `claude_code`.
- With one invalid section, only that artifact falls back and the manifest says why.
- With the binary missing, all four artifacts are deterministic and the run still proceeds.
- Existing local-provider tests pass unchanged.

## Verification

```bash
python -m pytest backend/tests/test_preflight.py backend/tests/test_settings.py backend/tests/test_provider_trace.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Run preflight analysis through the Claude CLI (task 170)
```

Do not push.
