# 176 — Capture job pages on Greenhouse, Lever, Ashby, and JobPosting pages

## Goal

The extension only captures LinkedIn job pages. Extend the same explicit, current-page capture to company career pages, so any job the operator finds by hand can enter the cockpit. This stays within ADR-005: one page, on a user click, no background browsing.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules.
- `docs/adr/005-browser-assisted-current-page-capture.md` and `docs/contracts/browser_extension_capture.md`.
- `extension/src/parser.js`, `extension/src/content.js`, `extension/manifest.json`, `extension/manifest.firefox.json`, and `extension/tests/parser.test.js`.

## Scope

- Add a generic parser that reads a schema.org `JobPosting` JSON-LD block when the page has one (title, hiring organization, location, description, identifier).
- Add site parsers for Greenhouse, Lever and Ashby hosted job pages, used when JSON-LD is absent or incomplete.
- Dispatch by host in the parser entry point; LinkedIn behaviour must not change.
- Report `source_platform` as `greenhouse`, `lever`, `ashby`, or `company_site`.
- Keep permissions narrow: rely on `activeTab` plus `scripting` on the user's click. Do not add broad host permissions such as `<all_urls>`.
- Add an HTML fixture per new site under `extension/fixtures/` with invented data.

## Allowed files

- `extension/src/**`
- `extension/tests/**`
- `extension/fixtures/**`
- `extension/manifest.json`
- `extension/manifest.firefox.json`
- `docs/browser_extension.md`
- `docs/contracts/browser_extension_capture.md`
- `agent_tasks/176-extension-capture-beyond-linkedin.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/**`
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

- Backend changes (the capture payload shape stays as is).
- Form filling of any kind (task 195).
- Capturing search-result lists.

## Acceptance criteria

- Each new fixture parses to a capture with title, company and a non-empty description.
- A page with no recognizable job content yields the existing 'not a job page' diagnostics rather than a bad capture.
- All existing LinkedIn parser tests still pass unchanged.
- Neither manifest requests host access beyond LinkedIn job pages and the local backend.

## Verification

```bash
cd extension && npm test
cd extension && npm run build
```

## Git instructions

Commit locally on the task branch with the message:

```
Capture job pages beyond LinkedIn in the extension (task 176)
```

Do not push.
