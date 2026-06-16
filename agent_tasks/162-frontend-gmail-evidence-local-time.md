# Task 162 — Fix Gmail evidence timestamp parsing (same tz-less defect)

## Goal

Eliminate the last instance of the "3h ago" timezone defect on the Gmail
evidence surface. `GmailEvidence` formats email `received_at` / link
timestamps with a raw `new Date(...)`, which JavaScript interprets as
**local** time for the timezone-less UTC strings the backend emits — so both
the absolute time and the "N minutes/hours ago" line are shifted by the
viewer's UTC offset. This is the same root cause already fixed for the
activity monitor (task 160) and the dashboard (task 161); this task closes the
remaining copy so the bug class is fully retired.

## Background

Read these first:

- `docs/contracts/agent_orchestration.md` — task/queue/worktree contract.
- `agent_tasks/planning_guidelines.md` — builder role and verification rules.
- `agent_tasks/160-frontend-activity-monitor-local-time.md` and
  `agent_tasks/161-frontend-dashboard-inflight-run-local-time.md` — the sibling
  fixes that establish the pattern (route through `parseTimestamp()`).
- `frontend/src/lib/workflow.ts` — `parseTimestamp()` (≈ lines 47–75) and its
  docstring explaining the backend's intentional tz-less UTC serialization.
  Reuse this helper; do not change the backend or the helper.
- `frontend/src/components/GmailEvidence.tsx` — the component to fix. The buggy
  helpers are the absolute `formatTimestamp` (≈ lines 76–80, `toLocaleString`)
  and `formatRelative` (≈ lines 82–95), both of which call `new Date(value)`
  directly.

## Scope

- In `frontend/src/components/GmailEvidence.tsx`, route both the absolute
  timestamp helper and `formatRelative()` through `parseTimestamp()` from
  `../lib/workflow` instead of `new Date(value)`.
- Preserve the existing output exactly aside from the corrected instant:
  the `"—"` empty/invalid state, and the `just now` / `N minute(s) ago` /
  `N hour(s) ago` / `N day(s) ago` / locale-date vocabulary and thresholds.
- Add or extend a focused test at `frontend/src/test/gmailEvidence.test.tsx`
  that asserts a tz-less "moments ago" timestamp renders `just now` (not
  `N hours ago`) and that a missing value renders `"—"`.

## Allowed files

- `frontend/src/components/GmailEvidence.tsx`
- `frontend/src/test/gmailEvidence.test.tsx`
- `agent_tasks/162-frontend-gmail-evidence-local-time.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `frontend/src/lib/workflow.ts` (use the existing helper as-is; do not change it)
- `frontend/src/components/activity/ActivityItem.tsx` (task 160)
- `frontend/src/pages/DashboardPage.tsx` (task 161)
- `backend/**` (the tz-less serialization is the documented convention)
- `docs/adr/**`, `docs/product_requirements.md`, `docs/architecture.md`
- Any other `frontend/src/test/*` file besides `gmailEvidence.test.tsx`

## Out of scope

- Changing how the backend serializes timestamps (do not append `Z` server-side).
- Reworking the Gmail integration, evidence layout, or status copy.
- Touching the activity-center or dashboard formatters (separate tasks).
- Changing the relative-time vocabulary or thresholds beyond fixing the parse.

## Acceptance criteria

- Both Gmail evidence time helpers parse via `parseTimestamp()`; no raw
  `new Date(<backend timestamp>)` remains in `GmailEvidence.tsx`.
- A tz-less "moments ago" timestamp renders `just now`, not `N hours ago`.
- Missing/invalid timestamps still render `"—"`.
- The test fails against the old `new Date(...)` implementation and passes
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
Fix Gmail evidence timestamps for tz-less values (task 162)
```

Do not push.
