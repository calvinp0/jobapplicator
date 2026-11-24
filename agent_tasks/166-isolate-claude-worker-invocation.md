# 166 — Isolate the Claude worker from the operator's global Claude Code setup

## Goal

The worker launches `claude --print --permission-mode acceptEdits` and so inherits the operator's global `~/.claude` configuration: a global `CLAUDE.md` written for unrelated chemistry work, every configured MCP server, plugins and hooks. That makes tailoring runs slower, less reproducible, and dependent on unrelated tooling. Launch the worker with an explicit, minimal configuration.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/002-claude-code-worker-boundary.md` and `docs/adr/009-llm-provider-selection.md`.
- `backend/app/llm_providers.py` (`_claude_code_argv`) and `backend/app/claude_worker.py`.
- `docs/llm_providers.md`.
- The output of `claude --help` on the installed CLI. Confirm every flag there before using it; do not rely on memory for flag names or value syntax.

Depends on: `165-claude-worker-timeout`.

## Scope

- Extend the Claude Code argv to restrict setting sources, restrict MCP servers to an explicit config, restrict tools to what tailoring needs (read, write and edit files in the run directory), and pin a model. Candidate flags present in CLI 2.1.331: `--setting-sources`, `--strict-mcp-config`, `--mcp-config`, `--allowedTools` or `--tools`, `--model`.
- Add settings with environment overrides: `JOBAPPLY_CLAUDE_MODEL` (default unset, meaning the CLI default), `JOBAPPLY_CLAUDE_MCP_CONFIG` (optional path, for example to re-enable a Word MCP server), and `JOBAPPLY_CLAUDE_ISOLATED` (default on; off restores today's argv exactly).
- Do not use `--bare` unless you have confirmed it keeps subscription login working; the worker must keep using the operator's Claude Code login, not an API key.
- Log the effective isolation settings to `run.log` (flag names and values, no secrets).
- Launch the worker in its own process group (or session) and make the task 165 timeout path terminate and kill the whole group, so subprocesses the CLI spawns (for example MCP servers) cannot outlive a timed-out run. Keep it portable: guard POSIX-only calls so Windows still works.
- Leave the Codex and Gemini providers unchanged.
- Update `docs/llm_providers.md` with a short 'Worker isolation' section.

## Allowed files

- `backend/app/llm_providers.py`
- `backend/app/claude_worker.py`
- `backend/tests/test_llm_providers.py`
- `backend/tests/test_claude_worker.py`
- `docs/llm_providers.md`
- `agent_tasks/166-isolate-claude-worker-invocation.md`
- `agent_tasks/queue.yaml`

## Forbidden files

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

- Structured output or stream parsing (task 180).
- Editing runtime prompts that mention Word MCP or the DOCX skill (task 186).

## Acceptance criteria

- Unit tests assert the isolated argv and the legacy argv (isolation off).
- A fake binary that spawns a long-sleeping grandchild and then hangs is timed out, and neither the child nor the grandchild is alive afterwards.
- With isolation on, a real run does not load the operator's global `CLAUDE.md` or MCP servers. Record how this was confirmed in the commit body (for example a manual `claude -p` smoke call using the same flags that asks which tools are available).
- A real tailoring run still authenticates with the Claude Code login and still produces the required outputs; if this could not be exercised, say so in the commit body.

## Verification

```bash
python -m pytest backend/tests/test_llm_providers.py backend/tests/test_claude_worker.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Isolate the Claude worker from global Claude Code configuration (task 166)
```

Do not push.
