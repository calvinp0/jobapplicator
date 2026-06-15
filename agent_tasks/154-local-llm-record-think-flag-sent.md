# 154 — Record whether JobApplicator sent top-level `think: false`

## Goal

Give operators proof of the request-side half of the thinking-mode contract:
whether JobApplicator actually sent the Ollama-native top-level `think: false`
flag for a given structured call. Today `think: false` is added to the payload
only when `thinking_mode == THINKING_MODE_NO_THINKING` and only for the
Ollama-native provider, but nothing records that decision, so a diagnostic
reader cannot distinguish "model ignored `think: false`" from "we never sent
it". This task captures the sent/derived `think` value on the diagnostic record
(and the call result) without changing when the flag is sent.

## Background

Read these before changing anything:

- `docs/contracts/local_llm_thinking_mode.md` (task 153) — the request contract
  this task instruments. Use its wording for any new field docstrings.
- `backend/app/local_llm.py` — the payload-build block around lines 1652–1693
  where `payload["think"] = False` is set for the Ollama-native no-thinking
  case, and `diagnostics_store.create_request(...)` around lines 1734–1748.
  Note `THINKING_MODE_NO_THINKING`, `PROVIDER_OLLAMA`, and `LLMCallResult`.
- `backend/app/local_llm_diagnostics.py` — `LocalLLMDiagnosticRecord`,
  `LocalLLMDiagnosticStore.create_request`, and the existing boolean fields
  (`num_ctx_sent`, `thinking_detected`, `content_detected`). Mirror the
  `num_ctx_sent` pattern for the new flag.
- `backend/tests/test_local_llm.py` — existing payload-construction and
  diagnostics tests.
- `docs/llm_providers.md` — the **Reasoning control (`thinking_mode`)** section.

## Scope

- Add a tri-state/boolean field to `LocalLLMDiagnosticRecord` and the
  `create_request` signature recording the `think` flag the request carried —
  e.g. `think_disabled_sent: bool` (true only when top-level `think: false` was
  added to the payload). Leave it false for the OpenAI-compatible provider and
  for non-`no_thinking` modes, matching when the payload flag is actually set.
- Populate the field from the payload-build site in `local_llm.py` so the
  recorded value is derived from the same condition that sets
  `payload["think"] = False` (do not duplicate the condition; compute it once
  and use it for both the payload and the diagnostic call).
- Surface the same fact on `LLMCallResult` (e.g. a `think_disabled_sent`
  field) so a caller / probe (task 156) can read it without inspecting the
  diagnostic store.
- Include the field in the diagnostics snapshot serialization so the admin
  monitor endpoint exposes it (no UI change here — that is task 157).
- Update `docs/llm_providers.md` to note that the diagnostic record and call
  result report whether `think: false` was sent.

## Allowed files

- `backend/app/local_llm.py`
- `backend/app/local_llm_diagnostics.py`
- `backend/tests/**`
- `docs/llm_providers.md`
- `agent_tasks/154-local-llm-record-think-flag-sent.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/app/routers/**` (the probe endpoint is task 156)
- `backend/app/preflight.py`, `backend/app/schemas.py`, `backend/app/settings.py`
- `frontend/**`, `runtime_prompts/**`, `candidate_context/**`, `runs/**`,
  `extension/**`
- `docs/adr/**`, `docs/product_requirements.md`, `docs/architecture.md`
- `docs/contracts/**`

## Out of scope

- Outcome-label classification (`content_parsed_json`,
  `predict_budget_exhausted_by_thinking`, `transport_ok_schema_failed`) — task 155.
- The raw JSON probe endpoint — task 156.
- Any UI surfacing — task 157.
- Changing *when* `think: false` is sent or the `thinking_mode` semantics.

## Acceptance criteria

- A structured Ollama-native call in `no_thinking` mode records
  `think_disabled_sent = True` on both the diagnostic record and the
  `LLMCallResult`; the actual payload still carries `think: false`.
- An Ollama-native call in `strip_thinking` / `hide_thinking` mode records
  `think_disabled_sent = False` and sends no `think` flag.
- An OpenAI-compatible call always records `think_disabled_sent = False` and
  never sends a `think` flag.
- The diagnostics snapshot includes the new field.
- `docs/llm_providers.md` documents the new field.
- New tests in `backend/tests/test_local_llm.py` cover the three cases above.
- `python -m pytest` passes.

## Verification

```bash
python -m pytest backend/tests/test_local_llm.py
python -m pytest
```

## Git instructions

Commit message:

```
Record whether JobApplicator sent top-level think:false on local LLM calls
```

Do not push.
