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
