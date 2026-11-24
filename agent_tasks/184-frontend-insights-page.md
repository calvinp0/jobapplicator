# 184 — Add Insights page for skill gaps

## Goal

Show the skill-gap aggregation as a ranked list the operator can act on.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `frontend/src/App.tsx`, `frontend/src/layout/Layout.tsx`, `frontend/src/components/ui/**`.

Depends on: `183-backend-skill-gap-insights`.

## Scope

- Add `frontend/src/pages/InsightsPage.tsx` at `/insights`, linked from the sidebar.
- Ranked gaps: skill, jobs asking for it, required count, links to example jobs.
- A strengths list beside it.
- State how many jobs the view is based on and how many are unscored, with a link to score them.

## Allowed files

- `frontend/src/pages/InsightsPage.tsx`
- `frontend/src/components/insights/**`
- `frontend/src/App.tsx`
- `frontend/src/layout/Layout.tsx`
- `frontend/src/api/client.ts`
- `frontend/src/api/types.ts`
- `frontend/src/styles.css`
- `frontend/src/test/**`
- `agent_tasks/184-frontend-insights-page.md`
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

- Charts.
- Backend changes.

## Acceptance criteria

- The page renders ranked gaps and strengths from a mocked response.
- With fewer than five scored jobs it shows a 'small sample' note.

## Verification

```bash
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Add Insights page for skill gaps (task 184)
```

Do not push.
