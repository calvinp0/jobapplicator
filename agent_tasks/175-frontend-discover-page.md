# 175 — Add Discover page: watchlist, filters, run now, review inbox

## Goal

Give the operator one screen to manage the company watchlist, trigger a discovery run, and triage what it found.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/product/frontend_cockpit_ux.md` and `docs/frontend_redesign.md` — design system and tone.
- `frontend/src/pages/CapturesPage.tsx` and `CaptureDetailPage.tsx` — the existing confirm flow to reuse.
- `frontend/src/layout/Layout.tsx` and `frontend/src/App.tsx` — navigation and routes.
- `docs/contracts/job_discovery.md`.

Depends on: `174-backend-discovery-run`.

## Scope

- Add `frontend/src/pages/DiscoverPage.tsx` at `/discover`, linked from the sidebar.
- Watchlist section: add a source by pasting a board URL, toggle enabled, delete, show last polled time and last error.
- Filters section: include keywords, exclude keywords, locations, remote toggle.
- 'Find new jobs' button calls `POST /discovery/run`, shows progress, then a per-source summary (fetched, filtered, duplicate, new, error).
- Inbox section: unconfirmed, undismissed captures whose method is `ats_board_poll`, newest first, each with title, company, location, a link to the posting, and Confirm and Dismiss actions. Confirm uses the existing capture confirm endpoint.
- Add the API client functions and types in `frontend/src/api/`.

## Allowed files

- `frontend/src/pages/DiscoverPage.tsx`
- `frontend/src/components/discover/**`
- `frontend/src/api/client.ts`
- `frontend/src/api/types.ts`
- `frontend/src/api/index.ts`
- `frontend/src/App.tsx`
- `frontend/src/layout/Layout.tsx`
- `frontend/src/styles.css`
- `frontend/src/test/discoverPage.test.tsx`
- `frontend/src/test/routes.test.tsx`
- `frontend/src/test/appShell.test.tsx`
- `agent_tasks/175-frontend-discover-page.md`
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

- Fit scores in the inbox (task 178).
- Scheduling controls (task 189).
- Backend changes.

## Acceptance criteria

- A source can be added from a pasted URL and appears in the watchlist; a 422 shows the backend message.
- Running discovery shows the per-source summary and refreshes the inbox.
- Confirm removes the item from the inbox and it appears under Jobs; Dismiss removes it without creating a job.
- The empty states explain what to do first (add a company board).

## Verification

```bash
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Add Discover page for watchlist and discovered-job triage (task 175)
```

Do not push.
