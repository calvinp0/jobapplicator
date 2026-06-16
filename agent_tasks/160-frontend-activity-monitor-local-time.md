# Task 160 — Fix Activity monitor relative-time parsing

## Goal

Make the Activity monitor (the activity center popover and sidebar
"Recent" list) show a correct, glanceable "time since" label for runs and
events. A run that has *just* started must read `just now`, not `3h ago`.
Today the activity rows parse backend timestamps with a raw `new Date(...)`,
which JavaScript interprets as **local** time for the timezone-less strings
the backend emits, so a freshly-started item appears several hours old to any
non-UTC user.

## Background

Read these first:

- `docs/architecture.md` — frontend/backend split and the local-first MVP shape.
- `docs/contracts/agent_orchestration.md` — task/queue/worktree contract.
- `agent_tasks/planning_guidelines.md` — builder role and verification rules.
- `frontend/src/lib/workflow.ts` — in particular `parseTimestamp()` (≈ lines
  47–75) and its docstring, which explains exactly why the backend emits
  tz-less UTC strings and why callers must normalize by appending `Z`. This is
  the project's established, documented convention; the backend serialization
  is intentional and must **not** be changed by this task.
- `frontend/src/components/activity/ActivityItem.tsx` — the component to fix.
- `frontend/src/components/activity/ActivityPopover.tsx` and
  `frontend/src/components/activity/SidebarActivityCenter.tsx` — read-only
  context for how `ActivityItem` is rendered (do not edit them).

## Scope

- In `frontend/src/components/activity/ActivityItem.tsx`, fix `elapsedLabel()`
  so it parses the timestamp through the shared `parseTimestamp()` helper from
  `../../lib/workflow` instead of `new Date(startedAt)`. The current direct
  `new Date(startedAt).getTime()` (≈ line 12) is the bug.
- Preserve the existing label vocabulary and thresholds: `just now`, `Nm ago`,
  `Nh ago`, `Nd ago`, and `null` when the timestamp is missing/unparseable or
  the computed difference is negative.
- Add a focused unit test at `frontend/src/test/activityItem.test.tsx` that
  renders/exercises `ActivityItem` (or the exported component) with a
  timezone-less `started_at` produced "moments ago" and asserts the label is
  `just now` — i.e. it must NOT render an `Nh ago` label. Include at least one
  case for a genuinely older timestamp (e.g. `Nm ago` / `Nh ago`) so the
  thresholds stay covered.

## Allowed files

- `frontend/src/components/activity/ActivityItem.tsx`
- `frontend/src/test/activityItem.test.tsx`
- `agent_tasks/160-frontend-activity-monitor-local-time.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `frontend/src/lib/workflow.ts` (use the existing helper as-is; do not change it)
- `frontend/src/pages/DashboardPage.tsx` (task 161)
- `frontend/src/components/GmailEvidence.tsx` (task 162)
- `backend/**` (the tz-less serialization is the documented convention)
- `docs/adr/**`, `docs/product_requirements.md`, `docs/architecture.md`
- Any other `frontend/src/test/*` file besides `activityItem.test.tsx`

## Out of scope

- Changing how the backend serializes timestamps (do not append `Z` server-side).
- Reworking the activity feed API, the popover, or the sidebar layout.
- Touching the dashboard or Gmail evidence formatters (separate tasks).
- Changing the label wording or thresholds beyond fixing the parse.

## Acceptance criteria

- `elapsedLabel()` parses via `parseTimestamp()`; there is no raw
  `new Date(<backend timestamp>)` left in `ActivityItem.tsx`.
- A timezone-less `started_at` representing the current instant renders
  `just now` (not `Nh ago`).
- Missing/invalid timestamps still yield no meta line (the function returns
  `null` and the row omits `.activity-item-meta`).
- The new test fails against the old `new Date(...)` implementation and passes
  against the fix.
- `cd frontend && npm test -- --run` and `cd frontend && npm run build` pass.

## Verification

```bash
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with exactly:

```
Fix activity monitor relative time for tz-less timestamps (task 160)
```

Do not push.
