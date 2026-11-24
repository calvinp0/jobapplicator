# 194 — Draft ADR-015 proposal for application form prefill

## Goal

Write a proposal, not a decision, for letting the extension prefill application forms on a user click and stop before submission. The product requirements currently forbid 'auto-attaching files' and anything near submission, so the operator must accept or reject this before any code is written.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/003-human-in-the-loop-submission.md`, `docs/adr/005-browser-assisted-current-page-capture.md`.
- `docs/product_requirements.md` — forbidden behaviours.

## Scope

- Add `docs/adr/015-application-form-prefill.md` with Status: Proposed.
- Describe the proposed boundary: prefill only on an explicit click on the page the operator has open; text fields only (name, contact, links, screening answers from the packet); never click submit, next, or Easy Apply; never attach files; every filled field is highlighted for review.
- List the risks (wrong field mapping, site terms, accidental submission) and at least two alternatives, including 'do not build this'.
- State exactly which lines of `docs/product_requirements.md` would change if accepted. Do not change them.

## Allowed files

- `docs/adr/015-application-form-prefill.md`
- `agent_tasks/194-adr-proposal-application-form-prefill.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/**`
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

- Changing product requirements.
- Any implementation (task 195).

## Acceptance criteria

- The ADR exists with Status: Proposed and references ADR-003.
- `docs/product_requirements.md` is unchanged.

## Verification

```bash
test -f docs/adr/015-application-form-prefill.md
grep -q Proposed docs/adr/015-application-form-prefill.md
grep -q ADR-003 docs/adr/015-application-form-prefill.md
git diff --quiet main -- docs/product_requirements.md
```

## Git instructions

Commit locally on the task branch with the message:

```
Draft ADR-015 proposal for application form prefill (task 194)
```

Do not push.
