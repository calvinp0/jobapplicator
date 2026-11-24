# 168 — Add ADR-013: route low-risk structured tasks to the Claude Code CLI

## Goal

The operator no longer has access to the Ollama server that ran preflight analysis. Record the decision to run low-risk structured tasks (preflight, fit scoring, email classification) through the Claude Code CLI under the operator's existing login, and to freeze the experimental local LLM subsystem.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/009-llm-provider-selection.md` — excludes hosted HTTP API providers from the tailoring path.
- `docs/adr/002-claude-code-worker-boundary.md`.
- `docs/llm_providers.md` — the current two-surface design.

## Scope

- Add `docs/adr/013-claude-cli-structured-tasks.md` (Status: Accepted). Decision, at minimum:
  - Structured tasks call the Claude Code CLI in print mode with a JSON schema and no tools.
  - Authentication is the operator's Claude Code login. The backend never reads, copies or forwards the stored login token, and never calls the HTTP API directly with it.
  - The child process environment drops `ANTHROPIC_API_KEY` so a stray key cannot silently switch billing; an explicit opt-in setting may keep it.
  - Every structured task keeps a deterministic fallback where one exists.
  - The local LLM subsystem is frozen: kept working for anyone who has an endpoint, not extended, off by default, removed from primary navigation.
  - What leaves the machine: job descriptions and, for email classification, email subject and snippet. Email classification by Claude is opt-in.

## Allowed files

- `docs/adr/013-claude-cli-structured-tasks.md`
- `agent_tasks/168-adr-claude-cli-structured-tasks.md`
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

- Implementation (tasks 169, 170, 179).
- Deleting local LLM code.

## Acceptance criteria

- The ADR exists, follows the template, and references ADR-002 and ADR-009.
- It states the authentication rule and the email opt-in rule explicitly.

## Verification

```bash
test -f docs/adr/013-claude-cli-structured-tasks.md
grep -q ADR-009 docs/adr/013-claude-cli-structured-tasks.md
grep -q ANTHROPIC_API_KEY docs/adr/013-claude-cli-structured-tasks.md
```

## Git instructions

Commit locally on the task branch with the message:

```
Add ADR-013 for Claude CLI structured tasks (task 168)
```

Do not push.
