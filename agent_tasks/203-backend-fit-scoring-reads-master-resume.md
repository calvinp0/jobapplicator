# 203 — Fit scoring reads a master resume and refuses placeholder inputs

## Goal

The first real fit score rated the operator `skip` with the reason "the candidate profile is an unfilled TODO". The scorer reads only `candidate_profile.md` and `skills_inventory.md`, while the operator's real background lives in the master resumes. Give the scorer the resume text, and stop it from scoring against placeholder files.

## Background

Read these first:

- `docs/adr/013-claude-cli-structured-tasks.md` — what each structured task may send.
- `backend/app/job_fit.py` and `backend/tests/test_job_fit.py`.
- `backend/app/master_resume_discovery.py` and `backend/app/docx_extract.py` — how master resumes are found and how `.docx` text is extracted.
- `backend/app/routers/jobs.py` (`POST /jobs/{id}/score-fit`) and `backend/app/routers/master_resumes.py`.

Depends on: `177-backend-job-fit-scoring`.

## Scope

- Add master resume text as a scoring input. Use the master resume the job would be tailored from when the job or the settings name one; otherwise the app's default master resume. Decide the exact rule in the plan from how tailoring picks one today, and state it in the module docstring.
- Extract `.docx` and `.md` resumes with the existing extraction code. Skip empty files. Cap the resume text (state the cap) and record truncation in `meta.truncated_inputs` as the other inputs do. Record which resume was used in `meta` by its file name only.
- Keep the rule that a requirement may be marked matched only when a supplied candidate input supports it; the resume now counts as one.
- Treat a placeholder as missing. A candidate file that is empty, or whose only content after its heading is a `TODO` line, is not sent to the model. If the profile, the skills inventory and the resume are all missing or placeholders, return 422 `candidate_context_missing` naming the files, and make no model call. If at least one has content, score with what there is and list the skipped inputs in `meta` so the UI can show them.
- Update the data list for this task in `docs/adr/013-claude-cli-structured-tasks.md` (one entry: resume text now leaves the machine for fit scoring) and describe the task in `docs/llm_providers.md`.
- Raise `MAX_PROMPT_CHARS` only as far as the new input needs.

## Allowed files

- `backend/app/job_fit.py`
- `backend/app/schemas.py`
- `backend/app/routers/jobs.py`
- `backend/tests/test_job_fit.py`
- `backend/tests/test_jobs.py`
- `docs/adr/013-claude-cli-structured-tasks.md`
- `docs/llm_providers.md`
- `agent_tasks/203-backend-fit-scoring-reads-master-resume.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `frontend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `scripts/**`
- `docs/product_requirements.md`
- `docs/architecture.md`
- Anything not listed under Allowed files.

## Out of scope

- Frontend changes (the fit card already shows reasons; showing skipped inputs is a follow-up).
- Scoring against several resumes at once.
- Editing any candidate file.

## Constraints on building and testing

- Never invoke the real Claude CLI; tests inject a fake structured call and fail loudly if a real one is attempted.
- Never open anything in the real `candidate_context/`, `runs/`, the real database or any real resume. Tests point the candidate-context root at a temporary directory with invented files, including an invented `.docx` built in the test.

## Acceptance criteria

- With an invented resume present, its text reaches the prompt and `meta` names the file.
- A `TODO`-only profile is not sent and is listed as skipped; scoring still runs when the resume has content.
- All three inputs missing or placeholders gives 422 and no model call.
- A long resume is cut at the stated cap and reported as truncated.
- Existing fit tests pass; a failed call still leaves the previous result intact.

## Verification

```bash
python -m pytest backend/tests/test_job_fit.py backend/tests/test_jobs.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Score job fit against the master resume (task 203)
```

Do not push.
