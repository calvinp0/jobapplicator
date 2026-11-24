# 179 — Add preflight provider setting and move local LLM to a legacy section

## Goal

Reflect ADR-013 in Settings: choose the preflight provider in one place, and stop presenting the unavailable local model as a primary feature.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `frontend/src/pages/SettingsPage.tsx`, `LocalLlmMonitorPage.tsx`, `frontend/src/layout/Layout.tsx`.
- `frontend/src/components/ProviderTrace.tsx`.
- `docs/adr/013-claude-cli-structured-tasks.md`.

Depends on: `170-preflight-via-claude-cli`.

## Scope

- Add a 'Preflight analysis' control to the Claude / LLM settings card with the three provider options and one line explaining each.
- Move the local LLM settings into a collapsed 'Legacy: local model' group. No behaviour change inside it.
- Remove the Local LLM Monitor from primary navigation; keep its route and link to it from the legacy group.
- Show `Claude Code` as the provider label for preflight steps in the run trace.

## Allowed files

- `frontend/src/pages/SettingsPage.tsx`
- `frontend/src/layout/Layout.tsx`
- `frontend/src/components/ProviderTrace.tsx`
- `frontend/src/api/client.ts`
- `frontend/src/api/types.ts`
- `frontend/src/test/**`
- `agent_tasks/179-frontend-preflight-provider-and-legacy-local-llm.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/**`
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

- Deleting local LLM pages or tests.
- Backend changes.

## Acceptance criteria

- The preflight provider can be changed and persists across reload.
- Local LLM settings remain reachable and their existing tests pass (updated only for the disclosure).
- The sidebar no longer lists the Local LLM Monitor.

## Verification

```bash
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Add preflight provider setting and legacy local LLM section (task 179)
```

Do not push.
