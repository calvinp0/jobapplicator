# 202 — Discover page: check job-alert emails and show where a posting came from

## Goal

Let the operator pull LinkedIn job-alert postings into the inbox from the Discover page, and see for each inbox row whether it came from a watched board, an alert email or an import.

## Background

Read these first:

- `docs/adr/014-linkedin-intake-via-alerts-and-import.md`.
- `docs/contracts/job_discovery.md` (endpoints `POST /discovery/alerts/check`, run trigger values).
- `frontend/src/pages/DiscoverPage.tsx`, `frontend/src/components/discover/**`, `frontend/src/api/index.ts`, `frontend/src/api/types.ts`.
- `frontend/src/test/discoverPage.test.tsx`.

Depends on: `200-backend-gmail-job-alert-intake`, `201-backend-capture-fills-in-discovered-posting`.

## Scope

- Add a "Check job-alert emails" action beside "Find new jobs". It calls `POST /discovery/alerts/check`, shows a busy state, then the same run summary. Only one of the two actions can run at a time.
- When Gmail is not connected (409), show a short message with a link to the Gmail card in Settings, not a raw error.
- Fix the existing gap while here: a network-level failure of either action shows a plain sentence, not the browser's "Failed to fetch".
- In the inbox, show a source label per row from `capture_method`: "Watched board", "Job alert email", "Imported". Rows without a description say so and offer "Open posting" (the external URL, new tab, `rel="noopener noreferrer"`), with a hint that capturing the page with the extension fills it in.
- In the run history, label runs by trigger (manual, import, alert check).
- Do not add a UI for import; it is an API for the operator's own tools.

## Allowed files

- `frontend/src/pages/DiscoverPage.tsx`
- `frontend/src/components/discover/**`
- `frontend/src/api/index.ts`
- `frontend/src/api/types.ts`
- `frontend/src/styles.css`
- `frontend/src/test/discoverPage.test.tsx`
- `agent_tasks/202-frontend-discover-alerts-and-sources.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `docs/**`
- `scripts/**`
- Anything not listed under Allowed files.

## Out of scope

- Scheduling.
- Any call from the browser to LinkedIn or Gmail.

## Acceptance criteria

- The alert check runs, shows progress and a summary, and refreshes the inbox.
- Gmail-not-connected and network failures show readable messages.
- Each inbox row shows its source; rows without a description show the hint and the external link.
- Keyboard and screen-reader behaviour matches the existing Discover sections (labelled buttons, status announced).
- Existing Discover tests pass.

## Verification

```bash
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Add job-alert check and source labels to Discover (task 202)
```

Do not push.
