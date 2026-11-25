# 198 — ADR-014: LinkedIn postings through job-alert emails and operator import

## Goal

ADR-012 keeps the app's discovery away from LinkedIn. The operator still wants LinkedIn postings in the Discover inbox. Record a decision that allows two narrow intake paths without the app ever logging in to LinkedIn, and write the contract the implementation tasks (199–202) build against.

## Background

Read these first:

- `docs/architecture.md` — backend owns the database; Claude Code is a worker.
- `docs/product_requirements.md` — goals, non-goals, human-in-the-loop rules, the Job Discovery section.
- `docs/adr/012-assisted-job-discovery.md`, especially "Alternatives Considered" (job-alert emails were deferred; LinkedIn scraping was rejected).
- `docs/adr/003-*`, `docs/adr/005-*`, `docs/adr/007-*` (submission stays manual; capture providers; auto-confirm rules).
- `docs/contracts/job_discovery.md` and `docs/contracts/gmail_integration.md`.
- `backend/app/gmail_client.py` (read-only scope; today only message metadata is fetched, never a body).
- `backend/app/discovery.py` (how a run files unconfirmed captures and dedupes).

## Decision to record

Write `docs/adr/014-linkedin-intake-via-alerts-and-import.md` with Status `Accepted`. It amends ADR-012; it does not replace it. It must state:

1. **The app itself still never reads LinkedIn.** No request from the backend, the frontend or the extension goes to LinkedIn on a schedule or a button, and the app holds no LinkedIn session. ADR-012's rule on this stands.
2. **Path A — LinkedIn job-alert emails through Gmail** (capture method `gmail_job_alert`). LinkedIn runs the search and mails the result to the operator; the app reads the operator's own mailbox with the existing `gmail.readonly` scope.
   - This is the first time the app reads a message **body**. It is limited to messages whose sender is on a fixed allowlist of LinkedIn job-alert addresses, selected by the Gmail query itself, inside a bounded look-back window. No other body is fetched.
   - Only posting fields are kept (title, company, location, job URL, LinkedIn job id). The body is not stored. Tracking parameters are stripped from URLs and links in the email are never fetched or followed.
   - Runs only on an explicit user action in this ADR. Scheduling is left to the schedule task (189).
3. **Path B — operator import** (capture method `operator_import`). The backend accepts a list of postings handed to it over the local API. The app does not know or care how the list was produced.
   - The intended use is a Claude Code session, run by the operator outside the app, that uses a LinkedIn MCP server with the operator's own logged-in session and then posts the results. That session is the operator's tool, not part of the app.
   - Record the risk plainly: LinkedIn's User Agreement prohibits automated access, and an account used with such tools can be restricted or banned. The operator accepts that risk for their own account. The guide must tell them to use a separate login session, enable only read-only job tools (search, job details, saved jobs), never the messaging, connection or dismiss tools, and keep to a few searches a day.
4. **Both paths file unconfirmed captures only.** Never auto-confirmed, never created through the auto-confirm branch of `POST /captures`; a `Job` exists only after the operator confirms. Same reasons as ADR-012.
5. **Dedupe.** Both paths use `source_platform` `linkedin` and `external_job_id` equal to the numeric LinkedIn job id, the same values the browser extension sends for a LinkedIn capture. A posting already present as a capture (including a dismissed one) or a job is not filed again.
6. **Filling in.** An alert email carries no description. When the operator later captures the same posting with the extension, that capture fills in the existing unconfirmed row instead of creating a second one (task 201). This also closes the dedupe gap ADR-012 lists under Consequences for hand captures of discovered postings.
7. ADR-003 is unchanged: nothing is prefilled, attached or submitted.

Include Rationale, Consequences and Alternatives Considered (keep rejected: the backend driving a LinkedIn session itself; third-party aggregator APIs stay deferred).

## Scope

- Add `docs/adr/014-linkedin-intake-via-alerts-and-import.md` as above.
- Update `docs/contracts/job_discovery.md`: add the two capture methods, the import request and response shapes (`POST /discovery/import`), the alert-check endpoint (`POST /discovery/alerts/check`), the field mapping for each, the dedupe key for LinkedIn, the fill-in rule, and a run record with trigger values `import` and `alert_check`. Mark anything the implementation tasks must confirm as "to be confirmed by task N".
- Update `docs/contracts/gmail_integration.md`: the body-read exception, its sender allowlist and what is kept.
- Update `docs/product_requirements.md`: narrow the "LinkedIn, Indeed, or any source that needs a login" non-goal so it still forbids the app from reading those sites, and name the two permitted paths in the Job Discovery section.
- Add `docs/linkedin_search_session.md`: a short operator guide for Path B (MCP server set-up restricted to read-only job tools, separate login, how to hand results to `POST /discovery/import`, the account-risk warning). Do not name the operator or any real account.
- In ADR-012, add one line under Notes pointing to ADR-014. Change nothing else in it.

## Allowed files

- `docs/adr/014-linkedin-intake-via-alerts-and-import.md`
- `docs/adr/012-assisted-job-discovery.md` (the one pointer line only)
- `docs/contracts/job_discovery.md`
- `docs/contracts/gmail_integration.md`
- `docs/product_requirements.md`
- `docs/linkedin_search_session.md`
- `agent_tasks/198-adr-linkedin-intake-via-alerts-and-import.md`
- `agent_tasks/queue.yaml`

## Forbidden files

- `backend/**`
- `frontend/**`
- `extension/**`
- `runtime_prompts/**`
- `candidate_context/**`
- `runs/**`
- `scripts/**`
- `docs/architecture.md`
- Anything not listed under Allowed files.

## Out of scope

- Any code.
- Indeed or other job sites.
- Scheduling of alert checks.
- Making any request to LinkedIn, Gmail or an MCP server while writing these documents.

## Acceptance criteria

- ADR-014 exists, is `Accepted`, and states all seven points above.
- The contract names both capture methods, both endpoints and the LinkedIn dedupe key.
- The product requirements still forbid the app from reading LinkedIn directly.
- The operator guide carries the account-risk warning and the read-only tool restriction.
- No document contradicts ADR-003, ADR-005, ADR-007 or the unchanged parts of ADR-012.

## Verification

```bash
test -f docs/adr/014-linkedin-intake-via-alerts-and-import.md
grep -q "gmail_job_alert" docs/contracts/job_discovery.md
grep -q "operator_import" docs/contracts/job_discovery.md
grep -q "ADR-014" docs/adr/012-assisted-job-discovery.md
test -f docs/linkedin_search_session.md
```

## Git instructions

Commit locally on the task branch with the message:

```
Add ADR-014 for LinkedIn intake through alerts and import (task 198)
```

Do not push.
