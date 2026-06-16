# Task 161 — Fix Dashboard in-flight-run and recent-activity timestamps

## Goal

Make the Dashboard show correct, locale-aware times. The **IN-FLIGHT RUNS**
section must display each run's true start time in the user's local system
time, and the **Recent activity** timeline must read `just now` for an item
that just happened rather than `3h ago`. Both currently parse backend
timestamps with a raw `new Date(...)`, which JavaScript treats as **local**
time for the timezone-less strings the backend emits — so the displayed
absolute time is wrong and freshly-created items look hours old to any
non-UTC user.

## Background

Read these first:

- `docs/architecture.md` — frontend/backend split and the local-first MVP shape.
- `docs/contracts/agent_orchestration.md` — task/queue/worktree contract.
- `agent_tasks/planning_guidelines.md` — builder role and verification rules.
- `frontend/src/lib/workflow.ts` — in particular `parseTimestamp()` (≈ lines
  47–75) and its docstring, which documents that the backend intentionally
  emits tz-less UTC strings and that callers must normalize by appending `Z`.
  Reuse this helper; do not change the backend or the helper.
- `frontend/src/pages/DashboardPage.tsx` — the page to fix. The two buggy
  helpers are `formatTimestamp()` (≈ lines 25–28, used by IN-FLIGHT RUNS) and
  `formatRelative()` (≈ lines 30–43, used by the Recent activity section).
- `frontend/src/test/dashboardPage.test.tsx` — existing dashboard tests to
  extend.

## Scope

- In `frontend/src/pages/DashboardPage.tsx`:
  - Fix `formatTimestamp()` so the absolute time shown for in-flight runs is
    derived from `parseTimestamp(value)` before calling `toLocaleString()`.
    The instant must be parsed as UTC (tz-less → append `Z`) so the rendered
    local time is correct; fall back to `"—"` when the value is missing or
    unparseable.
  - Fix `formatRelative()` so it parses via `parseTimestamp(value)` instead of
    `new Date(value)`. Preserve the existing vocabulary and thresholds
    (`just now`, `Nm ago`, `Nh ago`, `Nd ago`, then a locale date past ~14
    days) and the `"—"` empty-state.
- Extend `frontend/src/test/dashboardPage.test.tsx` with at least:
  - a case proving a just-created in-flight run's start time renders the
    expected local time for a tz-less timestamp (not shifted by the UTC
    offset), and
  - a case proving a tz-less "moments ago" activity timestamp renders
    `just now`, not `Nh ago`.

## Allowed files

- `frontend/src/pages/DashboardPage.tsx`
- `frontend/src/test/dashboardPage.test.tsx`
- `agent_tasks/161-frontend-dashboard-inflight-run-local-time.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `frontend/src/lib/workflow.ts` (use the existing helper as-is; do not change it)
- `frontend/src/components/activity/ActivityItem.tsx` (task 160)
- `frontend/src/components/GmailEvidence.tsx` (task 162)
- `backend/**` (the tz-less serialization is the documented convention)
- `docs/adr/**`, `docs/product_requirements.md`, `docs/architecture.md`
- Any other `frontend/src/test/*` file besides `dashboardPage.test.tsx`

## Out of scope

- Changing how the backend serializes timestamps (do not append `Z` server-side).
- Restructuring the dashboard layout, the in-flight runs query, or the
  activity feed API.
- Touching the activity-center or Gmail evidence formatters (separate tasks).
- Changing the relative-time vocabulary or thresholds beyond fixing the parse.

## Acceptance criteria

- Both `formatTimestamp()` and `formatRelative()` parse via `parseTimestamp()`;
  no raw `new Date(<backend timestamp>)` remains in `DashboardPage.tsx`.
- An in-flight run created at the current instant shows its correct local
  start time (consistent with `Date.toLocaleString()` applied to the UTC
  instant), not a value off by the viewer's UTC offset.
- A tz-less "moments ago" activity item renders `just now`.
- Empty/`null` timestamps still render `"—"`.
- The new tests fail against the old `new Date(...)` implementation and pass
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
Fix dashboard in-flight and recent timestamps for tz-less values (task 161)
```

Do not push.
