---
task_id: "163-add-local-llm-output-budget-and-request-details"
verdict: "REQUEST_CHANGES"
reviewed_at: "2026-06-16T13:32:10Z"
reviewer: "claude-code"
---

# Review: 163-add-local-llm-output-budget-and-request-details

## Verdict

REQUEST_CHANGES

## Required fixes

- Remove the `frontend/node_modules` entry committed in 81501b1 ("Some
  dirtiness"). It is a machine-specific symlink pointing at the absolute path
  `/home/user/code/jobapply/frontend/node_modules` (mode 120000), is unrelated
  to the task, slips past `frontend/.gitignore` (which only ignores the
  `node_modules/` directory, not the symlink), and would pollute/break other
  checkouts. The commit message is also non-descriptive. Drop the file (and
  squash/relabel the junk commit) so the branch contains only task-relevant
  changes.
- Add the frontend tests the task's "Tests" section explicitly requires. The
  implementation for these behaviors exists, but the only frontend test changes
  are minor adjustments to keep pre-existing tests green plus stub default
  fields. Missing dedicated tests include: recent request row opens the request
  detail drawer; detail view shows request options and metrics; detail view
  shows done reason and eval/limit; truncation warning appears; generated
  content preview is collapsed by default; no raw prompt / API key is displayed;
  the new "Output budget" controls and their helper text render. (Backend test
  coverage, by contrast, is thorough.)

## Optional notes

- The truncation heuristic in `_is_truncated` treats an "Unterminated string"
  JSON error as truncation when `eval_count >= num_predict * 0.95`. The 0.95
  threshold is reasonable but undocumented as a tunable; a brief comment on why
  5% was chosen would help future readers.
- `output_budget_for_task` correctly falls back per-step → constant → default,
  and `repair_budget_for_task` (1.5x capped at 4096) matches the spec — no
  change needed, just noting it was verified.

## Evidence checked

- Commits inspected: `abc8305` (task commit) and `81501b1` ("Some dirtiness").
  Branch is 2 commits beyond `main` (719a82a); merge-base equals `main`.
- Backend files: `backend/app/local_llm.py` (output budget config, num_predict
  mapping, truncation detection, fallback reasons, repair budget),
  `backend/app/local_llm_diagnostics.py` (`done_reason`, content preview,
  `update_status`, `get_request`, `OUTPUT_STATUS_TRUNCATED`, `public_dict`
  sanitization), `backend/app/routers/admin_local_llm.py` (request detail
  endpoint + 404), `backend/app/routers/settings.py` (Read/Update models).
- Frontend files: `LocalLlmMonitorPage.tsx` (RequestDetailDrawer, truncation
  warning, Done reason + Eval/limit columns, collapsed preview, `?request=`
  deep link), `SettingsPage.tsx` (Output budget fieldset + helper text),
  `ProviderTrace.tsx` (link routes to `?request=<id>`), `api/types.ts`,
  `api/index.ts`.
- Verified `public_dict()` only serializes record fields — no raw prompt, API
  key, or auth header fields exist on the record; preview is bounded to
  first/last 500 chars.
- Tests run: `pytest backend/tests/test_local_llm.py` → 152 passed.
  `npm test -- --run` → 432 passed (41 files). `npm run build` → succeeded.

## Scope / allowed-path check

The task file declares no `allowed_paths`. Functional changes are confined to
the local-LLM subsystem (backend `local_llm*`, `routers/admin_local_llm.py`,
`routers/settings.py`; frontend monitor/settings pages, ProviderTrace, api
layer, and their tests) — all on-topic for the task. ADR-009 (LLM provider
selection) and ADR-001 (local-first) are respected; nothing touches the
run-directory contract, Gmail, or the browser extension (all out of scope).
The one out-of-scope change is the committed `frontend/node_modules` symlink in
81501b1, which is unrelated machine-specific cruft and must be removed.

## Verification status

Full verification commands were run inside this review session and passed:
backend `test_local_llm.py` (152 passed), frontend `npm test -- --run` (432
passed), and `npm run build` (succeeded). The broader `pytest backend/tests`
suite from the task's Verification block was not run in full here; the harness
runs every task verification command during completion. The task worktree is
clean (`nothing to commit`), and the branch contains commits beyond `main`
(`abc8305` task commit plus the `81501b1` cruft commit flagged above).
