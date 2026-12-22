# jobapply

Local-first job application cockpit.

This repository hosts the scaffold for an MVP that helps a single user
tailor resumes, track job applications, and version submitted resumes.
All resume generation happens locally through a Claude Code worker,
and the user remains in the loop for confirmation, approval, and
submission.

See `docs/product_requirements.md` and `docs/architecture.md` for the
full specification, and `docs/adr/` for the architectural decisions
that constrain how the system is allowed to behave.

For local setup on Linux, macOS, or Windows — including Claude Code,
the Anthropic DOCX skill, and the Office Word MCP server — see
[`docs/install.md`](docs/install.md).

## MVP Workflow

1. User opens a job posting in their browser.
2. User triggers the capture action (extension, clipboard, or paste).
3. The capture provider produces a normalized job capture payload and
   sends it to the local backend.
4. The backend shows the extracted job card for confirmation.
5. User clicks Generate Resume.
6. The backend creates a Claude Code run directory under `runs/<run_id>/`
   and writes a snapshot of selected candidate context plus the rendered
   tailoring prompt into `input/`.
7. Claude Code reads `input/` and writes resume artifacts into
   `output/` per `docs/contracts/claude_run_directory.md`.
8. The backend validates outputs, computes hashes, and imports an
   approved resume version.
9. User opens the generated DOCX and attaches it to the job manually.
10. User marks the application as submitted in the sidecar.

Claude Code is a worker. It does not mutate the database directly and
must not write outside the run directory.

## Repo Layout

```text
backend/             FastAPI service (owns DB, runs, hashes, imports)
frontend/            Local web UI
extension/           Browser extension for current-page capture
examples/            An invented candidate, showing the files the app reads
runtime_prompts/     Versioned prompt files used by Claude Code
docs/                Product requirements and architecture
docs/adr/            Architectural Decision Records
docs/contracts/      Stable contracts (e.g., Claude run directory)
agent_tasks/         Scoped task specs for coding agents
evals/               Fixtures and harnesses for offline evaluation
```

## Your data stays out of this repository

The code is public and the data is not. Everything private (the database,
resumes, evidence, runs, exports, tokens and backups) lives in one folder,
`~/jobapply-data` unless `JOBAPPLY_DATA_ROOT` names another. The first
`make dev` creates it with the invented candidate from `examples/`; replace
those files with your own.

```bash
make demo   # an invented person and job, in demo-data/
make live   # your own data, for everyday use
make dev    # your own data, restarting on every code change
```

`make live` runs a separate copy of `main` in `~/jobapply-live`, so work on the
code never interrupts a draft. Starting it again updates it to the latest `main`.

Before pushing, `python scripts/check_private.py` looks through the commits for
secrets, private files, and the terms you list in `private_terms.txt` in the
data folder.
