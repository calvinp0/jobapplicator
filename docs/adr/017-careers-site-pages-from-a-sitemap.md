# ADR-017: Reading a Careers Site's Job Pages from Its Sitemap

## Status

Accepted

## Context

ADR-012 limits discovery to company boards read through their public list
endpoints: one request returns the board's postings as data, and the app
"does not crawl search results or follow links". Every reader so far
follows it. Greenhouse, Lever, Ashby, Comeet, the Eightfold and Amazon
careers sites, JSearch (ADR-016) and the WP Job Manager boards all answer
with JSON lists. Workday is read by the browser extension.

Deloitte Israel (Deloitte Brightman Almagor Zohar) is a company the
operator wants on the watchlist and on the referral shortlist. Its jobs
are on its own site, `careers.deloitte.co.il`, through a WordPress plugin
of its own. There is no JSON list:

- The WordPress REST API does not expose the plugin's post type
  (`deloitte_careers`) or its taxonomies (departments, locations, areas).
- The site's sitemap lists every open position:
  `https://careers.deloitte.co.il/wp-sitemap-posts-deloitte_careers-1.xml`
  held 69 URLs on 2026-12-21, all English pages of the form
  `/position/<id>-en/`. Each `lastmod` is the time the sitemap was rebuilt,
  not when the job changed.
- Each job page carries the title (`<h1>`), a location and area line, and
  the full description between a "Description" heading and "Share this
  job". It shows no posting date and no id apart from the address.
- `robots.txt` disallows only `/wp-admin/` and points to the sitemap.

## Decision

### One site, read from its sitemap

Discovery gains a provider, `deloitte`, for this one site. A run makes one
`GET` for the sitemap, then one `GET` per English job page it lists, one
second apart, at most 120 pages. It reads only URLs on the same host under
`/position/` ending in `-en/`, and follows no other link.

The site is fixed in code (`job_boards.DELOITTE_SITE`); the operator adds
it by pasting `https://careers.deloitte.co.il/`. No other host can be read
this way.

### Every page, every run, with a day's memory

The keyword filter needs a posting's description, and a page is the only
place it is, so a run reads the pages instead of passing titles on and
reading descriptions later the way Workday does. A page read within the
last 24 hours is taken from memory in the backend process instead of
being read again, so a referral scan and a run on the same day do not
read the site twice. A restart clears that memory.

### Parsed from the page text

A page becomes a posting from its text, not its markup: the `<h1>` is the
title; the lines between the title and "Description" are the location and
the area; the description runs from "Description" to "Share this job".
`external_job_id` is the id in the address. A page without a title or a
description is skipped and counted, not filed half-read. The company is
"Deloitte Israel".

ADR-003 is unchanged: applying stays on Deloitte's page, by hand.

## Rationale

A sitemap is the list the site itself publishes for programs to read. Taking
the pages it names, slowly, on the operator's run, is the same load as the
operator opening each job once a day, and less than a search engine. Fixing
the site in code keeps it from becoming a general crawler.

Reading every page keeps the keyword filter honest. With only a title, either
every Deloitte job would be filed (the Workday rule) or most real matches
would be dropped.

## Consequences

- A run that includes Deloitte takes a little over a minute longer, at most
  once a day per backend process.
- The reader depends on the page layout. If Deloitte changes it, pages stop
  parsing. The run then reports how many pages it skipped, and the reader
  must be updated. Nothing wrong is filed.
- Postings have no posting date, so "newest first" cannot place them.
- Deloitte gets a referral shortlist like the other company boards.

## Alternatives Considered

- **Capture Deloitte's jobs by hand with the extension.** Still possible,
  but the operator asked for the company to be watched.
- **A JSearch search for Deloitte.** Depends on Google for Jobs listing
  the site, which is unknown, and costs the operator's requests.
- **Read the site's "Load more" call (`admin-ajax.php`).** Not documented,
  returns page fragments, and would still need each page for the
  description.
- **Pass titles on and read descriptions later (the Workday way).** Rejected:
  it drops the keyword filter for this site.

## Notes

- Amends ADR-012 (`docs/adr/012-assisted-job-discovery.md`) for this one
  site: its "does not follow links" rule now has this exception, bounded as
  above.
- The contract is `docs/contracts/job_discovery.md`.
