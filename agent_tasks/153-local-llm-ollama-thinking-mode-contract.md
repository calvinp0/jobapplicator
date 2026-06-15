# 153 — Document the Ollama thinking-mode contract and JSON-probe outcome vocabulary

## Goal

Make the Ollama thinking-mode behavior explicit and reviewable before the
backend changes that implement it land. Operators currently cannot tell, from
the docs alone, when JobApplicator sends the native top-level `think: false`
flag, what the diagnostic store should report about a structured call, or what
a raw JSON API probe is expected to prove. This task writes a single contract
that names the request-side behavior (which `thinking_mode` values send
`think: false`), the per-call outcome vocabulary (content returned, thinking
returned, content parsed as JSON, budget exhausted by thinking, transport
completed but schema failed), and the purpose of the operator JSON probe.
Implementation tasks 154–157 reference this contract so the builder, reviewer,
and operator share one description.

## Background

Read these before changing anything:

- `docs/adr/009-llm-provider-selection.md` — local LLM is opt-in for low-risk
  preflight tasks only; it never drives the `auto` tailoring flow and must
  never fail a run. The contract must stay consistent with this boundary.
- `docs/llm_providers.md` — the existing **Reasoning control (`thinking_mode`)**
  and **Schema validation and fallback** sections. This is where local LLM
  runtime behavior is already documented; the new contract complements it.
- `backend/app/local_llm.py` — the payload-build block (around lines 1652–1719):
  note that `think: false` is sent **only** when
  `thinking_mode == THINKING_MODE_NO_THINKING`, and only for the Ollama-native
  provider; the OpenAI-compatible surface never receives a reasoning flag.
  Note `THINKING_MODE_NO_THINKING` / `THINKING_MODE_STRIP` / `THINKING_MODE_HIDE`,
  `strip_thinking`, `validate_json_payload`, and `LLMCallResult`
  (`ok`, `schema_valid`, `thinking_returned`).
- `backend/app/local_llm_diagnostics.py` — `LocalLLMDiagnosticRecord`
  (`thinking_detected`, `content_detected`, `num_predict`, `fallback_reason`,
  `error`). The contract's outcome vocabulary must map onto fields the
  diagnostics already carry or that tasks 154–155 will add.
- `agent_tasks/149-local-llm-empty-content-suitability-warning.md` and
  `agent_tasks/148-local-llm-diagnostic-stream-accuracy.md` — the most recent
  thinking/content diagnostic work this contract builds on.

## Scope

- Create `docs/contracts/local_llm_thinking_mode.md` documenting, at minimum:
  - **Request contract.** Which `thinking_mode` values cause the Ollama-native
    provider to send top-level `think: false`, that this flag is Ollama-native
    only, and that disabling reasoning is best-effort with `strip_thinking` as
    the reliable backstop.
  - **Outcome vocabulary.** Define the stable labels a structured (schema-
    required) call can resolve to, each with a one-line meaning:
    - `content_returned` — `message.content` was non-empty.
    - `thinking_returned` — `message.thinking` (or an inline `<think>` block)
      was present.
    - `content_parsed_json` — the content parsed as a valid JSON object.
    - `predict_budget_exhausted_by_thinking` — the call stopped on the output
      cap (`num_predict` / `done_reason == "length"`) with thinking present and
      no usable content.
    - `transport_ok_schema_failed` — the request completed at the transport
      level but the result failed the task schema.
  - **JSON probe.** State that an operator-facing raw `/api/chat` probe exists
    (task 156) to prove the above booleans for a single configured model, that
    it sends `think: false`, requests `format: "json"`, and never raises or
    mutates persisted config.
  - **Privacy.** Reiterate that diagnostics and the probe never persist raw
    thinking text, content, API keys, or headers (consistent with
    `local_llm_diagnostics.py`).
- Add a short **Ollama thinking-mode contract** subsection (or cross-reference)
  to `docs/llm_providers.md` pointing at the new contract file so the two docs
  do not drift.

## Allowed files

- `docs/contracts/local_llm_thinking_mode.md`
- `docs/llm_providers.md`
- `agent_tasks/153-local-llm-ollama-thinking-mode-contract.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/**`, `frontend/**`, `extension/**`
- `runtime_prompts/**`, `candidate_context/**`, `runs/**`
- `docs/adr/**`, `docs/product_requirements.md`, `docs/architecture.md`
- `docs/contracts/agent_orchestration.md` and any other existing contract file
  (only the new `local_llm_thinking_mode.md` may be added under `docs/contracts/`)

## Out of scope

- Any backend or frontend code change (tasks 154–157 implement the contract).
- Changing `thinking_mode` semantics, the fallback policy, or ADR-009.
- Adding new diagnostic fields (task 154/155) — only describe the vocabulary.

## Acceptance criteria

- `docs/contracts/local_llm_thinking_mode.md` exists and documents the request
  contract, the five outcome labels with meanings, the JSON probe purpose, and
  the privacy rule.
- The doc states that `think: false` is sent only for the Ollama-native
  provider and only under the no-thinking mode, with stripping as the backstop.
- `docs/llm_providers.md` cross-references the new contract.
- The contract does not contradict ADR-009 (local LLM stays opt-in, low-risk,
  fallback-safe).
- No code files are modified.

## Verification

```bash
test -f docs/contracts/local_llm_thinking_mode.md
grep -q "think: false" docs/contracts/local_llm_thinking_mode.md
grep -q "predict_budget_exhausted_by_thinking" docs/contracts/local_llm_thinking_mode.md
grep -q "transport_ok_schema_failed" docs/contracts/local_llm_thinking_mode.md
grep -q "local_llm_thinking_mode" docs/llm_providers.md
```

## Git instructions

Commit message:

```
Document the Ollama thinking-mode contract and JSON-probe outcome vocabulary
```

Do not push.
