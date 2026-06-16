# 159 — Remember each job's evidence-source selection in the workspace

## Goal

Make the Job workspace remember which evidence sources are selected. Today
`selectedEvidenceSourceIds` in `JobDetailPage.tsx` is transient React state
that starts empty and is lost on navigation, so after generating the first
draft the user's evidence choices disappear when they leave and return.
Wire the page to the per-job evidence-selection API (task 158) so the
ticked sources are restored on load, kept ticked after a draft is
generated, and persisted whenever the user changes them — while remaining
fully editable for the next generation.

## Background

Read these first:

- `docs/adr/011-per-job-evidence-selection.md` — the decision (task 156).
- `agent_tasks/158-backend-job-evidence-selection-api.md` — the
  `GET`/`PUT /jobs/{job_id}/evidence-selection` endpoints and their
  `{ "evidence_source_ids": [...] }` shape.
- `frontend/src/pages/JobDetailPage.tsx` — current evidence-source state and
  UI: `selectedEvidenceSourceIds` (declared ~line 304), the checkbox list
  (~line 1029–1050), and the two run-create paths (`handleGenerate` ~line
  443 and the Word handoff path ~line 499) that send `evidence_source_ids`.
- `frontend/src/api/index.ts` and `frontend/src/api/types.ts` — where to add
  the `getJobEvidenceSelection` / `setJobEvidenceSelection` API helpers and
  any request/response types. Note the existing tolerant `try/catch` load
  pattern used for `listEvidenceSources` and `getLlmProviderSetting` so a
  missing mock or failed fetch degrades gracefully.
- `frontend/src/test/jobDetailWorkspace.test.tsx`,
  `frontend/src/test/generateResume.test.tsx`, and
  `frontend/src/test/jobDetailResumeVersions.test.tsx` — existing tests and
  mocks for this page.

## Scope

- Add API helpers `getJobEvidenceSelection(jobId)` and
  `setJobEvidenceSelection(jobId, ids)` in `frontend/src/api/index.ts`, with
  matching types in `frontend/src/api/types.ts`.
- On Job workspace load, fetch the stored selection and initialize
  `selectedEvidenceSourceIds` from it (intersect with the available
  evidence sources for display if convenient, but tolerate stored ids that
  no longer resolve — do not crash). Use the same defensive `try/catch`
  load pattern as the neighboring fetches so older test mocks that omit the
  new export still render the page.
- When the user toggles an evidence-source checkbox, persist the new
  selection via `setJobEvidenceSelection` (debounced or fire-and-forget is
  acceptable; failures must not block the UI). The checkboxes stay the live
  source of truth for what is ticked.
- Ensure the selection remains ticked after a draft generation: generation
  must not clear `selectedEvidenceSourceIds`, and the persisted selection
  reflects whatever was used. The Word-handoff run path keeps the same
  selection.
- Add/adjust tests: returning to the page restores the previously selected
  evidence sources; toggling a source issues the persist call; generating a
  draft leaves the selection ticked; a stored id that no longer resolves
  does not break rendering.

## Allowed files

- `frontend/src/pages/JobDetailPage.tsx`
- `frontend/src/api/index.ts`
- `frontend/src/api/types.ts`
- `frontend/src/test/**`
- `agent_tasks/159-frontend-remember-job-evidence-selection.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `frontend/src/pages/**` other than `JobDetailPage.tsx`
- `docs/adr/**`
- `docs/product_requirements.md`
- `docs/architecture.md`

## Out of scope

- Backend model, schema, or endpoint changes (tasks 157, 158).
- Persisting the selected master resume or LLM provider (possible later
  task) — only evidence sources are remembered here.
- Auto-seeding a brand-new job's selection from a prior run's
  `metadata.json`; the stored selection (empty until first edit/generation)
  is the source of truth.
- Restyling the evidence-source list beyond what is needed to wire state.

## Acceptance criteria

- Loading a Job whose evidence selection was previously saved shows those
  evidence sources ticked.
- Toggling an evidence-source checkbox persists the updated selection via
  the API; a failed persist call does not break the page.
- After generating a draft, the previously selected evidence sources remain
  ticked and editable for the next generation.
- A stored id that no longer resolves to an available source does not crash
  the page.
- New/updated tests cover restore-on-return, persist-on-toggle,
  stays-ticked-after-generate, and the stale-id case, and all pass.
- `cd frontend && npm test -- --run` and `cd frontend && npm run build`
  both pass.

## Verification

```bash
cd frontend && npm test -- --run
cd frontend && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Remember each job's evidence-source selection in the workspace (task 159)
```

Do not push.
