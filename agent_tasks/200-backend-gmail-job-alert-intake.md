# 200 — Read LinkedIn job-alert emails into the Discover inbox

## Goal

LinkedIn already mails the operator job alerts. Read those emails through the existing read-only Gmail connection and file each posting they list as an unconfirmed capture, so LinkedIn postings reach the Discover inbox without the app touching LinkedIn.

## Background

Read these first:

- `docs/adr/014-linkedin-intake-via-alerts-and-import.md`.
- `docs/contracts/job_discovery.md` and `docs/contracts/gmail_integration.md` (updated by task 198).
- `backend/app/gmail_client.py` — read-only scope, `search_messages` (metadata only today), error classes.
- `backend/app/routers/gmail.py` and `backend/tests/test_gmail_integration.py` for how Gmail is faked in tests.
- `backend/app/discovery.py` after task 199 — the shared file-as-capture pipeline.

Depends on: `199-backend-discovery-import`.

## Scope

- Add `backend/app/gmail_job_alerts.py` with a pure parser, `parse_job_alert(html, text) -> list[AlertPosting]`, and `check_job_alerts(db, *, fetch=None, now=None) -> DiscoveryRun`.
- Add to `gmail_client.py` one function that fetches the body of a single message by id, and one that lists message ids for a query. Keep the read-only scope assertion. Do not change existing functions' behaviour.
- The Gmail query restricts by sender to a fixed allowlist of LinkedIn job-alert addresses and by a look-back window (default 14 days, constant in the module). After fetching, check the `From` header against the same allowlist again and skip anything else. At most 50 messages per check.
- The parser's reliable signal is the job link: any link whose host is a LinkedIn host and whose path contains `/jobs/view/<digits>` (including the `/comm/jobs/view/` form). The digits are the `external_job_id`. Title, company and location come from the text around that link, best effort; a posting with no recoverable title is skipped and counted.
- Build the stored URL as `https://www.linkedin.com/jobs/view/<id>` (no trailing slash, the form `canonicalize_job_url` produces; the canonicalizer does not recognise `/comm/jobs/view/`, so extract the id here and canonicalize the clean URL). Drop every query parameter. Never fetch or follow a link from an email, including redirect or tracking links.
- Treat the email as untrusted input: parse HTML with a real parser, convert to text, never store raw HTML, cap sizes.
- File postings through the shared pipeline from task 199 with `source_platform` `linkedin`, `capture_method` `gmail_job_alert`, `user_confirmed = false`, and no description. Filters, dedupe, cap and the run lock apply. Record a `DiscoveryRun` with trigger `alert_check`.
- Keep nothing from the message except the posting fields and the message id (so a message already processed is not fetched again). Do not log subjects, bodies or addresses.
- Add `POST /discovery/alerts/check`. Gmail not configured or not connected gives 409 with a clear message; a Gmail API failure gives a failed run record, as board fetch errors do.

## Allowed files

- `backend/app/gmail_job_alerts.py`
- `backend/app/gmail_client.py`
- `backend/app/discovery.py`
- `backend/app/routers/discovery.py`
- `backend/app/schemas.py`
- `backend/app/models.py`
- `backend/app/db.py`
- `backend/tests/test_gmail_job_alerts.py`
- `backend/tests/fixtures/job_alerts/**`
- `docs/contracts/job_discovery.md`
- `docs/contracts/gmail_integration.md`
- `agent_tasks/200-backend-gmail-job-alert-intake.md`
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

- Alerts from other job sites.
- Scheduling (task 189).
- Fetching the LinkedIn page for a description.
- Frontend (task 202).

## Constraints on building and testing

- Never call the real Gmail API and never read the operator's mailbox, token file or database. Tests inject a fake fetcher.
- Fixtures are invented alert emails (Example Corp, example.com, made-up job ids). The builder has no real alert email to copy, so write at least three structurally different fixtures (HTML with table layout, HTML with plain links, text-only) and make the parser depend on the link pattern, not on class names. Say in the contract that the title and company extraction is unverified against a live alert.
- No request to LinkedIn.

## Acceptance criteria

- Each fixture yields the expected postings with the numeric id and the clean URL.
- A message from a sender outside the allowlist is never body-fetched by the query and is skipped if it appears anyway.
- A second check over the same messages files nothing and fetches no body again.
- A posting already captured from LinkedIn by the extension is counted as a duplicate.
- Gmail not connected gives 409; a Gmail failure gives a failed run and writes no captures.
- No raw email content is stored or logged.

## Verification

```bash
python -m pytest backend/tests/test_gmail_job_alerts.py
python -m pytest backend/tests
```

## Git instructions

Commit locally on the task branch with the message:

```
Read LinkedIn job-alert emails into discovery (task 200)
```

Do not push.
