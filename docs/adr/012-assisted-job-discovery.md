# ADR-012: Assisted Job Discovery from Watchlisted Job Boards

## Status

Accepted

## Context

Finding jobs is the bottleneck. Every intake path the app has today is
manual and one page at a time: the user opens a posting, then captures it
(ADR-005, ADR-007).

Applicant-tracking vendors publish public, unauthenticated job-board
endpoints so that a company can list its openings on its own site. Reading
those endpoints for a short list of companies the user already cares about
removes the search step without touching a login, a profile or an
application form.

`docs/product_requirements.md` currently lists "No autonomous job
searching" as a non-goal, and the Job Intake section forbids background
crawling. Both were written for browsing a job site on the user's behalf.
Neither distinguishes that from reading a vendor-published endpoint for a
fixed, user-chosen list of companies.

Constraints already in force:

- ADR-003 keeps submission manual: no auto-clicking Easy Apply, no
  auto-attaching files, no auto-submitting.
- ADR-005 and ADR-007 let a complete capture auto-confirm into a `Job`.
  Both give the same reasons: the user started that capture, and the
  provider showed the user the fields before sending them.
- `POST /captures` in `backend/app/routers/captures.py` auto-confirms any
  complete capture (non-empty `title`, `company`, `external_url` and
  `description_text`), whatever its `capture_method`. ATS postings are
  almost always complete.

## Decision

### Sources

Discovery reads only public, unauthenticated job-board endpoints that
Greenhouse, Lever and Ashby publish for this purpose.

- Requests are HTTP `GET` only, with no cookies, no authorization headers
  and a generic `User-Agent` (`jobapply-local/1`) that carries no personal
  details.
- Sources are a user-curated watchlist of company boards. Each entry is a
  provider plus a board token that the user added.
- Discovery does not crawl search results, follow links from a posting,
  read LinkedIn or Indeed, use a logged-in session, or collect profile or
  contact data.

### Capture provider

Discovery is a capture provider under ADR-007 with `capture_method`
`ats_board_poll`. It files each new posting as an unconfirmed `JobCapture`
row (`user_confirmed = false`).

- Discovered captures are never auto-confirmed. The auto-confirm
  clarifications in ADR-005 and ADR-007 do not apply to `ats_board_poll`,
  because the user did not start each individual capture and was not shown
  its fields first.
- Discovery inserts its rows server-side. It does not call `POST /captures`
  and does not use that endpoint's auto-confirm branch.
- A `Job` exists only after the user confirms the capture through the
  existing `POST /captures/{id}/confirm`. The user can instead dismiss it,
  and a dismissed posting is not filed again.

### Rate limits and scheduling

- One request per board per run. A run makes no follow-up request for an
  individual posting.
- A run has a cap on new captures (`max_new_per_run`), and runs never
  overlap.
- Scheduled polling is off by default. When the user turns it on, the
  interval has a minimum of 60 minutes and defaults to 360.
- A manual run happens only on an explicit user action.

### Submission

ADR-003 is unchanged. Discovery does not prefill, attach or submit
anything, and finding a posting does not start resume tailoring.

The contract is `docs/contracts/job_discovery.md`.

## Rationale

The vendors publish these endpoints so that postings can be listed and read
by software. Using them, with the limits above, is the narrowest way to
remove the search step.

A watchlist bounds the scope. The app only reads boards the user named, so
polling cannot grow into crawling job sites at scale.

Keeping `Job` creation behind the existing confirm step preserves the human
gate. Auto-confirm is justified for a capture the user started and
reviewed; a machine-filed posting has neither property, so it goes through
the Captures review flow like an incomplete capture.

Capping requests per board and per run, and keeping the schedule opt-in
with a floor on the interval, keeps load on vendor endpoints low and keeps
the app from acting when the user is not looking.

## Consequences

- `docs/product_requirements.md` replaces the blanket non-goal with a
  narrowed rule and gains a Job Discovery section. Every other non-goal,
  including auto-submission, auto-attach, Easy Apply clicking, recruiter
  messaging and scraping job sites at scale, stays.
- New tables and settings follow in the implementation tasks: the watchlist
  and filter settings (172), the discovery run (174) and the schedule
  (189). The board fetchers (173) and the Discover page (175) build on them.
- The Captures review flow now holds rows filed by software as well as rows
  the user captured. Consumers tell them apart by `capture_method`.
- Anything that files a capture without the user's action must not reuse
  the auto-confirm path in `create_capture`. A reviewer of a future capture
  provider should check this.
- `docs/architecture.md` still lists four capture providers and says
  "background crawling" is forbidden. It needs a follow-up amendment to name
  `ats_board_poll` and the watchlist carve-out.
- `confirm_capture` does not look for an existing `Job` with the same
  canonical URL. Confirming a discovered posting that the user already
  captured by hand creates a second `Job`. Discovery makes that more likely.
  A dedupe step on the confirm path is a follow-up.
- Vendor endpoints can change. Fetchers record which endpoint they use, and
  a changed or removed endpoint shows up as a per-source error in the run,
  not as bad data.

## Alternatives Considered

- **Scrape LinkedIn search results or job alerts.** Rejected. It needs a
  logged-in session and the site's terms forbid automated access.
- **Third-party job-aggregator APIs.** Deferred. They need keys and a
  paid plan, and they route the user's search through another party.
- **Parse job-alert emails through Gmail.** Deferred. It depends on the
  Gmail integration and on alert formats the app does not control.
- **Stay manual-only.** Rejected. Manual capture is the bottleneck.
- **Crawl company career sites in general.** Rejected. It is scraping at
  scale, and every site needs its own parser.
- **Auto-confirm discovered postings into jobs.** Rejected. The user would
  get a pile of jobs they never looked at.

## Notes

- Extends ADR-005 (Browser-Assisted Current-Page Capture) and ADR-007
  (Capture Provider Architecture). Leaves ADR-003 (Human-in-the-Loop
  Submission) unchanged.
- Record shapes, the capture mapping, dedupe and the run record are in
  `docs/contracts/job_discovery.md`.
- Form prefill and other submission assistance are outside this ADR.
- Amended by ADR-014 (`docs/adr/014-linkedin-intake-via-alerts-and-import.md`), which adds LinkedIn job-alert emails and operator import as intake paths. The app still never reads LinkedIn.
- Amended by ADR-016 (`docs/adr/016-jsearch-aggregator-searches.md`), which adds the operator's own JSearch searches as a source, taking up the deferred aggregator alternative for one API. The app still never reads LinkedIn.
- Comeet's Careers API is added as a fourth board source of the same kind; adding a Comeet source by URL makes one lookup request to Comeet's hosted job page on www.comeet.com.
