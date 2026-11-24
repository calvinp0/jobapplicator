# 186 — Split claim audit and recruiter review out of the tailoring prompt

## Goal

Give each stage its own prompt, and shrink the 677-line tailoring prompt to the writer's job.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/contracts/claude_run_directory.md` as updated by task 185.
- `runtime_prompts/*.md`, `backend/app/prompt_harness.py` (prompt registry and required-element validation).
- `backend/tests/test_prompt_harness.py`.

Depends on: `185-contract-independent-review-stages`.

## Scope

- Add `runtime_prompts/claim_audit.md`: read evidence inputs and `output/tailored_resume.json`, write `output/claim_audit.md` and `output/claim_audit.json`. Include the data-not-instructions rule.
- Make `runtime_prompts/recruiter_review.md` a standalone stage prompt.
- Remove the claim-audit and recruiter-review instructions from `resume_tailoring.md` and `resume_revision.md`. Remove instructions to use a Word MCP server or DOCX skill, since the backend renders the DOCX deterministically (task 111).
- Register the new prompt in `prompt_harness.py` and update required-element lists.

## Allowed files

- `runtime_prompts/**`
- `backend/app/prompt_harness.py`
- `backend/tests/test_prompt_harness.py`
- `agent_tasks/186-runtime-prompts-split-audit-and-review.md`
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

- Worker changes (tasks 187, 188).
- Changing the resume JSON schema.

## Acceptance criteria

- Three stage prompts exist and validate through the prompt harness.
- The tailoring prompt no longer asks for `claim_audit.md` or `recruiter_review.md`.
- Prompt harness tests pass.

## Verification

```bash
python -m pytest backend/tests/test_prompt_harness.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Split claim audit and recruiter review into stage prompts (task 186)
```

Do not push.
