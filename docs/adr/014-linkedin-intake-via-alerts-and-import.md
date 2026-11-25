# ADR-014: LinkedIn Intake through Job-Alert Emails and Operator Import

## Status

Accepted

## Context

ADR-012 keeps discovery away from LinkedIn. It rejects scraping LinkedIn
search results or job alerts, and it defers parsing job-alert emails. Many
postings the operator wants are only listed on LinkedIn, so those still have
to be captured by hand, one page at a time.

Two things make a narrow intake possible without the app ever reading
LinkedIn:

- LinkedIn already mails the operator job alerts for searches the operator
  saved. The mail lands in the operator's own mailbox, which the app can
  already read with a read-only Gmail connection.
- The operator can run their own tools outside the app. If one of those
  tools finds postings, the app only needs a local endpoint that accepts the
  list.

Facts about the code that this decision rests on:

- `backend/app/gmail_client.py` requests only `gmail.readonly` and rejects
  every write scope. `search_messages` fetches message metadata (`Subject`,
  `From`, `Date`) and caps a search at 10 results. No code reads a message
  body today.
- Discovery files `ats_board_poll` captures server-side
  (`backend/app/discovery.py`). It dedupes on canonical URL, then on
  `(source_platform, external_job_id)`, against captures in any state and
  against jobs. Runs share one lock, and a run is capped by
  `max_new_per_run`.
- `POST /captures` auto-confirms any complete capture, whatever its
  `capture_method` (`_is_complete` in `backend/app/routers/captures.py`).
- For a LinkedIn page the browser extension sends `source_platform`
  `linkedin` and `capture_method` `browser_extension_current_page`. Its
  `external_job_id` is the digits from `/jobs/view/<id>` or from
  `?currentJobId=<id>`, and null when the URL has neither
  (`extension/src/parser.js`). The backend canonicalizer turns such a URL
  into `https://www.linkedin.com/jobs/view/<id>`.

Constraints already in force:

- ADR-003 keeps submission manual.
- ADR-005 and ADR-007 let a complete capture auto-confirm only because the
  user started it and was shown its fields. ADR-012 explains why that does
  not hold for a posting that software filed.
- ADR-012's rule that the app does not read LinkedIn.

## Decision

### The app never reads LinkedIn

No request from the backend, the frontend or the extension goes to LinkedIn
on a schedule or on a button. The app holds no LinkedIn session, cookie or
credential. ADR-012's rule on this stands. The two paths below get LinkedIn
postings into the app without changing it.

### Path A: job-alert emails through Gmail

Capture method `gmail_job_alert`. LinkedIn runs the search and mails the
result to the operator. The app reads the operator's own mailbox with the
existing `gmail.readonly` scope. No new scope is requested.

- This is the first time the app reads a message body. The read is limited
  to messages from a fixed allowlist of LinkedIn job-alert senders. The
  Gmail query itself selects them, and the `From` header is checked again
  after the fetch. No other body is fetched.
- The look-back window is 14 days and a check reads at most 50 messages.
- Only posting fields are kept: title, company, location, job URL and the
  LinkedIn job id. The body is not stored. Tracking parameters are dropped
  from the URL. A link in an email is never fetched or followed.
- A check runs only on an explicit user action. Scheduling is left to the
  schedule task (189).

### Path B: operator import

Capture method `operator_import`. The backend accepts a list of postings,
at most 200 per request, over the local API. The app does not know or care
how the list was produced.

The intended use is a Claude Code session that the operator runs outside the
app. It uses a LinkedIn MCP server with the operator's own logged-in
session, then posts the results to the import endpoint. That session is the
operator's tool, not part of the app. The app never starts it, configures
it or holds its credentials.

The risk is the operator's, and it is real. LinkedIn's User Agreement
prohibits automated access, and an account used with such tools can be
restricted or banned. The operator accepts that risk for their own account.
The operator guide (`docs/linkedin_search_session.md`) tells the operator to
use a separate login session, enable only read-only job tools (search, job
details, saved jobs), never enable the messaging, connection or dismiss
tools, and keep to a few searches a day.

### Both paths file unconfirmed captures only

Neither path auto-confirms. Both insert rows server-side. Neither calls
`POST /captures` or reaches its auto-confirm branch. A `Job` exists only
after the operator confirms the capture through `POST /captures/{id}/confirm`.
The reasons are the ones in ADR-012: the user did not start the capture and
was not shown its fields first.

### Dedupe

Both paths use `source_platform` `linkedin` and an `external_job_id` equal to
the numeric LinkedIn job id. These are the same values the extension sends
for a LinkedIn capture. The canonical URL
`https://www.linkedin.com/jobs/view/<id>` is the second check. A posting
that is already a capture, including a dismissed one, or already a job is
not filed again.

### Filling in

An alert email carries no description. When the operator later captures the
same posting with the extension, that capture fills in the existing
unconfirmed row instead of creating a second one (task 201). This also
closes the dedupe gap that ADR-012 lists under Consequences for hand
captures of discovered postings.

### Submission

ADR-003 is unchanged. Neither path prefills, attaches or submits anything,
and finding a posting does not start resume tailoring.

The contracts are `docs/contracts/job_discovery.md` and
`docs/contracts/gmail_integration.md`.

## Rationale

The alert email is LinkedIn's own product, sent to the operator because the
operator subscribed. The app reads its own user's mailbox with a scope it
already holds. It sends nothing to LinkedIn and holds no LinkedIn session,
so ADR-012's rule is kept in full.

Reading the body is needed because the alert's postings are in it. The risk
is bounded by the sender allowlist, the Gmail query that applies it, the
look-back and message caps, and by keeping only posting fields.

Path B moves the LinkedIn risk to a tool the operator runs and owns. The app
only receives data over its local API, as it would from any other client. A
list of postings is not something the app can verify, so the same filters,
dedupe, cap and unconfirmed filing apply as for a board run.

Filing unconfirmed keeps the human gate. The operator reads each posting
before a `Job` exists.

## Consequences

- `docs/architecture.md` lists the capture providers and forbids background
  crawling. It needs a follow-up amendment to name `gmail_job_alert` and
  `operator_import`.
- The Gmail card in Settings says Gmail is used read-only for application
  tracking. That text becomes incomplete and needs a frontend follow-up.
- Alert postings have no description, so the include and exclude filters
  match on the title only. A posting with no location fails a non-empty
  location filter unless it is known to be remote.
- `max_new_per_run` applies to an import. With the default of 50, an import
  of 200 new postings files at most 50.
- The alert format is outside the app's control. Parsing relies on the
  `/jobs/view/<digits>` link, which is the most stable part. Title, company
  and location come from the text around it and may be missing.
- The run record grows to hold runs that are not tied to a watched board.
  Task 199 settles the shape.
- A LinkedIn capture from the extension whose URL carries no job id has a
  null `external_job_id` and dedupes by canonical URL only.
- The operator carries the account risk of Path B. The app does not reduce
  it, and the guide says so.

## Alternatives Considered

- **The backend or the extension drives a LinkedIn session itself.**
  Rejected. It needs a stored login, the site's terms forbid automated
  access, and the app would own the account risk.
- **Fetch a posting's LinkedIn page to fill in the description.** Rejected.
  That is the app reading LinkedIn. The extension capture fills it in
  instead.
- **Follow the redirect or tracking links in an email.** Rejected. The job
  id in the link is enough, and following links is a request to LinkedIn.
- **Store the email bodies.** Rejected. Only posting fields are needed, and
  the Gmail contract keeps bodies out of the database.
- **Auto-confirm alert or imported postings.** Rejected, for the reasons in
  ADR-012.
- **Third-party job-aggregator APIs.** Still deferred. They need keys and a
  paid plan, and they route the search through another party.
- **Stay with ADR-012 only.** Rejected. LinkedIn postings would stay manual.

## Notes

- Amends ADR-012 (Assisted Job Discovery from Watchlisted Job Boards). It
  does not replace it. Extends ADR-007 (Capture Provider Architecture).
  Leaves ADR-003 (Human-in-the-Loop Submission) and ADR-005 unchanged.
- Implemented by tasks 199 (import), 200 (alert check), 201 (fill-in) and
  202 (Discover page).
- Endpoint and field shapes, the field mapping and the run record are in
  `docs/contracts/job_discovery.md`. The body-read exception and the sender
  allowlist are in `docs/contracts/gmail_integration.md`.
- The operator guide for Path B is `docs/linkedin_search_session.md`.
- Indeed and other alert senders are outside this ADR.
