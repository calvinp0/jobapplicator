# 167 — Add an evidence curator that drafts the evidence bank for review

## Goal

Tailoring is evidence-constrained, but `candidate_context/evidence_bank.md`, `candidate_profile.md` and `tailoring_preferences.md` are TODO stubs and several project notes are empty. Add a curator run that reads the operator's real source material and drafts these files for human review. It never overwrites the real files.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/006-candidate-context-as-source-material.md`, `docs/adr/004-evidence-constrained-resume-tailoring.md`.
- `backend/app/evidence_source_discovery.py`, `backend/app/master_resume_discovery.py`, `backend/app/docx_extract.py`.
- `backend/app/claude_worker.py` — the isolated launch from task 166.

Depends on: `166-isolate-claude-worker-invocation`.

## Scope

- Add `scripts/curate_evidence.py` and `backend/app/evidence_curator.py`.
- Inputs: existing candidate-context files, extracted text of resume DOCX files, and optional extra paths given on the command line (for example a repository README or a paper PDF's text).
- Stage inputs into a run-style working directory and launch the worker with a new `runtime_prompts/evidence_curation.md` prompt.
- Outputs go to `candidate_context/_drafts/` only: `evidence_bank.draft.md` (one fact per entry with a source file reference, and metrics quoted exactly), `candidate_profile.draft.md`, and `open_questions.md` (facts the curator could not source).
- Every drafted fact must cite a staged source file. Facts without a source go to `open_questions.md`.
- Add `candidate_context/_drafts/` to `.gitignore`. Register the prompt in `prompt_harness.py`.

## Allowed files

- `scripts/curate_evidence.py`
- `backend/app/evidence_curator.py`
- `runtime_prompts/evidence_curation.md`
- `backend/app/prompt_harness.py`
- `backend/tests/test_evidence_curator.py`
- `backend/tests/test_prompt_harness.py`
- `.gitignore`
- `docs/install.md`
- `agent_tasks/167-evidence-curator-drafts.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `frontend/**`
- `extension/**`
- `candidate_context/**`
- `runs/**`
- `docs/adr/**`
- `docs/product_requirements.md`
- `docs/architecture.md`
- Anything not listed under Allowed files.

## Out of scope

- Writing to any non-draft candidate-context file.
- A UI for reviewing drafts.
- Fetching anything from the network.

## Acceptance criteria

- A dry run writes the three draft files and touches nothing else under `candidate_context/`.
- A test asserts the curator refuses to write outside `_drafts/`.
- The script prints the draft paths and a reminder that promotion is manual.

## Verification

```bash
python -m pytest backend/tests/test_evidence_curator.py backend/tests/test_prompt_harness.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add evidence curator that drafts the evidence bank (task 167)
```

Do not push.
