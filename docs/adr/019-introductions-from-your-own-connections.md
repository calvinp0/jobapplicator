# ADR-019: Introductions from Your Own Connections

## Status

Accepted

## Context

A referral helps an application more than anything the app writes. The user
wants to know which of their connections work at a job's company, and which
know someone in a relevant field there. LinkedIn holds both. ADR-012 and
ADR-014 keep the app away from LinkedIn.

## Decision

- **First-degree connections** come from the `Connections.csv` file LinkedIn
  gives its members on request. The user imports it by hand. Name, profile
  address, company, job title and connection date are kept. Email addresses
  are dropped. A new file replaces the last, and one button deletes them all.
- **Second-degree connections** are never read by the app. A job shows a link
  to LinkedIn's own people search for the company and field. The user opens
  it in their browser, sees which connection they share, and types the two
  names in. The backend, frontend and extension make no request to LinkedIn
  for this, and the extension does not read the results page.
- **Messages** are filled in from a fixed text, copied by the user and sent by
  the user (ADR-003).
- **No model sees these names.** They are other people's details, so they
  never enter a prompt, a run directory or a log.

**Update, 24 December 2026:** LinkedIn removed the company, job title and
email address from `Connections.csv` on 20 December 2026. An older file still
imports; a newer one is refused with the reason. First-degree connections are
now found like second-degree ones, through a link to LinkedIn's own search
that the user opens, and typed in. Refilling the missing columns by visiting
profiles or through a paid service stays ruled out.

**Update, 24 December 2026 (2):** the user can save a connection who offered
to introduce them, by pasting a LinkedIn search limited to that person's
connections. Each job then links to that search for its company. The app keeps
the name and LinkedIn's id for the person, and still requests nothing from
LinkedIn. The page no longer offers the file import, since a current file is
of no use; the endpoint remains.

## Rationale

The matching the user asked for is LinkedIn's own feature, so linking to it
gives the right answer without automated access, which LinkedIn prohibits
and can restrict an account for. The download is the official way to take
one's own list out.

## Consequences

- The file ages: companies and titles are as of the last import.
- Second-degree matches cost a look per job, so they suit jobs that score well.
- Company names are compared as text. A name that only starts the same is
  listed apart, with the name shown, for the user to judge.
- The search address is LinkedIn's and may change. A broken link loses
  nothing that was recorded.

## Alternatives Considered

- **Reading the search results with the extension:** automated collection of
  other people's profiles, against LinkedIn's terms and at the user's risk.
- **A paid people-data service:** sends the user's targets to a third party
  and does not know whom their connections know.
