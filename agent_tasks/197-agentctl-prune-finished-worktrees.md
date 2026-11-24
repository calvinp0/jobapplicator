# 197 — Add agentctl prune for worktrees of completed tasks

## Goal

`.claude/worktrees/` holds about 158 worktrees (roughly 9 GB) for tasks that are already merged. Add a safe command to remove them.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/contracts/agent_orchestration.md`.
- `scripts/agentctl.sh` (`cmd_complete`, `cmd_doctor`, `cmd_help`).

## Scope

- Add `scripts/agentctl.sh prune`. Default is a dry run listing what would be removed and the space reclaimed.
- `--apply` removes a worktree only when all hold: its task is `done` in `queue.yaml`, its branch is fully merged into main, and the worktree has no uncommitted or untracked changes.
- Use `git worktree remove` (never `rm -rf`), then delete the merged branch with `git branch -d` (never `-D`).
- Report skipped worktrees with the reason. Add a doctor warning when more than 20 prunable worktrees exist.
- Document the command in the orchestration contract and in `help`.

## Allowed files

- `scripts/agentctl.sh`
- `docs/contracts/agent_orchestration.md`
- `agent_tasks/197-agentctl-prune-finished-worktrees.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/**`
- `frontend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `docs/adr/**`
- `docs/product_requirements.md`
- `docs/architecture.md`
- Anything not listed under Allowed files.

## Out of scope

- Pruning automatically inside `complete`.
- Touching worktrees outside `.claude/worktrees/`.

## Acceptance criteria

- The dry run changes nothing.
- A worktree with uncommitted changes, an unmerged branch, or a non-done task is skipped with a reason.
- `bash -n scripts/agentctl.sh` passes.

## Verification

```bash
bash -n scripts/agentctl.sh
scripts/agentctl.sh help | grep -q prune
scripts/agentctl.sh prune
```

## Git instructions

Commit locally on the task branch with the message:

```
Add agentctl prune for finished worktrees (task 197)
```

Do not push.
