# 193 — Show and generate the application packet from the resume version page

## Goal

Let the operator generate, read and copy the cover note and screening answers next to the approved resume.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `frontend/src/pages/ResumeVersionDetailPage.tsx`, `frontend/src/components/ResumeDownloadActions.tsx`.

Depends on: `192-backend-application-packet`.

## Scope

- Add a packet panel to the resume version page: optional screening-questions input, a generate button, progress, and rendered results.
- A copy-to-clipboard button per section and per answer.
- Highlight operator placeholders so they are not pasted by accident.

## Allowed files

- `frontend/src/pages/ResumeVersionDetailPage.tsx`
- `frontend/src/components/packet/**`
- `frontend/src/api/client.ts`
- `frontend/src/api/types.ts`
- `frontend/src/styles.css`
- `frontend/src/test/**`
- `agent_tasks/193-frontend-application-packet.md`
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

- Editing packet text in the app.
- Backend changes.

## Acceptance criteria

- The panel is hidden for unapproved versions.
- Generated sections render and copy correctly.
- Placeholders are visually distinct.

## Verification

```bash
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Add application packet panel (task 193)
```

Do not push.
