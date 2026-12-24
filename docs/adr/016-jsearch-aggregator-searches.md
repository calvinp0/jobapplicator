# ADR-016: JSearch Searches as an Optional Discovery Source

## Status

Accepted

## Context

ADR-012 limits discovery to company boards on the operator's own watchlist
and deferred third-party job-aggregator APIs, because they need a key and a
paid plan, and they send the operator's search through another party.
ADR-014 added LinkedIn job-alert emails and operator import, and kept the
rule that the app never reads LinkedIn.

Two gaps remain:

- Postings from companies that are not on the watchlist, and from sites with
  no public board API (LinkedIn, Indeed, Glassdoor), reach the app only by
  hand, from an alert email, or from the operator's own LinkedIn session
  (ADR-014 Path B), which puts the operator's account at risk.
- A watchlist only finds companies the operator already knows.

JSearch (OpenWeb Ninja, `https://api.openwebninja.com/jsearch`) is a search
API over Google for Jobs, which lists postings from LinkedIn, Indeed,
Glassdoor, company career sites and other public job sites. JSearch, not the
app, collects those listings. The app sends JSearch a query and receives
postings as JSON. It sends nothing to LinkedIn or the other sites.

Facts this decision rests on:

- A search is one `GET` to `/search-v2` with `query`, `country`,
  `date_posted` (`all`, `today`, `3days`, `week`, `month`) and `num_pages`,
  authenticated with the operator's key in an `x-api-key` header. One page
  is about ten postings and costs one request.
- The free plan has few requests; paid plans have more. A bad key is
  HTTP 401 or 403, and a used-up quota is HTTP 429.
- Each posting carries `job_id`, `job_title`, `employer_name`,
  `job_publisher` (where Google found it), `job_apply_link`,
  `apply_options` (each with `apply_link` and `is_direct`, true when it is
  the employer's own site), `job_description`, location fields,
  `job_is_remote` and `job_posted_at_datetime_utc`.
- Discovery already files postings from many sources through one pipeline:
  filters, dedupe on canonical URL and `(source_platform, external_job_id)`,
  and a per-run cap shared in turns across sources
  (`backend/app/discovery.py`).

## Decision

### A search is a source the operator adds

The operator adds a JSearch search on the Discover page's Boards tab: a
query (for example `python developer in Haifa`) and a two-letter country
code. It is a `DiscoverySource` with provider `jsearch`, whose
`board_token` is `<country>:<query>`. It can be paused and removed like a
board.

Each enabled search is read as one request for one page, and then rests for 60
hours, so eight searches fit in about 80 requests a month.
`date_posted` follows the search's last check: `today` within a day,
`3days` within three, `week` within seven, and `month` otherwise, so a run
asks only for what is new since the last one.

**Update, 24 December 2026:** results beyond the run's limit were dropped and
then fell outside the next, shorter window. Search results are now filed in
full, on top of the limit, and a company search (`il:@Google`) always asks for
the month.

### The operator's own key

JSearch needs the operator's own key. It is saved on the Settings page in
the local settings table, or read from `JSEARCH_API_KEY`. It is sent only
to `api.openwebninja.com`, never logged, never written to a run record and
never returned whole by the API: Settings shows its last four characters.
Without a key, a run records the search as not set up and moves on.

### Filed like any discovered posting

A JSearch posting goes through the same filters, dedupe and shared cap as a
board's, and is filed as an unconfirmed capture with capture method
`aggregator_search` and source platform `jsearch`. It is never
auto-confirmed (ADR-012).

- The posting's link is its direct apply option when there is one, then
  `job_apply_link`, then the Google listing. It is stored, never fetched.
- A LinkedIn link is canonicalized to `https://www.linkedin.com/jobs/view/<id>`,
  so a posting already filed from an alert email is not filed again.
- `external_job_id` is JSearch's `job_id`, so the same posting from two
  searches is filed once.

### The app still never reads LinkedIn

ADR-012 and ADR-014's rule stands: no request from the backend, the frontend
or the extension goes to LinkedIn, and the app holds no LinkedIn session.
A LinkedIn posting found through JSearch is stored with its link and the
description JSearch returned, and the jobs list does not check whether it is
still open.

ADR-003 is unchanged. Finding a posting does not start tailoring, and
nothing is submitted.

## Rationale

The operator gets postings from the whole market, LinkedIn included,
without automating a LinkedIn account. The party that collects the listings
does so under its own agreements, and the app's only outside request is one
`GET` per search to an API built for this.

Making each search a source reuses everything discovery already has:
pausing, last-checked times, per-source errors, the run results table and
the cap that takes turns across sources, so ten searches cannot crowd out
the watchlist.

Asking only for postings since the last check keeps each request to new
postings, which matters on a plan with few requests.

## Consequences

- The operator's queries go to OpenWeb Ninja, a third party, and its terms
  apply. The Settings page says so next to the key.
- Every enabled search costs one request per run. The Boards tab says so,
  and a used-up quota shows as that search's error, not as a failed run.
- JSearch's coverage, freshness and descriptions are outside the app's
  control. A listing can be stale or point to a site that has closed it.
- The jobs list cannot check a JSearch posting unless its link is one the
  posting check already knows (Workday through the extension).
- RapidAPI's copy of JSearch, with other headers and limits, is not
  supported.

## Alternatives Considered

- **Adzuna.** Its API returns only the start of each posting, and it does
  not cover LinkedIn. It could be added later as another provider.
- **Search on every run with the include keywords as the query.** Rejected:
  the cost would grow with the filter list, and the operator would not see
  what is being searched.
- **Fetch each posting's page for a full description.** Rejected: it would
  send requests to LinkedIn and other sites, against ADR-012.
- **Keep using the operator's LinkedIn session (ADR-014 Path B).** It stays
  available, but it risks the operator's account. This path does not.

## Notes

- Amends ADR-012 (`docs/adr/012-assisted-job-discovery.md`), whose deferred
  "third-party job-aggregator APIs" alternative this takes up for one API.
- Keeps ADR-014's rule that the app never reads LinkedIn.
- The contract is `docs/contracts/job_discovery.md`.
