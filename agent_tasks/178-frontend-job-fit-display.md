# 178 — Show fit score, verdict, and reasons on jobs

## Goal

Make fit visible where the operator decides what to work on next.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `frontend/src/pages/JobsPage.tsx`, `JobDetailPage.tsx`, `frontend/src/components/dashboard/**`.
- `docs/product/frontend_cockpit_ux.md`.

Depends on: `177-backend-job-fit-scoring`.

## Scope

- Jobs list: a fit column (score and verdict badge), sortable, with 'Not scored' and a score action.
- Job detail: a fit card with reasons, dealbreakers hit, and matched and missing requirements; a re-score button.
- Show a warning before generating a resume for a job whose verdict is `skip`; do not block it.

## Allowed files

- `frontend/src/pages/JobsPage.tsx`
- `frontend/src/pages/JobDetailPage.tsx`
- `frontend/src/components/jobs/**`
- `frontend/src/components/dashboard/**`
- `frontend/src/api/client.ts`
- `frontend/src/api/types.ts`
- `frontend/src/styles.css`
- `frontend/src/test/**`
- `agent_tasks/178-frontend-job-fit-display.md`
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

- Fit in the Discover inbox (needs capture scoring first).
- Backend changes.

## Acceptance criteria

- Scored and unscored jobs both render correctly.
- Sorting by fit puts unscored jobs last.
- A 502 from scoring shows the backend message and leaves the old score visible.

## Verification

```bash
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Show job fit score and reasons (task 178)
```

Do not push.
