# 192 — Generate a cover note and screening answers for an approved resume

## Goal

Most applications ask for more than a resume. Generate an evidence-constrained cover note and answers to common screening questions for an approved resume version.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/004-evidence-constrained-resume-tailoring.md`.
- `backend/app/claude_worker.py` stage runner, `backend/app/routers/resume_versions.py`, `backend/app/resume_export.py`.

Depends on: `188-worker-recruiter-review-stage`.

## Scope

- Add `runtime_prompts/application_packet.md` and register it in the prompt harness.
- Add `POST /resume-versions/{id}/packet` (approved versions only), accepting an optional list of screening questions. It runs one worker stage in the version's run directory.
- Outputs under `output/packet/`: `cover_note.md` (at most 200 words), `screening_answers.md` (the supplied questions, or a default set: why this role, why this company, work authorization, notice period, salary expectation), and `packet_sources.md` mapping each factual sentence to an evidence file.
- Questions the evidence cannot answer (salary, notice period) get a clearly marked placeholder for the operator, never an invented answer.
- Add `GET /resume-versions/{id}/packet` and include packet files in export.

## Allowed files

- `runtime_prompts/application_packet.md`
- `backend/app/prompt_harness.py`
- `backend/app/application_packet.py`
- `backend/app/claude_worker.py`
- `backend/app/routers/resume_versions.py`
- `backend/app/resume_export.py`
- `backend/app/schemas.py`
- `backend/tests/test_application_packet.py`
- `backend/tests/test_prompt_harness.py`
- `backend/tests/test_resume_export.py`
- `agent_tasks/192-backend-application-packet.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `frontend/**`
- `extension/**`
- `candidate_context/**`
- `runs/**`
- `docs/adr/**`
- `scripts/**`
- `docs/product_requirements.md`
- `docs/architecture.md`
- Anything not listed under Allowed files.

## Out of scope

- Company research from the web.
- Auditing the packet with the claim auditor (follow-up).
- Frontend (task 193).

## Acceptance criteria

- An unapproved version returns HTTP 409.
- A dry run writes the three packet files and they appear in the export.
- The default question set marks salary and notice period as operator placeholders.

## Verification

```bash
python -m pytest backend/tests/test_application_packet.py backend/tests/test_prompt_harness.py backend/tests/test_resume_export.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Add application packet generation (task 192)
```

Do not push.
