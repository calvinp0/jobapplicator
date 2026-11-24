# 196 — Bring README status and workflow in line with the implemented app

## Goal

`README.md` still says 'Scaffold only ... not implemented yet'. Describe what exists so the README stops misleading readers and agents.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `README.md`, `README_INSTALL.md`, `docs/install.md`, `docs/llm_providers.md`.

## Scope

- Replace the Status section with an accurate summary: capture, preflight, tailoring, review workspace, export, application tracking, Gmail evidence.
- Update the workflow list where it no longer matches (deterministic DOCX rendering, suggestion review).
- Add a short 'Running it' section pointing at `make dev` and `docs/install.md`.
- Do not describe features from tasks that are not yet done.

## Allowed files

- `README.md`
- `agent_tasks/196-refresh-readme-status.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/**`
- `frontend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `docs/adr/**`
- `scripts/**`
- `docs/product_requirements.md`
- `docs/architecture.md`
- Anything not listed under Allowed files.

## Out of scope

- Rewriting other docs.

## Acceptance criteria

- The README no longer claims the app is unimplemented.
- Every feature it names exists on main.

## Verification

```bash
! grep -q 'Scaffold only' README.md
grep -q 'make dev' README.md
```

## Git instructions

Commit locally on the task branch with the message:

```
Refresh README status and workflow (task 196)
```

Do not push.
