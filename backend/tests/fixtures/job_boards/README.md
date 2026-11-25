# Job-board fixtures

These files are hand-written to the response shape each vendor documents for
its public job-board API. They use invented data only (Example Corp, board
token `example-co`, `example.com` URLs, made-up ids and postings). They were
never recorded from a real company board or a vendor endpoint, and no request
was sent to a vendor to produce them.

| Files | Shape follows |
| --- | --- |
| `greenhouse_*.json` | Greenhouse Job Board API, list jobs with `content=true` (https://docs.greenhouse.io/job-board.html) |
| `lever_*.json` | Lever Postings API, list postings in `mode=json` (https://github.com/lever/postings-api) |
| `ashby_*.json` | Ashby public job posting API (https://developers.ashbyhq.com/docs/public-job-posting-api) |
| `comeet_*.json`, `comeet_hosted_page*.html` | Comeet Careers API position list with `details=true`, and the hosted company page that embeds the company uid and token. The shape follows the facts recorded in `docs/contracts/job_discovery.md`; the uid `ZZ.001` and the token are invented. |

Greenhouse, Lever and Ashby each have `*_board.json` (a normal board,
including postings the fetcher must drop), `*_empty.json` and
`*_malformed.json`. Comeet has `comeet_positions.json` (a normal list,
including positions the fetcher must drop and fields it must ignore),
`comeet_empty.json`, `comeet_malformed.json`, `comeet_error_400.json` and three
hosted-page samples.
