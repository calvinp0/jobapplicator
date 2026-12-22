# ADR-018: One address, behind Cloudflare Access

## Status

Accepted

## Context

The app was made for one computer (ADR-001): the site and the API ran on two
local ports and nobody had to sign in. It now also has to be used from a phone
and a second computer while it runs on a small computer at home. It holds
resumes, a Gmail token and application history, for one person.

## Decision

`app.server` serves the built site and the API, under `/api`, on one port that
listens only on the computer itself. A Cloudflare Tunnel connects it to a public
address, and Cloudflare Access asks people to sign in.

- **The app checks the sign-in itself.** Access signs every request it lets
  through. `app.access_guard` verifies the signature, issuer, audience and
  expiry, then that the address is on the owner's list. A mistake in the
  Cloudflare settings therefore does not open the app.
- **It does not start unprotected.** `JOBAPPLY_PUBLIC_URL` without the Access
  settings is an error at startup.
- **Writes must come from the app's own pages.** The sign-in cookie travels with
  requests from other sites, so the `Origin` of a write is checked.
- **The browser extension signs in with a service token** that is on its own
  list. It is not a person, and can be revoked separately.
- **Slow requests do not depend on their connection.** Cloudflare ends a silent
  request after about two minutes and a phone drops connections when it locks.
  The site sends `Prefer: respond-async` with every write, and asks for the
  result when it takes longer than 20 seconds (`app.background_requests`).
- **Heavy work can be limited**: `JOBAPPLY_MAX_RUNS` drafts at once, and one
  LibreOffice conversion at a time.

`make dev` is unchanged: two local ports and no sign-in.

## Consequences

- There are no accounts or passwords in the app. Who may enter is decided in
  Cloudflare and repeated in the app's settings; both must agree.
- The app cannot be reached when Cloudflare is down, and signing in fails when
  its public keys cannot be read.
- Results of background requests are in memory. A restart loses the answer, but
  not work that was already saved. This assumes one server process, as the draft
  runner already does.
- ADR-001 still holds in what matters: the data is on the owner's own computer.
  ADR-003 is unchanged: nothing is sent to an employer.
