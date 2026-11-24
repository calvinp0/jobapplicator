# 185 — Update run-directory contract for independent audit and review stages

## Goal

One Claude call currently writes the resume and also audits its own claims and reviews itself as a recruiter. A writer grading its own work in the same context is a weak check on the project's central rule: no unsupported claims. Define separate, fresh-context stages for the claim audit and recruiter review.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/contracts/claude_run_directory.md`.
- `docs/adr/004-evidence-constrained-resume-tailoring.md`.
- `runtime_prompts/resume_tailoring.md` and `runtime_prompts/recruiter_review.md`.
- `backend/app/claude_worker.py` (`_missing_outputs`, expected outputs).

## Scope

- Add `docs/adr/014-independent-review-stages.md` (Status: Accepted): tailoring, claim audit and recruiter review are three separate worker invocations; the auditor sees evidence and the tailored resume but not the writer's reasoning or change log.
- Update the contract: stage order, which stage owns which output file, a new machine-readable `output/claim_audit.json` (`verdict` in {pass, needs_changes}, and per claim: text, location, `supported` | `partially_supported` | `unsupported`, evidence file and quote), per-stage log files, and failure semantics.
- State the gate: a `needs_changes` verdict does not fail the run, but the resume version cannot be approved until each unsupported claim is removed, revised, or explicitly overridden by the operator with a recorded reason.

## Allowed files

- `docs/adr/014-independent-review-stages.md`
- `docs/contracts/claude_run_directory.md`
- `agent_tasks/185-contract-independent-review-stages.md`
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

- Prompt and code changes (tasks 186-188).

## Acceptance criteria

- The ADR and contract describe three stages with file ownership and the approval gate.
- The `claim_audit.json` schema is fully specified.

## Verification

```bash
test -f docs/adr/014-independent-review-stages.md
grep -q claim_audit.json docs/contracts/claude_run_directory.md
grep -q ADR-004 docs/adr/014-independent-review-stages.md
```

## Git instructions

Commit locally on the task branch with the message:

```
Add ADR-014 and contract for independent review stages (task 185)
```

Do not push.
