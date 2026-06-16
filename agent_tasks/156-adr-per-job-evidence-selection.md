# 156 — Add ADR-011 for per-job evidence-source selection persistence

## Goal

Record the design decision that each Job remembers its evidence-source
selection. Today the evidence-source checkboxes on the Job workspace live
only in transient frontend state (`selectedEvidenceSourceIds` in
`JobDetailPage.tsx`), so the selection is lost the moment the user
navigates away. This ADR establishes that the selection is durable,
per-job state owned by the backend (consistent with the "backend owns the
database" architecture), is restored when the user returns to the job, and
remains editable for subsequent draft generations. It anchors the
implementation tasks 157 (model), 158 (API), and 159 (frontend wiring).

## Background

Read these first:

- `docs/architecture.md` — the backend owns the database; the Claude Code
  worker boundary; the candidate-context / evidence-source model.
- `docs/product_requirements.md` — resume tailoring is evidence-constrained;
  the MMVP workflow (capture → generate → review → submit).
- `docs/adr/000-template.md` — the ADR format to follow.
- `docs/adr/004-evidence-constrained-resume-tailoring.md` and
  `docs/adr/006-candidate-context-as-source-material.md` — how evidence
  sources feed a run; reference these for context.
- `docs/adr/008-revision-feedback-flow.md` and
  `docs/adr/010-application-status-timeline.md` — recent ADRs to match in
  tone and structure.
- `backend/app/routers/runs.py` and `backend/app/routers/evidence_sources.py`
  — how `evidence_source_ids` are currently resolved at run-create time and
  echoed back from `metadata.json`.
- `frontend/src/pages/JobDetailPage.tsx` — the current transient selection
  state, to describe the problem the ADR resolves.

## Scope

- Add `docs/adr/011-per-job-evidence-selection.md` following the ADR
  template (Status, Context, Decision, Consequences, and references to
  related ADRs).
- The decision must state, at minimum:
  - Each Job has a persisted evidence-source selection (an ordered list of
    evidence-source ids) owned by the backend.
  - The selection is restored when the Job workspace loads and remains
    editable; modifying it before or after a draft generation updates the
    persisted selection.
  - Draft generation continues to send the currently-selected ids in the
    run-create payload; the persisted selection is the UI's source of
    truth for what is ticked, independent of any individual run.
  - Stored ids are opaque evidence-source ids (filesystem `fs:` ids or DB
    evidence-bank ids); the backend does not guarantee that a stored id
    still resolves to an existing source (sources can be deleted), so
    consumers tolerate stale ids gracefully.
- Cross-reference ADR-004 and ADR-006 so the evidence-constrained tailoring
  intent stays coherent.

## Allowed files

- `docs/adr/011-per-job-evidence-selection.md`
- `agent_tasks/156-adr-per-job-evidence-selection.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/**`
- `frontend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `docs/product_requirements.md`
- `docs/architecture.md`
- Any existing ADR file other than the new `011-` file.

## Out of scope

- Implementing the model, API, or frontend (tasks 157, 158, 159).
- Changing how runs consume evidence sources.
- Persisting any other per-job UI selection (master resume, LLM provider)
  — those may be a later task and must not be conflated here.

## Acceptance criteria

- `docs/adr/011-per-job-evidence-selection.md` exists and follows the ADR
  template structure.
- The ADR states that the evidence-source selection is durable, per-job,
  backend-owned, restored on load, editable across generations, and that
  stale ids are tolerated.
- The ADR references ADR-004 and ADR-006.
- No product code or other ADRs are modified.

## Verification

```bash
test -f docs/adr/011-per-job-evidence-selection.md
grep -q ADR-004 docs/adr/011-per-job-evidence-selection.md
grep -q ADR-006 docs/adr/011-per-job-evidence-selection.md
grep -qi "per-job" docs/adr/011-per-job-evidence-selection.md
```

## Git instructions

Commit locally on the task branch with the message:

```
Add ADR-011 for per-job evidence-source selection persistence (task 156)
```

Do not push.
