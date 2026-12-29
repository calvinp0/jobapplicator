# ADR-022: Jobs from an Open Jobify Page

## Status

Accepted

## Context

jobify360.co.il lists jobs in Israel that it collects from other sites, some
of which the app does not read. Its robots.txt allows the job pages, but its
terms of use (25 November 2026) forbid automated reading and collecting
without written consent. The user has decided to read the pages they open.

## Decision

- The extension reads the Jobify page **the user has open**, when the user
  presses **Get jobs from this page**. It has no standing permission for the
  site, and nothing runs on a timer or from the backend.
- One press covers one page. It opens the jobs shown there that are new, one
  at a time with a pause, for their descriptions. It does not go to the next
  page, and it stops at the first refusal.
- Jobify's own additions, such as its estimated salary, are left out.
- A job whose number is LinkedIn's (`-in`) is kept under its LinkedIn address.
  Nothing contacts LinkedIn (ADR-014).
- Jobify copies jobs under addresses of its own, so a job is also known by its
  company and title. The rest is as for a chat (ADR-020).

## Consequences

- The site could object, or refuse the browser.
- Two openings with one title at one company count as the same job.
- A redesign can break the reading. The popup then says that it found no jobs,
  or how many came without a description.
