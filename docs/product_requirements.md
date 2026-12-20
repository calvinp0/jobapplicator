# Product Requirements

## Goal

Build aq local-first job application cockpit that helps a user tailor resumes, track job applicaitons, version submitted resumes, and later link Gmail responses.

## MMVP Workflow

1. User opens LinkedIn job.
2. User selects the job description, title, and company block.
3. User presses a global hotkey.
4. App captures clipboard/selection text.
5. App extracts:
   - company
   - job title
   - job URL
   - description
   - Easy Apply/manual apply if visible
6. App shows extracted job card for confirmation.
7. User clicks Generate Resume.
8. App creates Claude Code run.
9. Claude generates DOCX.
10. App opens the generated DOCX path.
11. User attaches it in LinkedIn manually.
12. User clicks Mark Submitted in sidecar.

## Non-goals

- No automatic LinkedIn submission.
- No scraping job sites at scale.
- No autonomous application sending.
- No unsupported resume claims.

## Core Requirements

- Every submitted application must link to the exact resume version used.
- Resume generation must be evidence-constrained.
- Claude Code must not mutate the database directly.
- Human approval is required before a resume version is marked approved.

## Job Intake

The primary MVP intake path is browser-assisted current-page capture.

The user opens a job posting in their normal browser session and explicitly clicks a capture action in the browser extension or sidecar app. The capture action extracts structured job context from the currently loaded page and sends it to the local backend.

The extracted job card must be shown to the user for confirmation before the application record is created.

The system should support fallback intake through clipboard capture and manual paste.

Allowed capture behavior:
- extract from the currently loaded job page after explicit user action
- capture job title, company, location, URL, description, and application method if visible
- send the captured payload to the local backend
- require user confirmation before resume generation

Forbidden behavior:
- autonomous browsing
- background crawling
- batch scraping search results
- profile/contact harvesting
- auto-clicking Easy Apply
- auto-attaching files
- auto-submitting applications
- auto-messaging recruiters

## Job Discovery

The user can have the app look for new postings on the job boards of companies they chose. This removes the search step; it does not change what happens to a posting afterwards.

Polling a fixed, user-curated watchlist of vendor-published board endpoints is not "scraping job sites at scale". It is bounded by the list the user wrote, reads one endpoint per company per run, and never searches or follows links.

The Job Intake forbidden list (autonomous browsing, background crawling) governs capture. Polling the watchlist is neither: it follows no links and reads only the listed boards.

Allowed discovery behavior:
- keep a watchlist of company boards hosted on Greenhouse, Lever or Ashby
- read only the public, unauthenticated endpoints those vendors publish for their job boards
- run on an explicit user click ("find new jobs")
- optionally poll on a schedule; scheduled polling is off by default and has a minimum interval of 60 minutes
- make one request per board per run

Required discovery behavior:
- every discovered posting lands as an unconfirmed capture
- the user confirms or dismisses each one; a job exists only after confirmation
- discovered postings are never auto-confirmed

Permitted LinkedIn intake (ADR-014):
- postings listed in LinkedIn job-alert emails in the user's own Gmail, read with the existing read-only connection
- a list of postings the operator hands to the local import endpoint, produced by the operator's own tools outside the app

Both paths follow the Required discovery behavior above: each posting lands as an unconfirmed capture and is never auto-confirmed.

Permitted aggregator search (ADR-016):
- JSearch searches the operator adds (a query and a country), each read once per run with the operator's own key; JSearch collects the listings from Google for Jobs, and the app sends nothing to LinkedIn or the other sites
- the postings follow the Required discovery behavior above

Forbidden discovery behavior:
- crawling search results or following links between postings
- the app (backend, frontend or extension) reading LinkedIn, Indeed, or any job site that needs a login or forbids automated access, or holding a session for one
- profile/contact harvesting
- auto-clicking Easy Apply
- auto-attaching files
- auto-submitting applications
- auto-messaging recruiters

See `docs/adr/012-assisted-job-discovery.md`, `docs/adr/014-linkedin-intake-via-alerts-and-import.md` and `docs/contracts/job_discovery.md`.

## Resume Tailoring

Tailored resumes must be evidence-constrained.

The app may rewrite, reorder, and emphasize existing experience, but it must not invent unsupported claims.

## Resume Versioning

Every approved/generated resume must be stored as a version linked to:

- job
- master resume
- Claude run
- generated files
- prompt hash
- output hash
- approval state

## Application Tracking

The app tracks:

- company
- job title
- job URL
- source platform
- application method
- resume version used
- submitted date
- status
- events

## Non-Goals

- No autonomous job searching beyond polling the public job boards on the user's own watchlist (see Job Discovery and ADR-012) and the two LinkedIn intake paths in ADR-014, and the operator's own JSearch searches (ADR-016). The app itself never searches LinkedIn.
- No automatic Easy Apply clicking.
- No automatic resume attachment.
- No automatic submission.
- No recruiter messaging automation.
- No Gmail integration in the first MVP.
