# LinkedIn Search Session (operator guide)

This guide is for an optional way to get LinkedIn postings into the Discover
inbox. It is Path B in
[ADR-014](adr/014-linkedin-intake-via-alerts-and-import.md). The other path,
LinkedIn job-alert emails read through Gmail, needs none of this.

You run a Claude Code session outside the app. The session finds postings
and hands the list to the app. The app only receives that list. It never
sends a request to LinkedIn, and it does not start, configure or hold the
credentials of your session.

## Account risk

> **Warning.** LinkedIn's User Agreement prohibits automated access. An
> account that is used with automation tools can be restricted or banned.
> By following this guide you accept that risk for your own account. The
> app cannot reduce it.

If you are not willing to risk the account, do not use this path. Use the
job-alert emails instead.

## Set-up

- **The tool.** A LinkedIn MCP server (`<linkedin-mcp-server>`) is the
  example. Any tool that produces the posting list works, because the import
  endpoint only receives a list. The app does not care how it was made.
- **A separate login session.** Use a login session or browser profile that
  you use only for this. Do not share it with your everyday browsing.
- **Read-only job tools only.** Enable only tools that read job data:
  search jobs, job details and saved jobs. Do not enable any tool that
  messages people, sends or accepts connections or invitations, dismisses
  or saves jobs, applies, or reads or edits profiles. If the server cannot
  switch tools off, deny them in Claude Code's permission settings.
- **Never give the app your LinkedIn cookies or password.** The session
  keeps them. The import endpoint does not need them.

## Volume

Keep it low. Run a few searches a day. Do not loop, and do not schedule the
session.

If LinkedIn shows a warning, a challenge or a sign-in prompt, stop and do
not continue that day.

## Handing over the results

Ask the session to send the postings it found to the local import endpoint:

```
POST http://localhost:8000/discovery/import
Content-Type: application/json

{
  "source_label": "LinkedIn search session",
  "postings": [
    {
      "source_platform": "linkedin",
      "external_job_id": "4000000001",
      "title": "Example Role",
      "company": "Example Corp",
      "location": "Example City",
      "external_url": "https://www.linkedin.com/jobs/view/4000000001/",
      "description_text": "Optional plain-text description.",
      "posted_at": "2025-01-01T00:00:00+00:00"
    }
  ]
}
```

- Required for each posting: `source_platform`, `external_job_id`, `title`
  and `external_url`. The others are optional.
- `external_job_id` is the numeric id from the `/jobs/view/<id>` part of
  the posting URL.
- Send at most 200 postings in one request.
- Responses:
  - `201`: the run record, with counts for received, filtered, duplicate
    and new postings.
  - `409`: another discovery run is in progress. Try again later.
  - `422`: at least one posting is invalid. Nothing was filed. Fix the
    list and send it again.

The exact fields and limits are in
[`contracts/job_discovery.md`](contracts/job_discovery.md).

## What happens next

The new postings appear in the Discover inbox as unconfirmed captures. They
are never confirmed for you. Confirm the ones you want, and dismiss the
rest.

A posting often has no description. Open the posting yourself and capture
the page with the browser extension. That fills in the description on the
same inbox row instead of adding a second one.

The saved discovery filters apply to imports. A posting you already
captured or dismissed is not filed again.

## What not to do

- Do not give the app LinkedIn cookies, tokens or a password.
- Do not ask the session to apply, message or connect.
- Do not run the session on a loop or a schedule.
- Do not continue after LinkedIn shows a warning or a challenge.
