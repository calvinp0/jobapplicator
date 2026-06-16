# ADR-011: Per-Job Evidence-Source Selection Persistence

## Status

Proposed

## Context

The Job workspace lets the user choose which evidence sources (filesystem
`fs:` sources and evidence-bank entries) to include when generating a
tailored resume draft. That selection is enforced at run-create time: the
run-create payload carries `evidence_source_ids`, and the backend resolves
each id to a stageable file before invoking the Claude Code worker (see
`backend/app/routers/runs.py`).

Today the evidence-source checkboxes live entirely in ephemeral React state
(`selectedEvidenceSourceIds` in `frontend/src/pages/JobDetailPage.tsx`). The
state is initialised empty on every mount and is not restored when the user
navigates away from the Job workspace and returns. Consequences:

- The user must re-select evidence sources every time they re-open a job,
  even if they always use the same subset for that application.
- After a draft is generated, the checkboxes reset rather than reflecting
  the selection that produced the last run.
- There is no durable record of which evidence sources the user intended to
  associate with a job, independent of any individual run.

This ADR establishes a persisted, per-job evidence-source selection owned
by the backend, which is consistent with the "backend owns the database"
principle stated in `docs/architecture.md`. The selection anchors the
implementation in tasks 157 (backend model and migration), 158 (API), and
159 (frontend wiring).

This ADR does not extend to other per-job UI selections such as the master
resume or LLM provider; those are separate concerns and must not be
conflated here.

## Decision

### Ownership and storage

Each Job row in the database has a persisted evidence-source selection — an
ordered list of opaque evidence-source ids. The backend owns this list. The
frontend must not reconstruct or cache it in application state beyond the
current mount; it fetches the persisted list from the backend when the Job
workspace loads.

Concretely, a new nullable column `evidence_source_ids` (stored as a
JSON-encoded ordered list of strings) is added to the `jobs` table. A `null`
value is equivalent to an empty selection. The exact column type and default
are decided by task 157.

### Restoration on load

When the Job workspace mounts, the frontend reads the persisted
`evidence_source_ids` from the job detail response and uses it to initialise
the checkbox state. The backend exposes this list on the existing job detail
endpoint (or a lightweight dedicated route, decided by task 158). The
persisted selection is the UI's source of truth for what checkboxes are
ticked.

### Editable before and after generation

The selection remains editable throughout the lifetime of the job. Any
change to the checkboxes — whether made before generating a first draft,
between drafts, or after a draft has been approved — is written back to the
backend immediately (for example, on checkbox toggle, or on an explicit
"Save selection" interaction, with the exact UX decided by task 159). The
backend updates `jobs.evidence_source_ids` in response.

There is no coupling between editing the selection and triggering a new
draft. The two actions are independent: the user may update the selection
without generating a new draft, and may generate a new draft without
changing the selection.

### Run-create integration

When the user triggers draft generation, the frontend sends the
currently-selected ids as `evidence_source_ids` in the run-create payload,
exactly as it does today. The backend's run-create logic is not changed by
this ADR: it continues to resolve ids to stageable files, stage them under
`runs/<run_id>/input/`, and invoke the worker (ADR-004, ADR-006). The
persisted selection provides the initial checkbox values; the run-create
payload is derived from those values at the moment of submission.

### Stale id tolerance

Stored ids are opaque evidence-source identifiers — either filesystem `fs:`
ids or database evidence-bank ids. The backend does not guarantee that a
stored id still resolves to a live source; evidence banks and files may be
deleted after the selection is saved. Consumers — both the frontend checkbox
renderer and the run-create resolver — must tolerate stale ids gracefully:

- The frontend silently omits any stored id that does not appear in the
  current list of available sources. It does not treat a missing source as
  an error; it treats it as an unchecked, unavailable source.
- The run-create resolver (already written defensively in
  `backend/app/routers/runs.py`) skips ids it cannot resolve and records
  only the resolved subset in `run.evidence_source_ids`.

Stale ids are not purged from `jobs.evidence_source_ids` automatically; they
are retained so that if a source is restored or re-imported the selection
is recovered without any user action.

## Rationale

**Why backend-owned rather than frontend-persisted (e.g., localStorage).**
The architecture places all durable state in the backend database
(`docs/architecture.md`: "Backend: FastAPI service that owns the database").
Persisting selection in `localStorage` would create a second source of truth
that can desync across devices, browser profiles, or after a browser
data-clear. A backend column is the natural home for data that should survive
navigation and outlast the browser session.

**Why a column on `jobs` rather than a join table.** The selection is a
single list attribute of a job, not a many-to-many relationship with its own
lifecycle columns. A JSON column avoids an extra join and keeps the
read/write surface small for the initial implementation. If ordering or
per-entry metadata becomes important in a later ADR, a join table migration
is straightforward.

**Why the selection is independent of individual runs.** A run's
`evidence_source_ids` records which sources were actually staged for that
specific generation (a run-level fact). The job's `evidence_source_ids`
records the user's current intent for what to include in the next generation
(a job-level fact). Conflating the two would require the frontend to inspect
the most recent run to recover the user's intended selection — fragile, and
wrong when the user wants a different selection for the next draft.

**Why stale ids are tolerated rather than validated.** Eager validation
(purging ids on source deletion) would require the backend to update
`jobs.evidence_source_ids` on every evidence-source delete, coupling two
unrelated operations. Lazy tolerance keeps deletion simple and defers
recovery to the consumer, which already needs to handle the empty-selection
and no-source-found cases.

## Consequences

- Task 157 adds a nullable `evidence_source_ids` JSON column to the `jobs`
  table and writes a migration.
- Task 158 exposes the persisted selection in the job detail API response
  and adds a write endpoint (or extends the job-update endpoint) so the
  frontend can persist checkbox changes.
- Task 159 wires the frontend: initialises the `selectedEvidenceSourceIds`
  state from the fetched job data rather than from an empty default, and
  writes back to the backend on selection changes.
- The run-create flow is unchanged. `evidence_source_ids` in the run-create
  payload continues to be derived from the frontend checkbox state at the
  moment of submission, which is now initialised from the persisted value.
- Evidence-constraint rules from ADR-004 are unaffected. The persisted
  selection is a UI convenience; the substantive constraint — that concrete
  claims must be supported by staged source material — is enforced by the
  worker and runtime prompts, not by this ADR.
- ADR-006's per-run snapshot model is preserved. Each run still receives its
  own `runs/<run_id>/input/` snapshot copied from the resolved sources at
  run-create time; the persisted selection only determines which ids are
  submitted in the run-create payload.
- Deleting an evidence source does not require a migration or a cascade
  update on `jobs.evidence_source_ids`. Frontend and run-create resolver
  handle stale ids gracefully.

## Alternatives Considered

- **Store the selection in `localStorage` or a frontend session store.**
  Rejected. Creates a second source of truth outside the backend database,
  in conflict with the architecture. State can desync across browsers or be
  lost on a browser data-clear.
- **Derive the last selection from the most recent run's `evidence_source_ids`.**
  Rejected. A run's evidence list is a historical record of what was staged
  for that run. It may differ from what the user wants for the next run
  (they may have deselected a source since). Recovering intent from history
  is fragile and incorrect when the user's intent has changed.
- **Persist via a separate `job_evidence_source_selections` join table.**
  Considered. More flexible if per-selection metadata (ordering, timestamps,
  notes) is ever needed. Rejected for now: the selection is a single list
  attribute and a JSON column is sufficient. A migration to a join table
  remains an option if requirements grow.
- **Validate and purge stale ids eagerly on evidence-source deletion.**
  Rejected. Introduces a cascade write dependency between the
  evidence-source-delete path and the job-update path. Lazy tolerance is
  cheaper and the consumer-side handling is already needed regardless.

## Notes

- This ADR is bounded by ADR-004 (Evidence-Constrained Resume Tailoring) and
  ADR-006 (Candidate Context as Source Material). The evidence-constraint
  invariant and the per-run snapshot model are both preserved by this design.
- The downstream implementation tasks are 157 (model/migration), 158 (API),
  and 159 (frontend). This ADR locks the model; those tasks implement it.
- Persisting other per-job UI selections (master resume choice, LLM provider)
  is explicitly out of scope. If those selections warrant persistence, they
  require a separate ADR.
