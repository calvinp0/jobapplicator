# 195 — Prefill application form text fields on a user click

## Blocker

Blocked on an operator decision. `docs/adr/015-application-form-prefill.md` must be changed from Proposed to Accepted by the operator, and `docs/product_requirements.md` amended as that ADR describes, before this task may be dispatched. If the ADR is rejected, leave this task blocked.

## Goal

Implement click-to-prefill for Greenhouse, Lever and Ashby application forms within the accepted ADR-015 boundary.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/015-application-form-prefill.md` (must be Accepted).
- `docs/contracts/browser_extension_capture.md`, `extension/src/**`.

Depends on: `194-adr-proposal-application-form-prefill`, `192-backend-application-packet`, `176-extension-capture-beyond-linkedin`.

## Scope

- Add a 'Prefill this form' popup action, enabled only on recognized application pages.
- Fetch the applicant fields and packet answers for the matching job from the local backend (add a read-only endpoint `GET /applications/{id}/prefill`).
- Fill text inputs and textareas only, highlight each filled field, and show a summary of what was and was not filled.
- Never trigger submit, navigation, or file inputs. Add a test asserting no click or submit event is dispatched.

## Allowed files

- `extension/src/**`
- `extension/tests/**`
- `extension/fixtures/**`
- `extension/manifest.json`
- `extension/manifest.firefox.json`
- `backend/app/routers/applications.py`
- `backend/app/schemas.py`
- `backend/tests/test_applications.py`
- `docs/contracts/browser_extension_capture.md`
- `agent_tasks/195-extension-application-form-prefill.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `frontend/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `docs/adr/**`
- `scripts/**`
- `docs/product_requirements.md`
- `docs/architecture.md`
- Anything not listed under Allowed files.

## Out of scope

- LinkedIn Easy Apply.
- File attachment.
- Multi-page form navigation.

## Acceptance criteria

- Fixture forms for each provider are filled for known fields and untouched elsewhere.
- No submit, click or file event is dispatched by the extension.
- Unrecognized pages leave the action disabled.

## Verification

```bash
cd extension && npm test
cd extension && npm run build
python -m pytest backend/tests/test_applications.py
```

## Git instructions

Commit locally on the task branch with the message:

```
Add click-to-prefill for application forms (task 195)
```

Do not push.
