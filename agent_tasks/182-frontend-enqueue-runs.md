# 182 — Start tailoring runs through the queue and show queued state

## Goal

Use the background queue from the UI so starting a draft never blocks the page, and show when a run is waiting.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `frontend/src/pages/JobDetailPage.tsx`, `RunDetailPage.tsx`, `frontend/src/lib/workflow.ts`, `frontend/src/api/client.ts`.
- `frontend/src/test/generateResume.test.tsx`, `runDetailPolling.test.tsx`.

Depends on: `181-backend-run-queue`.

## Scope

- Replace calls to the invoke endpoint with the enqueue endpoint.
- Add a `queued` status to the workflow model, status badge, and activity center, with queue position.
- Handle HTTP 409 (already queued or running) by navigating to the existing run rather than showing an error.

## Allowed files

- `frontend/src/pages/JobDetailPage.tsx`
- `frontend/src/pages/RunDetailPage.tsx`
- `frontend/src/pages/RunsPage.tsx`
- `frontend/src/lib/workflow.ts`
- `frontend/src/api/client.ts`
- `frontend/src/api/types.ts`
- `frontend/src/components/ui/StatusBadge.tsx`
- `frontend/src/components/activity/**`
- `frontend/src/test/**`
- `agent_tasks/182-frontend-enqueue-runs.md`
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

- Batch 'generate for all selected jobs' (follow-up).
- Backend changes.

## Acceptance criteria

- Starting a draft returns control immediately and the run page polls to completion.
- A queued run shows its position.
- All existing frontend tests pass.

## Verification

```bash
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Start tailoring runs through the background queue (task 182)
```

Do not push.
