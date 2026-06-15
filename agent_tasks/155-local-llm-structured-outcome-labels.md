# 155 — Classify structured local LLM calls into explicit outcome labels

## Goal

Replace the ambiguous "schema validation failed" signal with the explicit
outcome vocabulary defined in the thinking-mode contract, so a diagnostic
reader can tell *why* a structured local LLM call did or did not yield a usable
JSON answer. This task derives, per structured call, the booleans the operator
needs: whether `message.content` was returned, whether `message.thinking` was
returned, whether the content parsed as valid JSON, whether the call burned its
whole `num_predict` budget on thinking, and whether the request completed at the
transport level but failed the task schema. These labels are recorded on the
call result and the diagnostic record, and reused by the probe (task 156).

## Background

Read these before changing anything:

- `docs/contracts/local_llm_thinking_mode.md` (task 153) — the outcome
  vocabulary and exact label names this task must use:
  `content_returned`, `thinking_returned`, `content_parsed_json`,
  `predict_budget_exhausted_by_thinking`, `transport_ok_schema_failed`.
- `agent_tasks/154-local-llm-record-think-flag-sent.md` — the immediately
  preceding task; this builds on the `LLMCallResult` / diagnostic-record fields
  it added.
- `agent_tasks/149-local-llm-empty-content-suitability-warning.md` — the
  thinking-only failure classification and `THINKING_WITHOUT_CONTENT_WARNING`
  already added to `chat_json`. Reuse, do not duplicate, that path.
- `backend/app/local_llm.py` — `chat_json` (around lines 2090–2185),
  `validate_json_payload`, `strip_thinking`, `_extract_thinking`,
  `LLMCallResult`, and `extract_ollama_generation_metrics` /
  `OllamaGenerationMetrics` (around lines 799–862). Note `done_reason` is **not**
  yet captured — capture it (or `eval_count` reaching `num_predict`) to derive
  `predict_budget_exhausted_by_thinking`.
- `backend/app/local_llm_diagnostics.py` — `LocalLLMDiagnosticRecord`
  (`thinking_detected`, `content_detected`, `num_predict`, `eval_count`-style
  metrics, `error`, `fallback_reason`).
- `docs/llm_providers.md` — **Schema validation and fallback** section.

## Scope

- Capture the Ollama-native `done_reason` (e.g. on `OllamaGenerationMetrics`)
  so a stop-on-length condition is observable; leave it `None` for the
  OpenAI-compatible surface, which does not report it.
- Add an outcome classification to the structured `chat_json` path that derives
  the five contract labels from the existing signals (`content` non-empty after
  `strip_thinking`, `thinking_returned`, `validate_json_payload` success,
  `done_reason == "length"` / `eval_count` at the cap with empty content,
  transport `ok` but `schema_valid` false). Represent them as explicit boolean
  fields (or a small struct) on `LLMCallResult`.
- Record the same booleans on `LocalLLMDiagnosticRecord` (and the snapshot
  serialization) and emit a single timeline event naming the resolved outcome
  in human-readable form. Never include raw content or thinking text.
- Keep behavior non-raising and fallback-safe: classification only labels the
  result; it must not change whether the preflight pipeline falls back, nor add
  a second schema retry.
- Update `docs/llm_providers.md` to document the outcome labels and where they
  appear (call result + diagnostic record + timeline event).

## Allowed files

- `backend/app/local_llm.py`
- `backend/app/local_llm_diagnostics.py`
- `backend/tests/**`
- `docs/llm_providers.md`
- `agent_tasks/155-local-llm-structured-outcome-labels.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/app/routers/**` (probe endpoint is task 156)
- `backend/app/preflight.py`, `backend/app/schemas.py`, `backend/app/settings.py`
- `frontend/**`, `runtime_prompts/**`, `candidate_context/**`, `runs/**`,
  `extension/**`
- `docs/adr/**`, `docs/product_requirements.md`, `docs/architecture.md`
- `docs/contracts/**`

## Out of scope

- The operator JSON probe endpoint (task 156) and any UI (task 157).
- Adding a second schema retry or changing the deterministic fallback in
  `preflight.py`.
- Changing the `thinking_mode` request behavior (task 154 owns the request side).

## Acceptance criteria

- A structured call with valid JSON content records `content_returned = True`,
  `content_parsed_json = True`, `transport_ok_schema_failed = False`.
- A thinking-only reply (empty content after stripping, thinking present)
  records `content_returned = False`, `thinking_returned = True`,
  `content_parsed_json = False`, and — when the stop reason was the output cap —
  `predict_budget_exhausted_by_thinking = True`.
- A transport-successful reply whose content fails the schema records
  `transport_ok_schema_failed = True` and `content_parsed_json = False`.
- The booleans appear on both `LLMCallResult` and the diagnostic record, and in
  the diagnostics snapshot; a timeline event names the resolved outcome.
- No raw content or thinking text is recorded; the path never raises.
- `docs/llm_providers.md` documents the labels.
- Tests in `backend/tests/test_local_llm.py` cover each outcome including the
  budget-exhausted-by-thinking case and the transport-ok-schema-failed case.
- `python -m pytest` passes.

## Verification

```bash
python -m pytest backend/tests/test_local_llm.py
python -m pytest
```

## Git instructions

Commit message:

```
Classify structured local LLM calls into explicit outcome labels
```

Do not push.
