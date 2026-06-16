# 155 — Move Local LLM Settings explanations into hover callouts

## Goal

In the Local LLM (experimental) Settings section, stop showing each
setting's explanation as an always-visible helper paragraph. Instead,
attach the explanation (and what its options mean) to the setting's name
via the `SettingInfo` callout component from task 154, so the explanation
appears in a callout box when the user hovers or focuses the setting name
(e.g. "Reasoning mode"). This declutters the section while keeping every
explanation one hover away.

## Background

Read these first:

- `docs/architecture.md` and `docs/product_requirements.md` — product and
  frontend framing for Settings.
- `agent_tasks/154-settings-hover-callout-component.md` — the
  `SettingInfo` component this task consumes, including its props,
  hover/focus behavior, and `data-testid`s.
- `frontend/src/components/ui/index.ts` — confirm how `SettingInfo` is
  exported.
- `frontend/src/pages/SettingsPage.tsx` — the Local LLM (experimental)
  section (the block beginning at the `<h3>Local LLM (experimental)</h3>`
  heading, roughly lines 952–1409). This is the only settings section in
  scope. Note which settings currently carry an explanatory
  `<p className="settings-helper">`: Local LLM endpoint, JobApplicator
  context budget, Ollama context length (`num_ctx`), Max output tokens,
  Reasoning mode, and Reasoning output handling — plus the
  provider-conditional notes for OpenAI-compatible and model listing.
- `frontend/src/test/localLlmSettings.test.tsx` and
  `frontend/src/test/llmProviderSettings.test.tsx` — existing tests that
  assert on this section. Any assertion that relies on the explanation
  text being directly visible must be updated to reveal the callout first
  (hover/focus) before asserting.

## Scope

- For each setting in the Local LLM (experimental) section that currently
  has an explanatory `settings-helper` paragraph describing the setting
  or its options, render the setting name through `SettingInfo` (task 154)
  and move that explanatory content into the callout body. At minimum:
  - Local LLM endpoint (including the provider-conditional Ollama vs
    OpenAI-compatible guidance)
  - JobApplicator context budget
  - Ollama context length (`num_ctx`)
  - Max output tokens
  - Reasoning mode (the option-meaning text for Off / Allowed)
  - Reasoning output handling (Strip / Hide / No thinking)
- Preserve the existing rich markup (`<code>`, `<strong>`, conditional
  provider text) inside the callout bodies — the wording does not change,
  only where it is displayed.
- Remove the now-redundant inline `settings-helper` paragraphs that were
  moved into callouts. Keep the `data-testid` notes that carry runtime
  state rather than static explanation as-is unless they are pure
  explanations of a setting; specifically, do **not** convert dynamic
  status/feedback messages (`models-empty`, `models-error`, `models-unsupported`,
  pull progress/results, the small-context `role="alert"` warning, the
  `openai-context-note`) into callouts — those are stateful notices, not
  setting explanations. Use judgment: a paragraph that explains "what this
  field is / what its options mean" belongs in a callout; a paragraph that
  reports current state stays inline.
- Keep the section visually coherent: each affected setting shows its name
  with the info affordance, and the form still validates and submits
  exactly as before (no behavior, state, or API changes).
- Update `frontend/src/test/localLlmSettings.test.tsx` (and
  `llmProviderSettings.test.tsx` if affected) so assertions about moved
  explanations reveal the callout first, and add at least one assertion
  that the "Reasoning mode" explanation is presented via a hover/focus
  callout rather than being visible by default.

## Allowed files

- `frontend/src/pages/SettingsPage.tsx`
- `frontend/src/test/localLlmSettings.test.tsx`
- `frontend/src/test/llmProviderSettings.test.tsx`
- `agent_tasks/155-local-llm-settings-hover-callouts.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `frontend/src/components/ui/**` (the component is delivered by task 154;
  do not modify it here)
- `frontend/src/styles.css` (callout styling is owned by task 154)
- Any other `frontend/src/pages/**` page
- `backend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `docs/adr/**`
- `docs/product_requirements.md`
- `docs/architecture.md`

## Out of scope

- The LLM Provider (CLI) section ("Pick which CLI-based provider drives
  the automatic tailoring flow") and every other settings section.
- Changing the wording of any explanation, the form behavior, validation,
  state, or any API/type/contract.
- Adding new settings or new explanatory content.
- Restyling the callout (delivered by task 154).

## Acceptance criteria

- In the Local LLM (experimental) section, the explanations for the
  settings listed in Scope are no longer rendered as always-visible
  helper paragraphs; they appear in a `SettingInfo` callout revealed by
  hovering or focusing the setting name.
- The "Reasoning mode" explanation (including what Off / Allowed mean) is
  reachable via the callout on its label and is not visible by default.
- Dynamic/stateful notices in the section remain inline and unchanged.
- The Local LLM settings form still loads, validates, and submits with no
  behavior change; no API, type, or contract changes were made.
- Updated tests pass and assert that a moved explanation (Reasoning mode)
  is revealed via hover/focus rather than shown by default.
- `cd frontend && npm test -- --run` and `cd frontend && npm run build`
  both pass.

## Verification

```bash
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Move Local LLM settings explanations into hover callouts (task 155)
```

Do not push.
